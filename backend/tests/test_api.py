from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.llama import CompletionResult
from app.main import create_app

TOKEN_RE = re.compile(r"\w+|[^\w\s]")
INPUT_RE = re.compile(
    r"<\|plamo:tag\|>input(?:<\|plamo:key\|>lang<\|plamo:val\|>[^<]*)?"
    r"<\|plamo:msg\|>(.*?)<\|plamo:tag\|>output",
    re.DOTALL,
)


class FakeClient:
    async def tokenize(self, content, *, add_special=False, parse_special=True):
        toks = TOKEN_RE.findall(content)
        return ([1] if add_special else []) + list(range(len(toks)))

    async def complete(self, prompt: str, *, max_tokens: int) -> CompletionResult:
        matches = INPUT_RE.findall(prompt)
        source = matches[-1] if matches else ""
        return CompletionResult(
            text=source.upper(),
            finish_reason="stop",
            prompt_tokens=10,
            completion_tokens=5,
        )


def _settings(tmp_path: Path, **overrides) -> Settings:
    web_dist = tmp_path / "web_dist"
    base = dict(
        repo_root=tmp_path,
        models_dir=tmp_path / "models",
        web_dist=web_dist,
        llama_context=512,
        max_output_tokens=128,
    )
    base.update(overrides)
    return Settings(**base)


def _wire(app, fake: FakeClient, n_ctx: int = 512) -> None:
    manager = app.state.manager
    manager._client = fake
    manager._n_ctx = n_ctx

    async def ensure_model(model: str) -> str:
        return model or "2b"

    async def client() -> FakeClient:
        return fake

    async def load_model(model: str) -> dict:
        manager._active_model = model
        return manager.status()

    manager.ensure_model = ensure_model
    manager.client = client
    manager.load_model = load_model


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


async def test_health_models_languages_and_root_fallback(tmp_path: Path) -> None:
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    (models_dir / "plamo-3-translate-2b-Q4_K_M.gguf").write_bytes(b"x")
    app = create_app(_settings(tmp_path, models_dir=models_dir))
    _wire(app, FakeClient())

    async with _client(app) as http:
        health = await http.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["llama_mode"] == "managed"
        assert body["llama_running"] is True
        assert body["available_models"] == ["2b"]

        models = await http.get("/api/models")
        assert models.status_code == 200
        m = models.json()
        assert m["active_model"] is None
        assert m["models"][0]["key"] == "2b"
        assert m["models"][0]["available"] is True
        assert m["models"][1]["available"] is False
        assert m["models"][0]["download_command"].startswith("hf download pfnet/")

        langs = await http.get("/api/languages")
        assert langs.status_code == 200
        codes = {item["code"] for item in langs.json()["languages"]}
        assert {"ja", "en", "zh-hans"} <= codes

        root = await http.get("/")
        assert root.status_code == 200
        assert "api_docs" in root.json()


async def test_translate_endpoint_and_validation_error(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    _wire(app, FakeClient())
    async with _client(app) as http:
        resp = await http.post(
            "/api/translate",
            json={
                "text": "hello\n\nworld",
                "target_lang": "ja",
                "model": "8b",
                "glossary": [{"source": "hello", "target": "bonjour"}],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["translation"] == "HELLO\n\nWORLD"
        assert body["model"] == "8b"
        assert body["chunks"] >= 1
        assert body["target_lang"] == "ja"
        assert body["source_lang"] is None

        bad = await http.post("/api/translate", json={"text": "hi", "form": "rude"})
        assert bad.status_code == 422
        err = bad.json()["error"]
        assert err["code"] == "invalid_request"
        assert "form" in err["message"]


async def test_batch_job_end_to_end(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    _wire(app, FakeClient())
    async with _client(app) as http:
        resp = await http.post(
            "/api/jobs",
            data={"target_lang": "ja", "model": "2b"},
            files=[
                ("files", ("notes.txt", "hello world\n".encode(), "text/plain")),
                ("files", ("README.md", b"# Title\n\nUse `code`.\n", "text/markdown")),
            ],
        )
        assert resp.status_code == 200
        created = resp.json()["job"]
        job_id = created["id"]
        assert len(created["files"]) == 2
        await app.state.jobs.get(job_id).task

        job = (await http.get(f"/api/jobs/{job_id}")).json()
        assert job["status"] == "completed"
        assert job["progress"] == 1.0
        assert job["download_zip_url"] == f"/api/jobs/{job_id}/download.zip"

        txt_file = next(f for f in job["files"] if f["filename"] == "notes.txt")
        file_resp = await http.get(txt_file["download_url"])
        assert file_resp.status_code == 200
        assert file_resp.text == "HELLO WORLD\n"
        assert "attachment" in file_resp.headers["content-disposition"]

        zip_resp = await http.get(job["download_zip_url"])
        assert zip_resp.status_code == 200
        assert zip_resp.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as archive:
            assert sorted(archive.namelist()) == ["README.md", "notes.txt"]

        events = await http.get(f"/api/jobs/{job_id}/events")
        assert events.status_code == 200
        assert "event: job" in events.text
        assert '"status":"completed"' in events.text


async def test_batch_validation_errors(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, max_files_per_job=2))
    _wire(app, FakeClient())
    async with _client(app) as http:
        resp = await http.post(
            "/api/jobs",
            data={"target_lang": "ja", "glossary": "not json"},
            files=[("files", ("a.txt", b"hi\n", "text/plain"))],
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "invalid_request"

        resp = await http.post(
            "/api/jobs",
            data={"target_lang": "ja"},
            files=[("files", ("a.pdf", b"%PDF", "application/pdf"))],
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "unsupported_format"

        resp = await http.post(
            "/api/jobs",
            data={"target_lang": "ja"},
            files=[
                ("files", ("a.txt", b"1", "text/plain")),
                ("files", ("b.txt", b"2", "text/plain")),
                ("files", ("c.txt", b"3", "text/plain")),
            ],
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "invalid_request"


async def test_api_token_enforced(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, api_token="s3cret"))
    _wire(app, FakeClient())
    async with _client(app) as http:
        assert (await http.get("/api/health")).status_code == 200
        assert (await http.get("/api/models")).status_code == 200
        denied = await http.post(
            "/api/translate", json={"text": "hi", "target_lang": "ja"}
        )
        assert denied.status_code == 401
        assert denied.json()["error"]["code"] == "unauthorized"
        ok = await http.post(
            "/api/translate",
            json={"text": "hi", "target_lang": "ja"},
            headers={"X-API-Token": "s3cret"},
        )
        assert ok.status_code == 200
        ok_bearer = await http.post(
            "/api/models/load",
            json={"model": "8b"},
            headers={"Authorization": "Bearer s3cret"},
        )
        assert ok_bearer.status_code == 200
        assert ok_bearer.json()["active_model"] == "8b"

        created = await http.post(
            "/api/jobs",
            data={"target_lang": "ja"},
            files=[("files", ("a.txt", b"hi\n", "text/plain"))],
            headers={"X-API-Token": "s3cret"},
        )
        assert created.status_code == 200
        job_id = created.json()["job"]["id"]
        await app.state.jobs.get(job_id).task
        denied_job = await http.get(f"/api/jobs/{job_id}")
        assert denied_job.status_code == 401
        assert denied_job.json()["error"]["code"] == "unauthorized"
        assert (
            await http.get(f"/api/jobs/{job_id}/events")
        ).status_code == 401
        allowed_job = await http.get(
            f"/api/jobs/{job_id}", headers={"X-API-Token": "s3cret"}
        )
        assert allowed_job.status_code == 200
        assert allowed_job.json()["status"] == "completed"


async def test_model_load_unknown_model(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with _client(app) as http:
        resp = await http.post("/api/models/load", json={"model": "99b"})
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "invalid_request"


async def test_static_ui_is_served_when_built(tmp_path: Path) -> None:
    web_dist = tmp_path / "web_dist"
    web_dist.mkdir()
    (web_dist / "index.html").write_text("<html><body>ui</body></html>")
    app = create_app(_settings(tmp_path))
    async with _client(app) as http:
        resp = await http.get("/")
        assert resp.status_code == 200
        assert "ui" in resp.text
