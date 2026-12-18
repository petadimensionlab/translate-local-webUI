"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ModelSpec:
    key: str
    label: str
    filename: str
    repo: str
    quant: str
    approx_size: str


MODEL_SPECS: dict[str, ModelSpec] = {
    "2b": ModelSpec(
        key="2b",
        label="PLaMo 3 Translate 2B",
        filename="plamo-3-translate-2b-Q4_K_M.gguf",
        repo="pfnet/plamo-3-translate-2b-GGUF",
        quant="Q4_K_M",
        approx_size="1.81 GB",
    ),
    "8b": ModelSpec(
        key="8b",
        label="PLaMo 3 Translate 8B",
        filename="plamo-3-translate-8b-Q4_K_M.gguf",
        repo="pfnet/plamo-3-translate-8b-GGUF",
        quant="Q4_K_M",
        approx_size="5.28 GB",
    ),
}


def _env_int(name: str, default: int, lo: int | None = None, hi: int | None = None) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer (got {raw!r})") from exc
    if lo is not None and value < lo:
        raise ValueError(f"{name} must be >= {lo} (got {value})")
    if hi is not None and value > hi:
        raise ValueError(f"{name} must be <= {hi} (got {value})")
    return value


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number (got {raw!r})") from exc


def _env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    repo_root: Path
    models_dir: Path
    web_dist: Path
    app_host: str = "127.0.0.1"
    app_port: int = 8080

    llama_server_bin: str = "llama-server"
    llama_extra_args: list[str] = field(default_factory=list)
    llama_context: int = 16384
    llama_gpu_layers: int | None = None
    llama_port: int | None = None  # None = pick a free port per launch
    llama_alias: str = "plamo-3-translate"
    llama_startup_timeout: float = 240.0
    llama_request_timeout: float = 180.0

    # Optional "connect to an already-running llama-server" mode.
    llama_external_url: str | None = None
    llama_external_model: str = "2b"

    active_model: str = "2b"
    max_output_tokens: int = 8192
    max_queue: int = 8
    max_file_bytes: int = 5_000_000
    max_files_per_job: int = 20
    cors_origins: list[str] = field(default_factory=list)
    api_token: str | None = None

    @property
    def models(self) -> dict[str, ModelSpec]:
        return MODEL_SPECS

    @property
    def model_paths(self) -> dict[str, Path]:
        return {key: self.models_dir / spec.filename for key, spec in MODEL_SPECS.items()}

    @property
    def effective_context_limit(self) -> int:
        # Training limit is 32,768 tokens for input + output combined.
        return min(self.llama_context, 32768)

    @classmethod
    def load(cls) -> "Settings":
        repo_root = Path(__file__).resolve().parents[2]
        env = os.environ

        models_dir = Path(env.get("MODELS_DIR") or repo_root / "models").expanduser().resolve()
        web_dist = Path(env.get("WEB_DIST_DIR") or repo_root / "web" / "dist").expanduser().resolve()

        active_model = env.get("ACTIVE_MODEL", "2b").strip().lower() or "2b"
        if active_model not in MODEL_SPECS:
            raise ValueError(f"ACTIVE_MODEL must be one of {tuple(MODEL_SPECS)} (got {active_model!r})")

        external_url = env.get("LLAMA_EXTERNAL_URL", "").strip() or None
        external_model = env.get("LLAMA_EXTERNAL_MODEL", "2b").strip().lower() or "2b"
        if external_model not in MODEL_SPECS:
            raise ValueError(
                f"LLAMA_EXTERNAL_MODEL must be one of {tuple(MODEL_SPECS)} (got {external_model!r})"
            )

        port_raw = env.get("LLAMA_PORT", "").strip()
        llama_port = int(port_raw) if port_raw else None
        if llama_port is not None and not (1 <= llama_port <= 65535):
            raise ValueError("LLAMA_PORT must be between 1 and 65535")

        gpu_raw = env.get("LLAMA_GPU_LAYERS", "").strip()
        gpu_layers = int(gpu_raw) if gpu_raw else None

        cors_default = "http://localhost:4321,http://127.0.0.1:4321"
        cors_origins = _env_list("CORS_ORIGINS", cors_default)

        api_token = env.get("APP_API_TOKEN", "").strip() or None

        return cls(
            repo_root=repo_root,
            models_dir=models_dir,
            web_dist=web_dist,
            app_host=env.get("APP_HOST", "127.0.0.1"),
            app_port=_env_int("APP_PORT", 8080, 1, 65535),
            llama_server_bin=env.get("LLAMA_SERVER_BIN", "llama-server"),
            llama_extra_args=shlex.split(env.get("LLAMA_EXTRA_ARGS", "")),
            llama_context=_env_int("LLAMA_CONTEXT", 16384, 256, 32768),
            llama_gpu_layers=gpu_layers,
            llama_port=llama_port,
            llama_alias=env.get("LLAMA_ALIAS", "plamo-3-translate"),
            llama_startup_timeout=_env_float("LLAMA_STARTUP_TIMEOUT", 240.0),
            llama_request_timeout=_env_float("LLAMA_REQUEST_TIMEOUT", 180.0),
            llama_external_url=external_url.rstrip("/") if external_url else None,
            llama_external_model=external_model,
            active_model=active_model,
            max_output_tokens=_env_int("MAX_OUTPUT_TOKENS", 8192, 64, 32768),
            max_queue=_env_int("MAX_QUEUE", 8, 1, 1000),
            max_file_bytes=_env_int("MAX_FILE_BYTES", 5_000_000, 1_000, 100_000_000),
            max_files_per_job=_env_int("MAX_FILES_PER_JOB", 20, 1, 200),
            cors_origins=cors_origins,
            api_token=api_token,
        )
