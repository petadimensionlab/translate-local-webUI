"""Pydantic request/response models for the HTTP API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class GlossaryTerm(BaseModel):
    source: str = Field(min_length=1, max_length=500)
    target: str = Field(min_length=1, max_length=500)


class HistoryPair(BaseModel):
    source: str = Field(min_length=1, max_length=200_000)
    target: str = Field(min_length=1, max_length=200_000)


class TranslateRequest(BaseModel):
    text: str = Field(max_length=10_000_000)
    source_lang: str | None = None
    target_lang: str = "ja"
    form: Literal["plain", "polite"] | None = None
    context: str | None = Field(default=None, max_length=200_000)
    glossary: list[GlossaryTerm] = Field(default_factory=list, max_length=500)
    model: str | None = None
    use_history: bool = True
    history: list[HistoryPair] = Field(default_factory=list, max_length=4)

    @field_validator("source_lang", "target_lang")
    @classmethod
    def _strip_lang(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("model")
    @classmethod
    def _strip_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        return value or None


class TranslateResponse(BaseModel):
    translation: str
    source_lang: str | None
    target_lang: str
    form: str | None
    model: str
    chunks: int
    usage: dict[str, int]


class LoadModelRequest(BaseModel):
    model: str


class JobFileOut(BaseModel):
    id: str
    filename: str
    format: str
    size: int
    status: str
    progress: float
    units_done: int
    units_total: int
    error: dict | None = None
    download_url: str | None = None


class JobOut(BaseModel):
    id: str
    status: str
    created_at: str
    updated_at: str
    options: dict
    model: str
    progress: float
    units_done: int
    units_total: int
    files: list[JobFileOut]
    error: dict | None = None
    download_zip_url: str | None = None
    can_retry: bool = False


class JobCreatedResponse(BaseModel):
    job: JobOut


class HealthResponse(BaseModel):
    status: str
    llama_mode: str
    active_model: str | None
    models_dir: str
    llama_context: int
    llama_running: bool = False
    available_models: list[str] = Field(default_factory=list)
