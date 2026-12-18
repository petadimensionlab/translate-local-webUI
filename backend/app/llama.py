"""HTTP client and process manager for llama-server."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .config import MODEL_SPECS, Settings
from .errors import AppError


class LlamaError(Exception):
    """Transport or protocol error talking to llama-server."""

    def __init__(self, message: str, *, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.body = body


@dataclass
class CompletionResult:
    text: str
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None


STOP_SEQUENCES = ["<|plamo:tag|>", "<|plamo:bos|>"]


class LlamaClient:
    def __init__(self, base_url: str, *, timeout: float = 180.0, connect_timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout, connect=connect_timeout),
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise LlamaError(f"llama-server timed out ({path})") from exc
        except httpx.HTTPError as exc:
            raise LlamaError(f"llama-server connection failed ({path}): {exc}") from exc
        if response.status_code >= 400:
            body = response.text[:500]
            raise LlamaError(
                f"llama-server returned HTTP {response.status_code} for {path}",
                status=response.status_code,
                body=body,
            )
        return response

    async def health(self) -> bool:
        try:
            response = await self._client.get("/health", timeout=httpx.Timeout(2.0, connect=1.0))
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def props(self) -> dict[str, Any]:
        response = await self._request("GET", "/props")
        try:
            data = response.json()
        except ValueError as exc:
            raise LlamaError("llama-server /props returned invalid JSON") from exc
        return data if isinstance(data, dict) else {}

    async def tokenize(
        self,
        content: str,
        *,
        add_special: bool = False,
        parse_special: bool = True,
    ) -> list[int]:
        response = await self._request(
            "POST",
            "/tokenize",
            json={
                "content": content,
                "add_special": add_special,
                "parse_special": parse_special,
            },
        )
        try:
            data = response.json()
        except ValueError as exc:
            raise LlamaError("llama-server /tokenize returned invalid JSON") from exc
        tokens = data.get("tokens") if isinstance(data, dict) else None
        if not isinstance(tokens, list):
            raise LlamaError("llama-server /tokenize response has no token list")
        return tokens

    async def complete(
        self,
        prompt: str,
        *,
        max_tokens: int,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        payload = {
            "prompt": prompt,
            "temperature": 0,
            "max_tokens": max_tokens,
            "stop": stop if stop is not None else STOP_SEQUENCES,
            "n": 1,
            "stream": False,
            "cache_prompt": False,
        }
        response = await self._request("POST", "/v1/completions", json=payload)
        try:
            data = response.json()
        except ValueError as exc:
            raise LlamaError("llama-server /v1/completions returned invalid JSON") from exc
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise LlamaError("llama-server /v1/completions returned no choices")
        choice = choices[0]
        text = choice.get("text", "")
        if not isinstance(text, str):
            raise LlamaError("llama-server completion text is not a string")
        usage = data.get("usage") or {}
        return CompletionResult(
            text=text,
            finish_reason=choice.get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )


def _normalize_external_url(url: str) -> str:
    normalized = url.strip().rstrip("/")
    if normalized.endswith("/v1"):
        normalized = normalized[: -len("/v1")].rstrip("/")
    return normalized


def _free_port() -> int:
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LlamaServerManager:
    """Owns the single active llama-server process (or an external server)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._client: LlamaClient | None = None
        self._active_model: str | None = None
        self._n_ctx: int | None = None
        self._last_error: str | None = None
        self._log_path: Path | None = None

    @property
    def external_mode(self) -> bool:
        return self.settings.llama_external_url is not None

    @property
    def active_model(self) -> str | None:
        if self.external_mode:
            return self.settings.llama_external_model
        return self._active_model

    @property
    def n_ctx(self) -> int:
        return self._n_ctx if self._n_ctx is not None else self.settings.effective_context_limit

    def status(self) -> dict[str, Any]:
        return {
            "mode": "external" if self.external_mode else "managed",
            "active_model": self.active_model,
            "running": self._client is not None,
            "n_ctx": self.n_ctx,
            "last_error": self._last_error,
        }

    async def client(self) -> LlamaClient:
        if self._client is None:
            raise AppError(
                "llama_unavailable",
                "llama-server is not running. Load a model first.",
                status=503,
            )
        return self._client

    async def ensure_model(self, model: str) -> str:
        """Make sure the requested model is the active one; returns the model key."""
        key = (model or self.settings.active_model).strip().lower()
        if key not in MODEL_SPECS:
            raise AppError(
                "invalid_request",
                f"Unknown model {key!r}. Available models: {', '.join(MODEL_SPECS)}.",
                status=400,
            )
        if self.external_mode:
            expected = self.settings.llama_external_model
            if key != expected:
                raise AppError(
                    "invalid_request",
                    f"This backend is connected to an external llama-server running the {expected!r} model.",
                    status=409,
                )
            async with self._lock:
                await self._ensure_external()
            return key
        async with self._lock:
            if self._active_model == key and self._client is not None:
                return key
            await self._start_managed(key)
            return key

    async def load_model(self, model: str) -> dict[str, Any]:
        key = (model or "").strip().lower()
        if key not in MODEL_SPECS:
            raise AppError(
                "invalid_request",
                f"Unknown model {key!r}. Available models: {', '.join(MODEL_SPECS)}.",
                status=400,
            )
        if self.external_mode:
            await self.ensure_model(key)
            return self.status()
        async with self._lock:
            if self._active_model != key or self._client is None:
                await self._start_managed(key)
            return self.status()

    async def _ensure_external(self) -> None:
        if self._client is not None:
            return
        base_url = _normalize_external_url(self.settings.llama_external_url or "")
        if not base_url:
            raise AppError("llama_unavailable", "LLAMA_EXTERNAL_URL is empty.", status=503)
        client = LlamaClient(base_url, timeout=self.settings.llama_request_timeout)
        try:
            ready = await client.health()
        except Exception:
            ready = False
        if not ready:
            await client.close()
            raise AppError(
                "llama_unavailable",
                f"Cannot reach the external llama-server at {base_url}.",
                status=503,
            )
        try:
            props = await client.props()
        except LlamaError:
            props = {}
        self._n_ctx = _extract_n_ctx(props, self.settings.effective_context_limit)
        self._client = client
        self._active_model = self.settings.llama_external_model
        self._last_error = None

    async def _start_managed(self, key: str) -> None:
        spec = MODEL_SPECS[key]
        model_path = self.settings.models_dir / spec.filename
        if not model_path.is_file():
            self._last_error = f"model file not found: {model_path}"
            raise AppError(
                "model_missing",
                f"Model file {spec.filename} was not found in {self.settings.models_dir}.",
                status=503,
                details={
                    "model": key,
                    "filename": spec.filename,
                    "repo": spec.repo,
                    "expected_path": str(model_path),
                    "hint": "Run scripts/download_model.sh (or hf download) to fetch the GGUF file.",
                },
            )

        await self._stop_managed_locked()

        port = self.settings.llama_port or _free_port()
        args = [
            self.settings.llama_server_bin,
            "-m",
            str(model_path),
            "-c",
            str(self.settings.llama_context),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--alias",
            self.settings.llama_alias,
            "--jinja",
            "--no-prefill-assistant",
        ]
        if self.settings.llama_gpu_layers is not None:
            args.extend(["--n-gpu-layers", str(self.settings.llama_gpu_layers)])
        args.extend(self.settings.llama_extra_args)

        log_dir = self.settings.models_dir / "logs"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            log_dir = Path(tempfile.gettempdir())
        log_path = log_dir / "llama-server.log"
        self._log_path = log_path

        try:
            log_file = open(log_path, "ab")
        except OSError:
            log_file = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log_file if log_file is not None else asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise AppError(
                "llama_unavailable",
                f"Could not start llama-server: executable {self.settings.llama_server_bin!r} was not found.",
                status=503,
                details={"bin": self.settings.llama_server_bin},
            ) from exc
        except OSError as exc:
            raise AppError(
                "llama_unavailable",
                f"Could not start llama-server: {exc}",
                status=503,
            ) from exc
        finally:
            if log_file is not None:
                log_file.close()

        base_url = f"http://127.0.0.1:{port}"
        client = LlamaClient(base_url, timeout=self.settings.llama_request_timeout)
        try:
            await self._wait_ready(proc, client, log_path)
        except AppError:
            await _terminate_process(proc)
            await client.close()
            self._last_error = self._last_error or "llama-server failed to start"
            raise

        try:
            props = await client.props()
        except LlamaError:
            props = {}
        self._proc = proc
        self._client = client
        self._active_model = key
        self._n_ctx = _extract_n_ctx(props, self.settings.effective_context_limit)
        self._last_error = None

    async def _wait_ready(
        self,
        proc: asyncio.subprocess.Process,
        client: LlamaClient,
        log_path: Path,
    ) -> None:
        deadline = time.monotonic() + self.settings.llama_startup_timeout
        while True:
            if proc.returncode is not None:
                tail = _read_log_tail(log_path)
                self._last_error = tail or f"llama-server exited with code {proc.returncode}"
                raise AppError(
                    "llama_unavailable",
                    f"llama-server exited during startup (code {proc.returncode}).",
                    status=503,
                    details={"log_tail": tail[:4000], "log_path": str(log_path)},
                )
            if await client.health():
                return
            if time.monotonic() >= deadline:
                tail = _read_log_tail(log_path)
                self._last_error = tail or "llama-server startup timed out"
                raise AppError(
                    "llama_unavailable",
                    f"llama-server did not become ready within {self.settings.llama_startup_timeout:.0f}s.",
                    status=503,
                    details={"log_tail": tail[:4000], "log_path": str(log_path)},
                )
            await asyncio.sleep(0.25)

    async def _stop_managed_locked(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None
        if self._proc is not None:
            await _terminate_process(self._proc)
            self._proc = None
        self._active_model = None
        self._n_ctx = None

    async def stop(self) -> None:
        if self.external_mode:
            if self._client is not None:
                await self._client.close()
                self._client = None
            return
        async with self._lock:
            await self._stop_managed_locked()


def _extract_n_ctx(props: dict[str, Any], fallback: int) -> int:
    for key in ("n_ctx", "default_generation_settings"):
        value = props.get(key)
        if key == "n_ctx" and isinstance(value, int) and value > 0:
            return min(value, 32768)
        if key == "default_generation_settings" and isinstance(value, dict):
            nested = value.get("n_ctx")
            if isinstance(nested, int) and nested > 0:
                return min(nested, 32768)
    return fallback


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=5.0)
        return
    except TimeoutError:
        pass
    with contextlib.suppress(ProcessLookupError):
        proc.kill()
    with contextlib.suppress(TimeoutError, ProcessLookupError):
        await asyncio.wait_for(proc.wait(), timeout=2.0)


def _read_log_tail(path: Path, limit: int = 4096) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - limit))
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
