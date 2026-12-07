from __future__ import annotations

from pathlib import Path

import pytest

from video_notes.config import Settings
from video_notes.models import NoteDoc, OutlineSection, Stage, VideoMeta
from video_notes.notes.pipeline import Pipeline
from video_notes.storage.cache import CacheManager
from video_notes.storage.db import Database


@pytest.fixture()
def env(tmp_path: Path) -> Pipeline:
    settings = Settings()
    settings.cache_dir = tmp_path / "cache"
    settings.output_dir = tmp_path / "output"
    settings.data_dir = tmp_path / "data"
    settings.logs_dir = tmp_path / "logs"
    settings.cookies_dir = tmp_path / "cookies"
    settings.input_dir = tmp_path / "input"
    settings.ensure_dirs()
    db = Database(tmp_path / "data" / "test.db")
    return Pipeline(settings, db, CacheManager(settings))


def test_render_writes_markdown_and_db(env: Pipeline, tmp_path: Path):
    meta = VideoMeta(platform="bilibili", video_id="BVTEST", url="https://x", title="测试视频", duration=120)
    workdir = env.cache.dir_for("bilibili", "BVTEST")
    (workdir / "frames").mkdir(parents=True, exist_ok=True)
    (workdir / "frames" / "frame_00000010000.jpg").write_bytes(b"jpg")
    (workdir / "transcript.json").write_text('{"segments": []}', encoding="utf-8")

    doc = NoteDoc(
        title="测试笔记",
        outline=[OutlineSection(heading="第一节", start=0, end=60, points=["要点"], figures=[])],
    )
    doc.outline[0].figures = [
        __import__("video_notes.models", fromlist=["Figure"]).Figure(
            ts=10, path="assets/BVTEST/frame_00000010000.jpg", caption="图"
        )
    ]
    stages: list[Stage] = []
    outcome = env._render(doc, meta, workdir, lambda stage, p, m: stages.append(stage))

    assert outcome.md_path.exists()
    assert "测试笔记" in outcome.md_path.read_text(encoding="utf-8")
    assert (env.settings.output_dir / "bilibili" / "assets" / "BVTEST" / "frame_00000010000.jpg").exists()
    assert stages[-1] is Stage.DONE
    record = env.db.get_note(outcome.note_id)
    assert record and record["video_id"] == "BVTEST"


def test_render_removes_stale_note_of_same_video(env: Pipeline):
    meta = VideoMeta(platform="bilibili", video_id="BVOLD", url="https://x", title="t", duration=10)
    workdir = env.cache.dir_for("bilibili", "BVOLD")
    platform_dir = env.settings.output_dir / "bilibili"
    platform_dir.mkdir(parents=True, exist_ok=True)
    stale = platform_dir / "BVOLD-旧标题.md"
    stale.write_text("# 旧", encoding="utf-8")

    doc = NoteDoc(title="新标题", outline=[OutlineSection(heading="A", start=0, end=10, points=["p"])])
    outcome = env._render(doc, meta, workdir, lambda *a: None)

    assert outcome.md_path.exists()
    assert not stale.exists()
    assert len(list(platform_dir.glob("BVOLD-*.md"))) == 1


def test_find_existing_returns_none_without_note(env: Pipeline):
    assert env._find_existing("https://www.bilibili.com/video/BVNOTEXIST") is None


def test_resolve_local_path_from_input_dir(env: Pipeline):
    from video_notes.download.router import resolve_local_path

    target = env.settings.input_dir / "课程.mp4"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"fake")
    assert resolve_local_path("课程.mp4", env.settings) == target
    assert resolve_local_path(str(target), env.settings) == target
    assert resolve_local_path("https://example.com/a.mp4", env.settings) is None
    assert resolve_local_path("不存在.mp4", env.settings) is None


def test_render_then_find_existing(env: Pipeline):
    meta = VideoMeta(platform="douyin", video_id="6961737553342991651", url="https://x", title="t", duration=30)
    workdir = env.cache.dir_for("douyin", "6961737553342991651")
    doc = NoteDoc(title="复用测试", outline=[OutlineSection(heading="A", start=0, end=30, points=["p"])])
    (workdir / "note.json").write_text(
        __import__("json").dumps({"doc": doc.model_dump(mode="json"), "meta": meta.model_dump(mode="json")}, ensure_ascii=False),
        encoding="utf-8",
    )
    env._render(doc, meta, workdir, lambda *a: None)
    existing = env._find_existing("https://www.douyin.com/video/6961737553342991651")
    assert existing is not None and existing.reused
