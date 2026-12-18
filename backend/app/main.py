"""FastAPI application: translation API, batch jobs, and static web UI hosting."""

from __future__ import annotations

import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import TypeAdapter, ValidationError

from .config import MODEL_SPECS, Settings
from .errors import AppError
from .jobs import JobManager
from .languages import language_list
from .llama import LlamaServerManager
from .scheduler import InferenceScheduler
from .schemas import (
    GlossaryTerm,
    HealthResponse,
    JobCreatedResponse,
    JobOut,
    LoadModelRequest,
    TranslateRequest,
    TranslateResponse,
)
from .service import TranslationService

TERMINAL_JOB_STATUSES = ("completed", "failed", "cancelled")
_GLOSSARY_ADAPTER = TypeAdapter(list[GlossaryTerm])


def _model_list(settings: Settings, manager: LlamaServerManager) -> list[dict]:
    active = manager.active_model
    models: list[dict] = []
    for key, spec in MODEL_SPECS.items():
        path = settings.models_dir / spec.filename
        models.append(
            {
                "key": key,
                "label": spec.label,
                "filename": spec.filename,
                "repo": spec.repo,
                "quant": spec.quant,
                "approx_size": spec.approx_size,
                "available": path.is_file(),
                "active": active == key,
                "loaded": active == key and manager.status()["running"],
                "download_command": (
                    f"hf download {spec.repo} {spec.filename} --local-dir models"
                ),
            }
        )
    return models


def _parse_glossary(raw: str | None) -> list[tuple[str, str]]:
    if raw is None or raw.strip() == "":
        return []
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise AppError(
            "invalid_request", "glossary must be a JSON array of {source, target}.", status=400
        ) from exc
    if not isinstance(data, list):
        raise AppError(
            "invalid_request", "glossary must be a JSON array of {source, target}.", status=400
        )
    try:
        terms = _GLOSSARY_ADAPTER.validate_python(data)
    except ValidationError as exc:
        raise AppError(
            "invalid_request", f"Invalid glossary entry: {exc.errors()[0].get('msg', 'invalid')}", status=400
        ) from exc
    if len(terms) > 500:
        raise AppError("invalid_request", "Too many glossary entries (limit 500).", status=400)
    return [(term.source, term.target) for term in terms]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.load()
    manager = LlamaServerManager(settings)
    scheduler = InferenceScheduler(max_queue=settings.max_queue)
    service = TranslationService(manager, scheduler, settings)
    job_manager = JobManager(service, settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            await job_manager.shutdown()
            await manager.stop()

    app = FastAPI(
        title="PLaMo 3 Translate local API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.manager = manager
    app.state.scheduler = scheduler
    app.state.service = service
    app.state.jobs = job_manager

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Content-Type", "X-API-Token", "Authorization"],
        )

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=exc.to_body())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {"loc": [], "msg": "invalid request"}
        loc = ".".join(str(part) for part in first.get("loc", []) if part != "body")
        message = first.get("msg", "invalid request")
        body = {
            "error": {
                "code": "invalid_request",
                "message": f"{loc}: {message}" if loc else message,
                "details": {"errors": json.loads(json.dumps(errors, default=str))},
            }
        }
        return JSONResponse(status_code=422, content=body)

    def require_token(
        request: Request,
        x_api_token: str | None = Header(default=None, alias="X-API-Token"),
        authorization: str | None = Header(default=None),
    ) -> None:
        expected = request.app.state.settings.api_token
        if not expected:
            return
        provided = x_api_token or ""
        if not provided and authorization and authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()
        if not provided or not secrets.compare_digest(provided, expected):
            raise AppError(
                "unauthorized", "Missing or invalid API token.", status=401
            )

    # -- health -----------------------------------------------------------

    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        status = manager.status()
        return HealthResponse(
            status="ok" if status["running"] else "idle",
            llama_mode=status["mode"],
            active_model=status["active_model"],
            models_dir=str(settings.models_dir),
            llama_context=manager.n_ctx,
            llama_running=bool(status["running"]),
            available_models=[
                key for key in MODEL_SPECS if (settings.models_dir / MODEL_SPECS[key].filename).is_file()
            ],
        )

    # -- models -----------------------------------------------------------

    @app.get("/api/models")
    async def list_models() -> dict:
        status = manager.status()
        return {
            "models": _model_list(settings, manager),
            "active_model": status["active_model"],
            "mode": status["mode"],
            "running": status["running"],
            "n_ctx": manager.n_ctx,
            "configured_context": settings.effective_context_limit,
            "max_output_tokens": settings.max_output_tokens,
            "max_queue": settings.max_queue,
            "last_error": status["last_error"],
        }

    @app.post("/api/models/load", dependencies=[Depends(require_token)])
    async def load_model(payload: LoadModelRequest) -> dict:
        status = await manager.load_model(payload.model)
        return {
            "status": status,
            "active_model": status["active_model"],
            "models": _model_list(settings, manager),
        }

    @app.get("/api/languages")
    async def languages() -> dict:
        return {"languages": language_list()}

    # -- single text translation ------------------------------------------

    @app.post("/api/translate", dependencies=[Depends(require_token)])
    async def translate(payload: TranslateRequest) -> TranslateResponse:
        client, model_key, n_ctx = await service.prepare(payload.model)
        options = service.options_from_request(
            source_lang=payload.source_lang,
            target_lang=payload.target_lang,
            form=payload.form,
            context=payload.context,
            glossary=[(term.source, term.target) for term in payload.glossary],
        )
        history = [(pair.source, pair.target) for pair in payload.history]
        outcome = await service.translate_text(
            client,
            model_key,
            payload.text,
            options,
            use_history=payload.use_history,
            history=history,
            n_ctx=n_ctx,
        )
        return TranslateResponse(
            translation=outcome.translation,
            source_lang=options.source_lang,
            target_lang=options.target_lang,
            form=options.form,
            model=model_key,
            chunks=outcome.chunks,
            usage=outcome.usage,
        )

    # -- batch jobs -------------------------------------------------------

    @app.post("/api/jobs", dependencies=[Depends(require_token)], response_model=JobCreatedResponse)
    async def create_job(
        files: list[UploadFile] = File(...),
        target_lang: str = Form(...),
        source_lang: str | None = Form(default=None),
        form: str | None = Form(default=None),
        context: str | None = Form(default=None),
        glossary: str | None = Form(default=None),
        model: str | None = Form(default=None),
        use_history: bool = Form(default=True),
    ) -> JobCreatedResponse:
        uploads: list[tuple[str, bytes]] = []
        for upload in files:
            data = await upload.read()
            uploads.append((upload.filename or "file.txt", data))
        terms = _parse_glossary(glossary)
        record = job_manager.create_job(
            uploads,
            target_lang=target_lang,
            source_lang=source_lang,
            form=form,
            context=context,
            glossary=terms,
            model=model,
            use_history=use_history,
        )
        return JobCreatedResponse(job=job_manager.snapshot(record))

    @app.get(
        "/api/jobs/{job_id}",
        response_model=JobOut,
        dependencies=[Depends(require_token)],
    )
    async def get_job(job_id: str) -> JobOut:
        return JobOut(**job_manager.snapshot(job_manager.get(job_id)))

    @app.post("/api/jobs/{job_id}/cancel", dependencies=[Depends(require_token)])
    async def cancel_job(job_id: str) -> JobOut:
        return JobOut(**job_manager.cancel(job_id))

    @app.post("/api/jobs/{job_id}/retry", dependencies=[Depends(require_token)])
    async def retry_job(job_id: str) -> JobOut:
        return JobOut(**job_manager.retry(job_id))

    @app.get("/api/jobs/{job_id}/events", dependencies=[Depends(require_token)])
    async def job_events(request: Request, job_id: str) -> StreamingResponse:
        job = job_manager.get(job_id)
        queue = job_manager.subscribe(job)
        initial = job_manager.snapshot(job)

        async def stream():
            try:
                yield _sse("job", initial)
                if initial["status"] in TERMINAL_JOB_STATUSES:
                    return
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    yield _sse(payload["type"], payload["job"])
                    if payload["type"] == "done":
                        break
            finally:
                job_manager.unsubscribe(job, queue)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.get("/api/jobs/{job_id}/files/{file_id}", dependencies=[Depends(require_token)])
    async def download_file(job_id: str, file_id: str) -> Response:
        filename, output = job_manager.file_output(job_id, file_id)
        media_type = "text/markdown; charset=utf-8" if filename.lower().endswith((".md", ".markdown")) else "text/plain; charset=utf-8"
        return Response(
            content=output.encode("utf-8"),
            media_type=media_type,
            headers=_attachment_headers(filename),
        )

    @app.get("/api/jobs/{job_id}/download.zip", dependencies=[Depends(require_token)])
    async def download_zip(job_id: str) -> Response:
        filename, data = job_manager.zip_bytes(job_id)
        return Response(
            content=data,
            media_type="application/zip",
            headers=_attachment_headers(filename),
        )

    # -- static web UI ----------------------------------------------------

    web_dist = Path(settings.web_dist)
    if (web_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="web")
    else:

        @app.get("/")
        async def root() -> dict:
            return {
                "name": "PLaMo 3 Translate local Web UI",
                "web_dist": str(web_dist),
                "message": "The frontend is not built yet. Run `cd web && npm install && npm run build`.",
                "api_docs": "/api/docs",
            }

    return app


def _attachment_headers(filename: str) -> dict[str, str]:
    ascii_name = filename.encode("ascii", errors="replace").decode("ascii").replace('"', "_")
    quoted = quote(filename, safe="")
    return {
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}"
    }


def _sse(event: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


app = create_app()
