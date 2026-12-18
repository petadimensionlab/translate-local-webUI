"""In-memory batch translation jobs with progress events and ZIP output."""

from __future__ import annotations

import asyncio
import io
import json
import uuid
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import MODEL_SPECS, Settings
from .errors import AppError
from .formats import detect_format, parse_format
from .pfml3 import PromptOptions
from .service import TranslationService


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_filename(name: str) -> str:
    base = Path((name or "").replace("\\", "/")).name.strip()
    return base or "file.txt"


def _error_payload(exc: AppError) -> dict:
    payload: dict = {"code": exc.code, "message": exc.message}
    if exc.details:
        payload["details"] = exc.details
    return payload


@dataclass
class FileRecord:
    id: str
    filename: str
    format: str
    size: int
    original: str
    units_total: int
    status: str = "pending"
    progress: float = 0.0
    units_done: int = 0
    error: dict | None = None
    output: str | None = None


@dataclass
class JobRecord:
    id: str
    options: dict
    model: str
    files: list[FileRecord]
    status: str = "queued"
    created_at: str = _now()
    updated_at: str = _now()
    error: dict | None = None
    cancel_requested: bool = False
    subscribers: list[asyncio.Queue] = field(default_factory=list)
    task: asyncio.Task | None = None

    def touch(self) -> None:
        self.updated_at = _now()


class JobManager:
    def __init__(
        self,
        service: TranslationService,
        settings: Settings,
        *,
        max_jobs: int = 50,
    ):
        self.service = service
        self.settings = settings
        self.max_jobs = max_jobs
        self._jobs: OrderedDict[str, JobRecord] = OrderedDict()

    # -- lifecycle ---------------------------------------------------------

    def create_job(
        self,
        uploads: list[tuple[str, bytes]],
        *,
        target_lang: str,
        source_lang: str | None,
        form: str | None,
        context: str | None,
        glossary: list[tuple[str, str]],
        model: str | None,
        use_history: bool,
    ) -> JobRecord:
        if not uploads:
            raise AppError("invalid_request", "Attach at least one file.", status=400)
        if len(uploads) > self.settings.max_files_per_job:
            raise AppError(
                "invalid_request",
                f"Too many files ({len(uploads)}). The limit is {self.settings.max_files_per_job}.",
                status=400,
            )

        options = PromptOptions(
            source_lang=source_lang or None,
            target_lang=target_lang,
            form=form or None,
            context=context or None,
            glossary=glossary,
        )
        self.service.translator.validate("", options, [])

        model_key = (model or self.settings.active_model).strip().lower()
        if model_key not in MODEL_SPECS:
            raise AppError(
                "invalid_request",
                f"Unknown model {model_key!r}. Available models: {', '.join(MODEL_SPECS)}.",
                status=400,
            )

        files: list[FileRecord] = []
        for raw_name, data in uploads:
            filename = _clean_filename(raw_name)
            fmt = detect_format(filename)
            if fmt is None:
                raise AppError(
                    "unsupported_format",
                    f"Unsupported file type: {filename}. Supported: .txt, .md, .markdown, .srt, .vtt.",
                    status=400,
                    details={"filename": filename},
                )
            if len(data) > self.settings.max_file_bytes:
                raise AppError(
                    "file_too_large",
                    f"{filename} is larger than the {self.settings.max_file_bytes} byte limit.",
                    status=413,
                    details={"filename": filename, "size": len(data)},
                )
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise AppError(
                    "invalid_request",
                    f"{filename} is not valid UTF-8 text.",
                    status=400,
                    details={"filename": filename},
                ) from exc
            try:
                document = parse_format(text, fmt)
            except ValueError as exc:
                raise AppError("unsupported_format", str(exc), status=400) from exc
            files.append(
                FileRecord(
                    id=uuid.uuid4().hex[:12],
                    filename=filename,
                    format=fmt,
                    size=len(data),
                    original=text,
                    units_total=document.unit_count,
                )
            )

        self._prune()
        job = JobRecord(
            id=uuid.uuid4().hex,
            options={
                "source_lang": options.source_lang,
                "target_lang": options.target_lang,
                "form": options.form,
                "context": options.context,
                "glossary": [
                    {"source": source, "target": target} for source, target in glossary
                ],
                "use_history": use_history,
            },
            model=model_key,
            files=files,
        )
        self._jobs[job.id] = job
        self._publish(job)
        job.task = asyncio.create_task(self._run(job))
        return job

    async def shutdown(self) -> None:
        tasks = [job.task for job in self._jobs.values() if job.task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    def _prune(self) -> None:
        while len(self._jobs) >= self.max_jobs:
            victim = None
            for job_id, job in self._jobs.items():
                if job.status in ("completed", "failed", "cancelled") and (
                    job.task is None or job.task.done()
                ):
                    victim = job_id
                    break
            if victim is None:
                break
            self._jobs.pop(victim, None)

    def get(self, job_id: str) -> JobRecord:
        job = self._jobs.get(job_id)
        if job is None:
            raise AppError("invalid_request", f"Unknown job id {job_id!r}.", status=404)
        return job

    # -- snapshots and events ---------------------------------------------

    def _file_out(self, job_id: str, file: FileRecord) -> dict:
        return {
            "id": file.id,
            "filename": file.filename,
            "format": file.format,
            "size": file.size,
            "status": file.status,
            "progress": round(file.progress, 4),
            "units_done": file.units_done,
            "units_total": file.units_total,
            "error": file.error,
            "download_url": (
                f"/api/jobs/{job_id}/files/{file.id}" if file.status == "completed" else None
            ),
        }

    def snapshot(self, job: JobRecord) -> dict:
        files = job.files
        units_total = sum(f.units_total for f in files)
        units_done = sum(f.units_done for f in files)
        if units_total > 0:
            progress = units_done / units_total
        else:
            completed = sum(1 for f in files if f.status == "completed")
            progress = completed / len(files) if files else 0.0
        has_completed = any(f.status == "completed" for f in files)
        can_retry = job.status in ("failed", "cancelled") and any(
            f.status in ("failed", "cancelled") for f in files
        )
        return {
            "id": job.id,
            "status": job.status,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "options": job.options,
            "model": job.model,
            "progress": round(progress, 4),
            "units_done": units_done,
            "units_total": units_total,
            "files": [self._file_out(job.id, f) for f in files],
            "error": job.error,
            "download_zip_url": (
                f"/api/jobs/{job.id}/download.zip" if has_completed else None
            ),
            "can_retry": can_retry,
        }

    def _publish(self, job: JobRecord, *, done: bool = False) -> None:
        payload = {"type": "done" if done else "job", "job": self.snapshot(job)}
        for queue in list(job.subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    def subscribe(self, job: JobRecord) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=32)
        job.subscribers.append(queue)
        return queue

    def unsubscribe(self, job: JobRecord, queue: asyncio.Queue) -> None:
        try:
            job.subscribers.remove(queue)
        except ValueError:
            pass

    # -- worker -----------------------------------------------------------

    def _check_cancel(self, job: JobRecord) -> None:
        if job.cancel_requested:
            raise AppError("job_cancelled", "The job was cancelled.", status=409)

    def _options(self, job: JobRecord) -> PromptOptions:
        options = job.options
        return PromptOptions(
            source_lang=options.get("source_lang"),
            target_lang=options["target_lang"],
            form=options.get("form"),
            context=options.get("context"),
            glossary=[
                (item["source"], item["target"])
                for item in options.get("glossary", [])
            ],
        )

    async def _run(self, job: JobRecord) -> None:
        try:
            if job.cancel_requested:
                self._finalize_cancelled(job)
                return
            job.status = "running"
            job.touch()
            self._publish(job)

            client, model_key, n_ctx = await self.service.prepare(job.model)
            if job.cancel_requested:
                self._finalize_cancelled(job)
                return

            options = self._options(job)
            use_history = bool(job.options.get("use_history", True))

            for file in job.files:
                if job.cancel_requested:
                    break
                if file.status != "pending":
                    continue
                file.status = "running"
                file.units_done = 0
                file.progress = 0.0
                file.error = None
                job.touch()
                self._publish(job)

                def on_unit(done: int, total: int, current: FileRecord = file) -> None:
                    current.units_done = done
                    current.progress = (done / total) if total else 1.0
                    job.touch()
                    self._publish(job)

                try:
                    outcome = await self.service.translate_document(
                        client,
                        model_key,
                        file.original,
                        file.format,
                        options,
                        use_history=use_history,
                        history=[],
                        n_ctx=n_ctx,
                        check_cancelled=lambda: self._check_cancel(job),
                        on_unit=on_unit,
                    )
                except AppError as exc:
                    if exc.code == "job_cancelled":
                        file.status = "cancelled"
                        file.progress = 0.0
                        file.error = None
                        job.touch()
                        self._publish(job)
                        break
                    file.status = "failed"
                    file.error = _error_payload(exc)
                    file.progress = 1.0
                    job.touch()
                    self._publish(job)
                    continue
                except asyncio.CancelledError:
                    file.status = "cancelled"
                    raise
                except Exception as exc:  # pragma: no cover - defensive
                    file.status = "failed"
                    file.error = {"code": "internal_error", "message": str(exc)}
                    file.progress = 1.0
                    job.touch()
                    self._publish(job)
                    continue

                file.output = outcome.translation
                file.status = "completed"
                file.units_done = file.units_total
                file.progress = 1.0
                file.error = None
                job.touch()
                self._publish(job)

            self._finalize(job)
        except AppError as exc:
            self._fail_job(job, _error_payload(exc))
        except asyncio.CancelledError:
            for file in job.files:
                if file.status in ("pending", "running"):
                    file.status = "cancelled"
            job.status = "cancelled"
            job.touch()
            self._publish(job, done=True)
            raise
        except Exception as exc:  # pragma: no cover - defensive
            self._fail_job(job, {"code": "internal_error", "message": str(exc)})

    def _finalize(self, job: JobRecord) -> None:
        if job.cancel_requested:
            self._finalize_cancelled(job)
            return
        if all(f.status == "completed" for f in job.files):
            job.status = "completed"
            job.error = None
        else:
            job.status = "failed"
            first = next((f.error for f in job.files if f.error is not None), None)
            job.error = first or {"code": "translation_failed", "message": "Some files failed."}
        job.touch()
        self._publish(job, done=True)

    def _finalize_cancelled(self, job: JobRecord) -> None:
        for file in job.files:
            if file.status in ("pending", "running"):
                file.status = "cancelled"
                file.progress = 0.0
        job.status = "cancelled"
        job.touch()
        self._publish(job, done=True)

    def _fail_job(self, job: JobRecord, error: dict) -> None:
        for file in job.files:
            if file.status in ("pending", "running"):
                file.status = "failed"
                file.error = error
                file.progress = 1.0
        job.status = "failed"
        job.error = error
        job.touch()
        self._publish(job, done=True)

    # -- control endpoints -------------------------------------------------

    def cancel(self, job_id: str) -> dict:
        job = self.get(job_id)
        if job.status in ("completed", "failed", "cancelled"):
            return self.snapshot(job)
        job.cancel_requested = True
        job.touch()
        self._publish(job)
        return self.snapshot(job)

    def retry(self, job_id: str) -> dict:
        job = self.get(job_id)
        if job.status in ("queued", "running"):
            raise AppError("invalid_request", "The job is still active.", status=409)
        retryable = [
            file for file in job.files if file.status in ("failed", "cancelled")
        ]
        if not retryable:
            raise AppError(
                "invalid_request", "This job has no failed files to retry.", status=409
            )
        job.cancel_requested = False
        job.error = None
        for file in retryable:
            file.status = "pending"
            file.units_done = 0
            file.progress = 0.0
            file.error = None
            file.output = None
        job.status = "queued"
        job.touch()
        self._publish(job)
        job.task = asyncio.create_task(self._run(job))
        return self.snapshot(job)

    # -- downloads ---------------------------------------------------------

    def file_output(self, job_id: str, file_id: str) -> tuple[str, str]:
        job = self.get(job_id)
        file = next((f for f in job.files if f.id == file_id), None)
        if file is None:
            raise AppError("invalid_request", f"Unknown file id {file_id!r}.", status=404)
        if file.status != "completed" or file.output is None:
            raise AppError(
                "invalid_request",
                "The translated file is not ready yet.",
                status=409,
                details={"status": file.status},
            )
        return file.filename, file.output

    def zip_bytes(self, job_id: str) -> tuple[str, bytes]:
        job = self.get(job_id)
        completed = [f for f in job.files if f.status == "completed" and f.output is not None]
        if not completed:
            raise AppError(
                "invalid_request", "No translated files are available yet.", status=409
            )
        buffer = io.BytesIO()
        used: set[str] = set()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in completed:
                name = file.filename
                if name in used:
                    stem = Path(name).stem
                    suffix = Path(name).suffix
                    counter = 2
                    while f"{stem}-{counter}{suffix}" in used:
                        counter += 1
                    name = f"{stem}-{counter}{suffix}"
                used.add(name)
                archive.writestr(name, file.output)
        return f"translations-{job.id[:8]}.zip", buffer.getvalue()

    def job_json(self, job: JobRecord) -> str:
        return json.dumps(self.snapshot(job), ensure_ascii=False)
