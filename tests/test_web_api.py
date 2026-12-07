from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import video_notes.notes.pipeline as pipeline_module
import video_notes.web.app as webapp
from video_notes.config import Settings
from video_notes.errors import ErrorCode, VNError
from video_notes.models import NoteDoc, OutlineSection, Stage, VideoMeta
from video_notes.notes.pipeline import NoteOutcome


def make_settings(tmp_path: Path) -> Settings:
    settings = Settings()
    settings.data_dir = tmp_path / "data"
    settings.cache_dir = tmp_path / "cache"
    settings.output_dir = tmp_path / "output"
    settings.logs_dir = tmp_path / "logs"
    settings.cookies_dir = tmp_path / "cookies"
    settings.input_dir = tmp_path / "input"
    settings.ensure_dirs()
    return settings


class FakePipeline:
    should_fail = False

    def __init__(self, settings, db, cache):
        self.settings = settings

    def run(self, url, force=False, ocr=None, emit=None):
        emit(Stage.RESOLVING, 0.05, "解析")
        emit(Stage.DOWNLOADING, 0.3, "下载")
        if FakePipeline.should_fail:
            raise VNError(ErrorCode.E_AUTH_EXPIRED, "登录过期")
        emit(Stage.SUMMARIZING, 0.8, "提炼")
        md = self.settings.output_dir / "bilibili" / "fake.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# 假笔记", encoding="utf-8")
        emit(Stage.DONE, 1.0, "完成")
        return NoteOutcome(
            note_id="note-fake",
            md_path=md,
            doc=NoteDoc(title="假笔记"),
            meta=VideoMeta(platform="bilibili", video_id="BVTEST", url=url, title="假笔记", duration=10),
        )


@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    settings = make_settings(tmp_path)
    monkeypatch.setattr(webapp, "get_settings", lambda reload=False: settings)
    monkeypatch.setattr(pipeline_module, "Pipeline", FakePipeline)
    FakePipeline.should_fail = False
    with TestClient(webapp.app) as test_client:
        test_client.settings = settings  # type: ignore[attr-defined]
        yield test_client


def wait_job(client: TestClient, job_id: str, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    job: dict = {}
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job.get("status") in ("done", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"任务未在 {timeout}s 内结束：{job}")


def test_health_and_index(client: TestClient):
    assert client.get("/health").json() == {"ok": True}
    page = client.get("/")
    assert page.status_code == 200
    assert "生成笔记" in page.text


def test_job_success_lifecycle(client: TestClient):
    response = client.post("/api/jobs", json={"url": "https://www.bilibili.com/video/BV1TEST00001"})
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    job = wait_job(client, job_id)
    assert job["status"] == "done"
    assert job["note_id"] == "note-fake"
    assert job["progress"] == 1.0
    assert job["stage"] == "done"


def test_job_failure_records_error(client: TestClient, monkeypatch):
    FakePipeline.should_fail = True
    response = client.post("/api/jobs", json={"url": "https://www.douyin.com/video/6961737553342991651"})
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed"
    assert job["error_code"] == "E_AUTH_EXPIRED"
    assert "登录" in job["message"]


def test_dedupe_running_job(client: TestClient):
    url = "https://www.bilibili.com/video/BV1TEST00002"
    first = client.post("/api/jobs", json={"url": url}).json()
    second = client.post("/api/jobs", json={"url": url}).json()
    assert first["job_id"] == second["job_id"]


def test_empty_url_rejected(client: TestClient):
    assert client.post("/api/jobs", json={"url": ""}).status_code == 400


def test_unknown_job_404(client: TestClient):
    assert client.get("/api/jobs/nope").status_code == 404


def test_note_page_and_media(client: TestClient):
    settings = client.settings  # type: ignore[attr-defined]
    md_dir = settings.output_dir / "bilibili"
    assets = md_dir / "assets" / "DEMO"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    md = md_dir / "demo.md"
    md.write_text("# demo\n\n![图](assets/DEMO/a.png)\n", encoding="utf-8")
    note_id = webapp.STATE["db"].add_note(  # type: ignore[index]
        platform="bilibili", video_id="DEMO", title="演示", md_path=str(md), duration=10
    )
    page = client.get(f"/notes/{note_id}")
    assert page.status_code == 200
    assert "<h1>demo</h1>" in page.text
    media = client.get(f"/media/{note_id}/assets/DEMO/a.png")
    assert media.status_code == 200
    assert client.get(f"/media/{note_id}/../secret").status_code in (400, 404)
    assert client.delete(f"/api/notes/{note_id}").json()["ok"] is True
    assert client.get(f"/notes/{note_id}").status_code == 404


def test_export_endpoint(client: TestClient):
    settings = client.settings  # type: ignore[attr-defined]
    platform_dir = settings.output_dir / "bilibili"
    platform_dir.mkdir(parents=True, exist_ok=True)
    md = platform_dir / "BWEBEXPORT-导出.md"
    md.write_text("# 导出\n", encoding="utf-8")
    meta = VideoMeta(platform="bilibili", video_id="BWEBEXPORT", url="https://x", title="导出", duration=10)
    doc = NoteDoc(title="导出测试", outline=[OutlineSection(heading="A", start=0, end=10, points=["p"])])
    (platform_dir / "BWEBEXPORT.json").write_text(
        json.dumps({"doc": doc.model_dump(mode="json"), "meta": meta.model_dump(mode="json")}, ensure_ascii=False),
        encoding="utf-8",
    )
    note_id = webapp.STATE["db"].add_note(  # type: ignore[index]
        platform="bilibili", video_id="BWEBEXPORT", title="导出测试", md_path=str(md), duration=10
    )

    response = client.get(f"/notes/{note_id}/export/docx")
    assert response.status_code == 200
    assert "wordprocessingml" in response.headers["content-type"]
    assert response.content[:2] == b"PK"

    assert client.get(f"/notes/{note_id}/export/txt").status_code == 400
    assert client.get("/notes/nope/export/docx").status_code == 404


def test_recover_stale_jobs(tmp_path: Path):
    from video_notes.storage.db import Database

    db = Database(tmp_path / "stale.db")
    job_id = db.create_job("https://www.bilibili.com/video/BV1STALE0001")
    db.update_job(job_id, status="running", stage="transcribing", message="转写中")
    done_id = db.create_job("https://www.bilibili.com/video/BV1DONE0001")
    db.update_job(done_id, status="done", stage="done")

    assert webapp._recover_stale_jobs(db) == 1
    assert db.get_job(job_id)["status"] == "failed"
    assert db.get_job(job_id)["error_code"] == "E_INTERNAL"
    assert db.get_job(done_id)["status"] == "done"
