from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.config import Settings
from app.errors import AppError
from app.llama import CompletionResult, LlamaError
from app.pfml3 import PromptOptions
from app.scheduler import InferenceScheduler
from app.translator import Translator

TOKEN_RE = re.compile(r"\w+|[^\w\s]")
INPUT_RE = re.compile(
    r"<\|plamo:tag\|>input(?:<\|plamo:key\|>lang<\|plamo:val\|>[^<]*)?"
    r"<\|plamo:msg\|>(.*?)<\|plamo:tag\|>output",
    re.DOTALL,
)


def _settings(**overrides) -> Settings:
    base = dict(
        repo_root=Path("."),
        models_dir=Path("models"),
        web_dist=Path("dist"),
        llama_context=512,
        max_output_tokens=128,
    )
    base.update(overrides)
    return Settings(**base)


class FakeClient:
    def __init__(self, *, finish_reason="stop", fail_when=None, raise_error=None):
        self.prompts: list[str] = []
        self.max_tokens: list[int] = []
        self.finish_reason = finish_reason
        self.fail_when = fail_when
        self.raise_error = raise_error

    async def tokenize(self, content, *, add_special=False, parse_special=True):
        toks = TOKEN_RE.findall(content)
        return ([1] if add_special else []) + list(range(len(toks)))

    def _current_input(self, prompt: str) -> str:
        matches = INPUT_RE.findall(prompt)
        return matches[-1] if matches else ""

    async def complete(self, prompt: str, *, max_tokens: int) -> CompletionResult:
        self.prompts.append(prompt)
        self.max_tokens.append(max_tokens)
        if self.raise_error is not None:
            raise self.raise_error
        source = self._current_input(prompt)
        reason = self.finish_reason
        if self.fail_when is not None and self.fail_when(prompt, source):
            reason = "length"
        text = source.upper() if reason == "stop" else "partial"
        return CompletionResult(
            text=text,
            finish_reason=reason,
            prompt_tokens=10,
            completion_tokens=5,
        )


def _translator(settings: Settings | None = None) -> Translator:
    return Translator(InferenceScheduler(max_queue=8), settings or _settings())


async def test_empty_text_is_returned_as_is() -> None:
    client = FakeClient()
    outcome = await _translator().translate(
        client, "   \n\t ", PromptOptions(target_lang="ja"), model="2b"
    )
    assert outcome.translation == "   \n\t "
    assert outcome.chunks == 0
    assert client.prompts == []


async def test_long_text_is_split_without_omission() -> None:
    text = "Alpha beta gamma delta. Epsilon zeta eta theta. Iota kappa lambda mu. "
    settings = _settings(llama_context=120, max_output_tokens=32)
    client = FakeClient()
    outcome = await _translator(settings).translate(
        client, text, PromptOptions(target_lang="ja"), model="2b", use_history=False
    )
    assert outcome.translation == text.upper()
    assert outcome.chunks > 1
    assert len(client.prompts) == outcome.chunks
    # No chunk prompt exceeds the context window.
    assert all(len(TOKEN_RE.findall(p)) + 1 < 256 for p in client.prompts)


async def test_history_pair_is_sent_to_following_chunk() -> None:
    text = "First sentence here. Second sentence there. Third sentence now. "
    settings = _settings(llama_context=300, max_output_tokens=16)
    client = FakeClient()
    outcome = await _translator(settings).translate(
        client, text, PromptOptions(target_lang="ja"), model="2b"
    )
    assert outcome.chunks > 1
    assert outcome.translation == text.upper()
    first_input = client._current_input(client.prompts[0])
    second_prompt = client.prompts[1]
    assert "<|plamo:tag|>input<|plamo:msg|>" + first_input in second_prompt
    assert "<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>ja<|plamo:msg|>" + first_input.upper() in second_prompt


async def test_history_can_be_disabled() -> None:
    text = "First sentence here. Second sentence there. Third sentence now. "
    settings = _settings(llama_context=300, max_output_tokens=16)
    client = FakeClient()
    outcome = await _translator(settings).translate(
        client, text, PromptOptions(target_lang="ja"), model="2b", use_history=False
    )
    assert outcome.chunks > 1
    assert len(client.prompts) == outcome.chunks
    for prompt in client.prompts[1:]:
        # Only one input element per prompt when history is disabled.
        assert prompt.count("<|plamo:tag|>input") == 1


async def test_failed_chunk_is_split_and_retried() -> None:
    text = "One two three four five six. Seven eight nine ten eleven twelve. "
    settings = _settings(llama_context=120, max_output_tokens=32)

    def fail_big(prompt: str, source: str) -> bool:
        return len(source) > 15

    client = FakeClient(fail_when=fail_big)
    outcome = await _translator(settings).translate(
        client, text, PromptOptions(target_lang="ja"), model="2b", use_history=False
    )
    assert outcome.translation == text.upper()
    assert outcome.chunks > 2
    # A failed attempt is retried without history, then split into smaller pieces.
    assert len(client.prompts) > outcome.chunks


async def test_unsplittable_failure_raises_translation_incomplete() -> None:
    client = FakeClient(finish_reason="length")
    with pytest.raises(AppError) as excinfo:
        await _translator().translate(
            client, "Hi", PromptOptions(target_lang="ja"), model="2b", use_history=False
        )
    assert excinfo.value.code == "translation_incomplete"


async def test_cancellation_stops_before_next_chunk() -> None:
    text = "First sentence here. Second sentence there. Third sentence now. "
    settings = _settings(llama_context=120, max_output_tokens=32)
    client = FakeClient()

    def cancel() -> None:
        if len(client.prompts) >= 1:
            raise AppError("job_cancelled", "cancelled", status=409)

    with pytest.raises(AppError) as excinfo:
        await _translator(settings).translate(
            client,
            text,
            PromptOptions(target_lang="ja"),
            model="2b",
            use_history=False,
            check_cancelled=cancel,
        )
    assert excinfo.value.code == "job_cancelled"
    assert len(client.prompts) == 1


async def test_llama_timeout_is_mapped_to_timeout() -> None:
    client = FakeClient(raise_error=LlamaError("llama-server timed out (/v1/completions)"))
    with pytest.raises(AppError) as excinfo:
        await _translator().translate(
            client, "Hello.", PromptOptions(target_lang="ja"), model="2b", use_history=False
        )
    assert excinfo.value.code == "timeout"
    assert excinfo.value.status == 504


async def test_llama_http_error_is_mapped_to_unavailable() -> None:
    client = FakeClient(raise_error=LlamaError("server exploded", status=500, body="boom"))
    with pytest.raises(AppError) as excinfo:
        await _translator().translate(
            client, "Hello.", PromptOptions(target_lang="ja"), model="2b", use_history=False
        )
    assert excinfo.value.code == "llama_unavailable"
    assert excinfo.value.status == 503
    assert excinfo.value.details["http_status"] == 500


async def test_validation_rejects_unsupported_language() -> None:
    client = FakeClient()
    with pytest.raises(AppError) as excinfo:
        await _translator().translate(
            client, "Hello.", PromptOptions(target_lang="xx"), model="2b"
        )
    assert excinfo.value.code == "invalid_request"


async def test_validation_rejects_form_for_non_japanese() -> None:
    client = FakeClient()
    with pytest.raises(AppError) as excinfo:
        await _translator().translate(
            client, "Hello.", PromptOptions(target_lang="en", form="plain"), model="2b"
        )
    assert excinfo.value.code == "invalid_request"


async def test_validation_rejects_reserved_pfml_tokens() -> None:
    client = FakeClient()
    with pytest.raises(AppError) as excinfo:
        await _translator().translate(
            client,
            "Bad <|plamo:tag|> input.",
            PromptOptions(target_lang="ja"),
            model="2b",
        )
    assert excinfo.value.code == "invalid_request"


async def test_context_too_small_raises() -> None:
    settings = _settings(llama_context=64, max_output_tokens=32)
    client = FakeClient()
    with pytest.raises(AppError) as excinfo:
        await _translator(settings).translate(
            client,
            "Hello.",
            PromptOptions(target_lang="ja", context="Some context. " * 50),
            model="2b",
        )
    assert excinfo.value.code == "context_too_small"
