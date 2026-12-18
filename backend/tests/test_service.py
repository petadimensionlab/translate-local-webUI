from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.config import Settings
from app.llama import CompletionResult
from app.pfml3 import PromptOptions
from app.scheduler import InferenceScheduler
from app.service import TranslationService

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
    def __init__(self, *, corrupt_markers: bool = False):
        self.prompts: list[str] = []
        self.corrupt_markers = corrupt_markers

    async def tokenize(self, content, *, add_special=False, parse_special=True):
        toks = TOKEN_RE.findall(content)
        return ([1] if add_special else []) + list(range(len(toks)))

    def _current_input(self, prompt: str) -> str:
        matches = INPUT_RE.findall(prompt)
        return matches[-1] if matches else ""

    async def complete(self, prompt: str, *, max_tokens: int) -> CompletionResult:
        self.prompts.append(prompt)
        source = self._current_input(prompt)
        text = source.upper()
        if self.corrupt_markers:
            text = re.sub(r"\u27e6[^\u27e6\u27e7]*\u27e7", "", text)
        return CompletionResult(
            text=text,
            finish_reason="stop",
            prompt_tokens=10,
            completion_tokens=5,
        )


class FakeManager:
    def __init__(self, client: FakeClient, n_ctx: int = 512):
        self._client = client
        self._n_ctx = n_ctx
        self.requested: list[str] = []

    async def ensure_model(self, model: str) -> str:
        self.requested.append(model)
        return model

    async def client(self) -> FakeClient:
        return self._client

    @property
    def n_ctx(self) -> int:
        return self._n_ctx


def _service(client: FakeClient, settings: Settings | None = None) -> TranslationService:
    settings = settings or _settings()
    return TranslationService(FakeManager(client, settings.llama_context), InferenceScheduler(), settings)


async def test_prepare_returns_client_and_model() -> None:
    client = FakeClient()
    service = _service(client)
    prepared_client, key, n_ctx = await service.prepare("8b")
    assert prepared_client is client
    assert key == "8b"
    assert n_ctx == 512


async def test_txt_document_preserves_raw_and_uses_history() -> None:
    client = FakeClient()
    service = _service(client)
    outcome = await service.translate_document(
        client,
        "2b",
        "First line.\n\nSecond line.\n",
        "txt",
        PromptOptions(target_lang="ja"),
    )
    assert outcome.translation == "FIRST LINE.\n\nSECOND LINE.\n"
    assert outcome.units == 2
    assert len(client.prompts) == 2
    # The second unit receives the previous pair as history.
    second = client.prompts[1]
    assert "<|plamo:tag|>input<|plamo:msg|>First line." in second
    assert "<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>ja<|plamo:msg|>FIRST LINE." in second


async def test_history_can_be_disabled_for_documents() -> None:
    client = FakeClient()
    service = _service(client)
    outcome = await service.translate_document(
        client,
        "2b",
        "First line.\n\nSecond line.\n",
        "txt",
        PromptOptions(target_lang="ja"),
        use_history=False,
    )
    assert outcome.translation == "FIRST LINE.\n\nSECOND LINE.\n"
    for prompt in client.prompts:
        assert prompt.count("<|plamo:tag|>input") == 1


async def test_inline_markers_are_restored() -> None:
    client = FakeClient()
    service = _service(client)
    outcome = await service.translate_document(
        client,
        "2b",
        "Use `code` now.\n",
        "md",
        PromptOptions(target_lang="ja"),
    )
    assert outcome.translation == "USE `code` NOW.\n"


async def test_damaged_markers_fall_back_to_prose_runs() -> None:
    client = FakeClient(corrupt_markers=True)
    service = _service(client)
    outcome = await service.translate_document(
        client,
        "2b",
        "Use `code` now.\n",
        "md",
        PromptOptions(target_lang="ja"),
    )
    assert outcome.translation == "USE `code` NOW.\n"
    assert "\u27e6" not in outcome.translation
    # One masked attempt plus two prose runs ("Use " and " now.").
    assert len(client.prompts) == 3


async def test_on_unit_reports_progress_and_cancel_is_checked() -> None:
    client = FakeClient()
    service = _service(client)
    progress: list[tuple[int, int]] = []
    outcome = await service.translate_document(
        client,
        "2b",
        "First line.\n\nSecond line.\n",
        "txt",
        PromptOptions(target_lang="ja"),
        on_unit=lambda done, total: progress.append((done, total)),
    )
    assert outcome.units == 2
    assert progress == [(1, 2), (2, 2)]

    from app.errors import AppError

    def cancel() -> None:
        if len(client.prompts) >= 1:
            raise AppError("job_cancelled", "cancelled", status=409)

    with pytest.raises(AppError) as excinfo:
        await service.translate_document(
            client,
            "2b",
            "First line.\n\nSecond line.\n",
            "txt",
            PromptOptions(target_lang="ja"),
            check_cancelled=cancel,
        )
    assert excinfo.value.code == "job_cancelled"
