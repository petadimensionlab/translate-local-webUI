"""Translation service shared by the single-text and batch APIs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .config import Settings
from .formats import FormatDocument, Segment, parse_format, restore_inline
from .llama import LlamaClient, LlamaServerManager
from .pfml3 import PromptOptions
from .scheduler import InferenceScheduler
from .translator import Translator, TranslationOutcome


@dataclass
class DocumentOutcome:
    translation: str
    units: int
    chunks: int
    usage: dict[str, int]


class TranslationService:
    def __init__(
        self,
        manager: LlamaServerManager,
        scheduler: InferenceScheduler,
        settings: Settings,
    ):
        self.manager = manager
        self.scheduler = scheduler
        self.settings = settings
        self.translator = Translator(scheduler, settings)

    async def prepare(self, model: str | None) -> tuple[LlamaClient, str, int]:
        key = await self.manager.ensure_model(model or self.settings.active_model)
        client = await self.manager.client()
        return client, key, self.manager.n_ctx

    def options_from_request(
        self,
        *,
        source_lang: str | None,
        target_lang: str,
        form: str | None,
        context: str | None,
        glossary: list[tuple[str, str]],
    ) -> PromptOptions:
        return PromptOptions(
            source_lang=source_lang or None,
            target_lang=target_lang,
            form=form or None,
            context=context or None,
            glossary=glossary,
        )

    async def translate_text(
        self,
        client: LlamaClient,
        model_key: str,
        text: str,
        options: PromptOptions,
        *,
        use_history: bool = True,
        history: list[tuple[str, str]] | None = None,
        n_ctx: int | None = None,
        check_cancelled: Callable[[], None] | None = None,
    ) -> TranslationOutcome:
        return await self.translator.translate(
            client,
            text,
            options,
            model=model_key,
            use_history=use_history,
            history=history,
            n_ctx=n_ctx if n_ctx is not None else self.manager.n_ctx,
            check_cancelled=check_cancelled,
        )

    async def _translate_segment(
        self,
        client: LlamaClient,
        model_key: str,
        segment: Segment,
        options: PromptOptions,
        *,
        use_history: bool,
        history: list[tuple[str, str]],
        n_ctx: int,
        check_cancelled: Callable[[], None] | None,
    ) -> tuple[str, TranslationOutcome]:
        if segment.masked is None:
            outcome = await self.translate_text(
                client,
                model_key,
                segment.text,
                options,
                use_history=use_history,
                history=history,
                n_ctx=n_ctx,
                check_cancelled=check_cancelled,
            )
            return outcome.translation, outcome

        outcome = await self.translate_text(
            client,
            model_key,
            segment.masked,
            options,
            use_history=use_history,
            history=history,
            n_ctx=n_ctx,
            check_cancelled=check_cancelled,
        )
        restored = restore_inline(
            outcome.translation, segment.spans, segment.marker_open, segment.marker_close
        )
        if restored is not None:
            return restored, outcome

        # The model damaged the placeholders: translate each prose run on its own
        # and keep raw spans untouched, so markup can never be lost.
        chunks = 0
        prompt_tokens = 0
        completion_tokens = 0
        pieces: list[str] = []
        for kind, value in segment.parts:
            if kind == "raw":
                pieces.append(value)
                continue
            if not value.strip():
                pieces.append(value)
                continue
            if check_cancelled:
                check_cancelled()
            part_outcome = await self.translate_text(
                client,
                model_key,
                value,
                options,
                use_history=use_history,
                history=history,
                n_ctx=n_ctx,
                check_cancelled=check_cancelled,
            )
            pieces.append(part_outcome.translation)
            chunks += part_outcome.chunks
            usage = part_outcome.usage
            prompt_tokens += usage.get("prompt_tokens", 0)
            completion_tokens += usage.get("completion_tokens", 0)
        fallback = TranslationOutcome(
            translation="".join(pieces),
            chunks=chunks,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        )
        return fallback.translation, fallback

    async def translate_document(
        self,
        client: LlamaClient,
        model_key: str,
        text: str,
        fmt: str,
        options: PromptOptions,
        *,
        use_history: bool = True,
        history: list[tuple[str, str]] | None = None,
        n_ctx: int | None = None,
        check_cancelled: Callable[[], None] | None = None,
        on_unit: Callable[[int, int], None] | None = None,
    ) -> DocumentOutcome:
        document: FormatDocument = parse_format(text, fmt)
        total = document.unit_count
        done = 0
        chunks = 0
        prompt_tokens = 0
        completion_tokens = 0
        last_pair: tuple[str, str] | None = (
            history[-1] if use_history and history else None
        )
        pieces: list[str] = []
        context_limit = n_ctx if n_ctx is not None else self.manager.n_ctx

        for segment in document.segments:
            if segment.kind == "raw":
                pieces.append(segment.text)
                continue
            if check_cancelled:
                check_cancelled()
            pair_history = [last_pair] if use_history and last_pair else []
            translated, outcome = await self._translate_segment(
                client,
                model_key,
                segment,
                options,
                use_history=use_history,
                history=pair_history,
                n_ctx=context_limit,
                check_cancelled=check_cancelled,
            )
            pieces.append(translated)
            chunks += outcome.chunks
            usage = outcome.usage
            prompt_tokens += usage.get("prompt_tokens", 0)
            completion_tokens += usage.get("completion_tokens", 0)
            done += 1
            if use_history:
                last_pair = (segment.text, translated)
            if on_unit:
                on_unit(done, total)

        return DocumentOutcome(
            translation="".join(pieces),
            units=total,
            chunks=chunks,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        )
