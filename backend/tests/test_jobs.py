from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from app.config import Settings
from app.errors import AppError
from app.jobs import JobManager
from app.llama import CompletionResult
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
    def __init__(self) -> None:
        self.fail_on: str | None = None

    async def tokenize(self, content, *, add_special=False, parse_special=True):
        toks = TOKEN_RE.findall(content)
        return ([1] if add_special else []) + list(range(len(toks)))

    async def complete(self, prompt: str, *, max_tokens: int) -> CompletionResult:
        matches = INPUT_RE.findall(prompt)
        source = matches[-1] if matches else ""
        if self.fail_on and self.fail_on in source:
            from app.llama import LlamaError

            raise LlamaError("simulated llama failure")
        return CompletionResult(
            text=source.upper(),
            finish_reason="stop",
            prompt_tokens=10,
            completion_tokens=5,
        )


class FakeManager:
    def __init__(self, client: FakeClient, n_ctx: int = 512):
        self._client = client
        self._n_ctx = n_ctx

    async def ensure_model(self, model: str) -> str:
        return model

    async def client(self) -> FakeClient:
        return self._client

    @property
    def n_ctx(self) -> int:
        return self._n_ctx


def _manager(client: FakeClient) -> JobManager:
    settings = _settings()
    service = TranslationService(
        FakeManager(client, settings.llama_context), InferenceScheduler(), settings
    )
    return JobManager(service, settings)


async def test_job_runs_all_files_and_builds_zip() -> None:
    client = FakeClient()
    jobs = _manager(client)
    record = jobs.create_job(
        [
            ("notes.txt", "hello world\n".encode()),
            ("README.md", b"# Title\n\nUse `code` here.\n"),
        ],
        target_lang="ja",
        source_lang=None,
        form=None,
        context=None,
        glossary=[],
        model="2b",
        use_history=True,
    )
    await record.task
    snap = jobs.snapshot(record)
    assert snap["status"] == "completed"
    assert snap["progress"] == 1.0
    assert snap["download_zip_url"] == f"/api/jobs/{record.id}/download.zip"
    assert snap["can_retry"] is False
    assert [f["status"] for f in snap["files"]] == ["completed", "completed"]

    filename, data = jobs.zip_bytes(record.id)
    assert filename.startswith("translations-")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(archive.namelist())
        assert names == ["README.md", "notes.txt"]
        assert archive.read("notes.txt").decode() == "HELLO WORLD\n"
        assert archive.read("README.md").decode() == "# TITLE\n\nUSE `code` HERE.\n"


async def test_zip_deduplicates_same_basename() -> None:
    client = FakeClient()
    jobs = _manager(client)
    record = jobs.create_job(
        [("a.txt", b"one\n"), ("a.txt", b"two\n")],
        target_lang="ja",
        source_lang=None,
        form=None,
        context=None,
        glossary=[],
        model="2b",
        use_history=True,
    )
    await record.task
    _, data = jobs.zip_bytes(record.id)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert sorted(archive.namelist()) == ["a-2.txt", "a.txt"]


async def test_unsupported_format_rejects_whole_batch() -> None:
    client = FakeClient()
    jobs = _manager(client)
    with pytest.raises(AppError) as excinfo:
        jobs.create_job(
            [("ok.txt", b"hello\n"), ("bad.pdf", b"%PDF")],
            target_lang="ja",
            source_lang=None,
            form=None,
            context=None,
            glossary=[],
            model="2b",
            use_history=True,
        )
    assert excinfo.value.code == "unsupported_format"
    assert excinfo.value.status == 400
    assert jobs._jobs == {}


async def test_invalid_utf8_rejected() -> None:
    jobs = _manager(FakeClient())
    with pytest.raises(AppError) as excinfo:
        jobs.create_job(
            [("bad.txt", b"\xff\xfe\x00")],
            target_lang="ja",
            source_lang=None,
            form=None,
            context=None,
            glossary=[],
            model="2b",
            use_history=True,
        )
    assert excinfo.value.code == "invalid_request"


async def test_file_failure_keeps_other_outputs_and_retry_recovers() -> None:
    client = FakeClient()
    client.fail_on = "FAIL"
    jobs = _manager(client)
    record = jobs.create_job(
        [
            ("good.txt", b"ok line\n"),
            ("bad.txt", b"FAIL line\n"),
        ],
        target_lang="ja",
        source_lang=None,
        form=None,
        context=None,
        glossary=[],
        model="2b",
        use_history=True,
    )
    await record.task
    snap = jobs.snapshot(record)
    assert snap["status"] == "failed"
    assert snap["can_retry"] is True
    files = {f["filename"]: f for f in snap["files"]}
    assert files["good.txt"]["status"] == "completed"
    assert files["good.txt"]["download_url"] is not None
    assert files["bad.txt"]["status"] == "failed"
    assert files["bad.txt"]["error"]["code"] == "llama_unavailable"
    assert snap["download_zip_url"] is not None

    client.fail_on = None
    retried = jobs.retry(record.id)
    assert retried["status"] == "queued"
    await record.task
    snap = jobs.snapshot(record)
    assert snap["status"] == "completed"
    assert snap["can_retry"] is False
    files = {f["filename"]: f for f in snap["files"]}
    assert files["bad.txt"]["status"] == "completed"
    assert files["good.txt"]["status"] == "completed"


async def test_cancel_and_retry_cancelled_job() -> None:
    client = FakeClient()
    jobs = _manager(client)
    record = jobs.create_job(
        [("a.txt", b"line one\n")],
        target_lang="ja",
        source_lang=None,
        form=None,
        context=None,
        glossary=[],
        model="2b",
        use_history=True,
    )
    jobs.cancel(record.id)
    await record.task
    snap = jobs.snapshot(record)
    assert snap["status"] == "cancelled"
    assert snap["files"][0]["status"] == "cancelled"
    assert snap["can_retry"] is True

    retried = jobs.retry(record.id)
    assert retried["status"] == "queued"
    await record.task
    snap = jobs.snapshot(record)
    assert snap["status"] == "completed"
    assert snap["files"][0]["status"] == "completed"


async def test_events_queue_gets_snapshots_and_done() -> None:
    client = FakeClient()
    jobs = _manager(client)
    record = jobs.create_job(
        [("a.txt", b"hello\n")],
        target_lang="ja",
        source_lang=None,
        form=None,
        context=None,
        glossary=[],
        model="2b",
        use_history=True,
    )
    queue = jobs.subscribe(record)
    await record.task
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    assert events
    assert events[-1]["type"] == "done"
    assert events[-1]["job"]["status"] == "completed"
    jobs.unsubscribe(record, queue)
    assert queue not in record.subscribers


async def test_unknown_job_and_file_errors() -> None:
    jobs = _manager(FakeClient())
    with pytest.raises(AppError) as excinfo:
        jobs.get("missing")
    assert excinfo.value.status == 404

    record = jobs.create_job(
        [("a.txt", b"hello\n")],
        target_lang="ja",
        source_lang=None,
        form=None,
        context=None,
        glossary=[],
        model="2b",
        use_history=True,
    )
    with pytest.raises(AppError) as excinfo:
        jobs.file_output(record.id, "nope")
    assert excinfo.value.status == 404
    await record.task
