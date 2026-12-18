"""Long-text translation orchestration on top of llama-server."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .chunking import parse_text, plan_chunks
from .config import Settings
from .errors import AppError
from .languages import is_supported_language
from .llama import CompletionResult, LlamaError
from .pfml3 import (
    PromptOptions,
    PromptValidationError,
    build_prompt,
    check_text,
    clean_completion,
    completion_is_valid,
)
from .scheduler import InferenceScheduler

SAFETY_MARGIN = 32


class SupportsTokenize(Protocol):
    async def tokenize(
        self,
        content: str,
        *,
        add_special: bool = False,
        parse_special: bool = True,
    ) -> list[int]: ...


class SupportsComplete(Protocol):
    async def complete(self, prompt: str, *, max_tokens: int) -> CompletionResult: ...


class _TokenCounter:
    def __init__(self, client: SupportsTokenize):
        self.client = client
        self._cache: dict[str, int] = {}

    async def count(self, text: str) -> int:
        if not text:
            return 0
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        tokens = await self.client.tokenize(
            content=text, add_special=False, parse_special=True
        )
        value = len(tokens)
        self._cache[text] = value
        return value

    async def count_prompt(self, prompt: str) -> int:
        tokens = await self.client.tokenize(
            content=prompt, add_special=True, parse_special=True
        )
        return len(tokens)


@dataclass
class TranslationOutcome:
    translation: str
    chunks: int
    usage: dict[str, int]


@dataclass
class _Stats:
    chunks: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def usage(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
        }


class Translator:
    def __init__(self, scheduler: InferenceScheduler, settings: Settings):
        self.scheduler = scheduler
        self.settings = settings

    def validate(self, text: str, options: PromptOptions, history: list[tuple[str, str]]) -> None:
        if not is_supported_language(options.target_lang):
            raise AppError(
                "invalid_request",
                f"Unsupported target_lang {options.target_lang!r}.",
                status=400,
            )
        if options.source_lang is not None and not is_supported_language(options.source_lang):
            raise AppError(
                "invalid_request",
                f"Unsupported source_lang {options.source_lang!r}.",
                status=400,
            )
        if options.form is not None and options.target_lang != "ja":
            raise AppError(
                "invalid_request",
                "form is only available when target_lang is \"ja\".",
                status=400,
            )
        try:
            build_prompt("", options)
            check_text(text, "text", allow_empty=True)
            for source_text, target_text in history:
                check_text(source_text, "history.source", allow_empty=True)
                check_text(target_text, "history.target", allow_empty=True)
        except PromptValidationError as exc:
            raise AppError("invalid_request", str(exc), status=400) from exc

    async def translate(
        self,
        client: SupportsTokenize | SupportsComplete,
        text: str,
        options: PromptOptions,
        *,
        model: str,
        use_history: bool = True,
        history: list[tuple[str, str]] | None = None,
        n_ctx: int | None = None,
        check_cancelled: Callable[[], None] | None = None,
    ) -> TranslationOutcome:
        history = history or []
        self.validate(text, options, history)
        if not text.strip():
            return TranslationOutcome(
                translation=text,
                chunks=0,
                usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            )

        context_limit = n_ctx if n_ctx is not None else self.settings.effective_context_limit
        counter = _TokenCounter(client)
        base_prompt = build_prompt("", options)
        base_tokens = await counter.count_prompt(base_prompt)
        available = context_limit - base_tokens - SAFETY_MARGIN
        if available < 16:
            raise AppError(
                "context_too_small",
                "The context/glossary/instructions do not fit in the configured llama-server context.",
                status=422,
                details={
                    "n_ctx": context_limit,
                    "fixed_prompt_tokens": base_tokens,
                    "safety_margin": SAFETY_MARGIN,
                },
            )

        input_budget = max(1, min(available // 3, self.settings.max_output_tokens // 2))
        parsed = parse_text(text)
        chunks = await plan_chunks(parsed, input_budget, counter.count)

        stats = _Stats()
        parts: list[str] = []
        last_pair: tuple[str, str] | None = history[-1] if use_history and history else None
        for chunk in chunks:
            if check_cancelled:
                check_cancelled()
            candidate = last_pair if use_history else None
            translated = await self._translate_chunk_with_fallback(
                chunk.text,
                input_budget,
                options,
                candidate,
                client,
                counter,
                base_tokens,
                available,
                context_limit,
                stats,
                check_cancelled,
            )
            parts.append(chunk.sep_before)
            parts.append(translated)
            if use_history:
                last_pair = (chunk.text, translated)
        parts.append(parsed.trailing)
        return TranslationOutcome(
            translation="".join(parts),
            chunks=stats.chunks,
            usage=stats.usage(),
        )

    async def _fit_history(
        self,
        counter: _TokenCounter,
        options: PromptOptions,
        pair: tuple[str, str] | None,
        base_tokens: int,
        available: int,
    ) -> tuple[str, str] | None:
        if pair is None:
            return None
        prompt = build_prompt("", options, history=[pair])
        with_history = await counter.count_prompt(prompt)
        history_tokens = max(0, with_history - base_tokens)
        if history_tokens > available // 3:
            return None
        return pair

    async def _attempt_chunk(
        self,
        chunk_text: str,
        options: PromptOptions,
        history_pair: tuple[str, str] | None,
        client: SupportsTokenize | SupportsComplete,
        counter: _TokenCounter,
        base_tokens: int,
        available: int,
        context_limit: int,
        stats: _Stats,
    ) -> str | None:
        fitted = await self._fit_history(counter, options, history_pair, base_tokens, available)
        attempts: list[tuple[str, str] | None] = []
        if fitted is not None:
            attempts.append(fitted)
        attempts.append(None)

        for pair in attempts:
            prompt = build_prompt(chunk_text, options, history=[pair] if pair else None)
            prompt_tokens = await counter.count_prompt(prompt)
            if prompt_tokens >= context_limit - SAFETY_MARGIN:
                continue
            max_tokens = min(
                self.settings.max_output_tokens,
                context_limit - prompt_tokens - SAFETY_MARGIN,
            )
            if max_tokens <= 0:
                continue
            try:
                async with self.scheduler.slot():
                    result = await client.complete(prompt, max_tokens=max_tokens)
            except LlamaError as exc:
                raise _llama_error(exc) from exc
            if result.finish_reason != "stop":
                continue
            cleaned = clean_completion(result.text).strip()
            if not completion_is_valid(cleaned):
                continue
            stats.chunks += 1
            stats.prompt_tokens += (
                result.prompt_tokens if result.prompt_tokens is not None else prompt_tokens
            )
            completion_tokens = (
                result.completion_tokens
                if result.completion_tokens is not None
                else await counter.count(cleaned)
            )
            stats.completion_tokens += completion_tokens
            return cleaned
        return None

    async def _translate_chunk_with_fallback(
        self,
        chunk_text: str,
        budget: int,
        options: PromptOptions,
        history_pair: tuple[str, str] | None,
        client: SupportsTokenize | SupportsComplete,
        counter: _TokenCounter,
        base_tokens: int,
        available: int,
        context_limit: int,
        stats: _Stats,
        check_cancelled: Callable[[], None] | None,
    ) -> str:
        translated = await self._attempt_chunk(
            chunk_text,
            options,
            history_pair,
            client,
            counter,
            base_tokens,
            available,
            context_limit,
            stats,
        )
        if translated is not None:
            return translated

        token_count = await counter.count(chunk_text)
        if token_count <= 1:
            raise AppError(
                "translation_incomplete",
                "The model did not produce a complete translation and the unit cannot be split further.",
                status=422,
                details={"unit_tokens": token_count, "budget": budget},
            )
        new_budget = max(1, min(budget // 2, token_count - 1))
        parsed = parse_text(chunk_text)
        subchunks = await plan_chunks(parsed, new_budget, counter.count)
        if len(subchunks) <= 1:
            raise AppError(
                "translation_incomplete",
                "The model did not produce a complete translation for this unit.",
                status=422,
                details={"unit_tokens": token_count, "budget": budget},
            )

        parts: list[str] = []
        local_history = history_pair
        for subchunk in subchunks:
            if check_cancelled:
                check_cancelled()
            piece = await self._translate_chunk_with_fallback(
                subchunk.text,
                new_budget,
                options,
                local_history,
                client,
                counter,
                base_tokens,
                available,
                context_limit,
                stats,
                check_cancelled,
            )
            parts.append(subchunk.sep_before)
            parts.append(piece)
            if local_history is not None:
                local_history = (subchunk.text, piece)
        parts.append(parsed.trailing)
        return "".join(parts)


def _llama_error(exc: LlamaError) -> AppError:
    if "timed out" in exc.message:
        return AppError(
            "timeout",
            "llama-server timed out while translating.",
            status=504,
            details={"reason": exc.message},
        )
    details: dict = {"reason": exc.message}
    if exc.status is not None:
        details["http_status"] = exc.status
    return AppError("llama_unavailable", exc.message, status=503, details=details)
