from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_notes.config import Settings
from video_notes.errors import VNError
from video_notes.export import export_note
from video_notes.models import (
    Figure,
    GlossaryItem,
    NoteDoc,
    OutlineSection,
    QuizItem,
    VideoMeta,
)


@pytest.fixture()
def note_env(tmp_path: Path):
    settings = Settings()
    settings.output_dir = tmp_path / "output"
    settings.cache_dir = tmp_path / "cache"
    settings.data_dir = tmp_path / "data"
    settings.ensure_dirs()

    platform_dir = settings.output_dir / "bilibili"
    assets = platform_dir / "assets" / "BVEXPORT"
    assets.mkdir(parents=True, exist_ok=True)
    from PIL import Image

    Image.new("RGB", (640, 360), "white").save(assets / "fig.jpg", quality=80)

    meta = VideoMeta(platform="bilibili", video_id="BVEXPORT", url="https://example.com", title="导出测试", duration=120)
    doc = NoteDoc(
        title="导出测试笔记",
        one_liner="一句话说明",
        audience="新手",
        prerequisites=["会开会话"],
        pitfalls=["别忘了备份"],
        outline=[
            OutlineSection(
                heading="第一小节",
                start=0,
                end=60,
                points=["要点一", "要点二"],
                quotes=["老师原话"],
                code=["print(1)"],
                figures=[Figure(ts=12, path="assets/BVEXPORT/fig.jpg", caption="示意图")],
            )
        ],
        glossary=[GlossaryItem(term="venv", meaning="虚拟环境")],
        action_items=["动手试一次"],
        quiz=[QuizItem(q="问题？", a="答案", hint="提示")],
        mindmap="mindmap\n  root((测试))",
    )
    md = platform_dir / "BVEXPORT-导出测试笔记.md"
    md.write_text("# 导出测试笔记\n", encoding="utf-8")
    (platform_dir / "BVEXPORT.json").write_text(
        json.dumps({"doc": doc.model_dump(mode="json"), "meta": meta.model_dump(mode="json")}, ensure_ascii=False),
        encoding="utf-8",
    )
    record = {
        "platform": "bilibili",
        "video_id": "BVEXPORT",
        "md_path": str(md),
        "title": doc.title,
        "duration": 120,
    }
    return settings, record


def test_export_docx(note_env):
    settings, record = note_env
    paths = export_note(record, settings, fmt="docx")
    path = paths[0]
    assert path.exists() and path.suffix == ".docx"
    assert path.stat().st_size > 5000

    from docx import Document

    doc = Document(str(path))
    texts = [p.text for p in doc.paragraphs]
    assert "导出测试笔记" in texts[0]
    assert any("第一小节" in t for t in texts)
    assert len(doc.tables) >= 1
    assert len(doc.inline_shapes) == 1


def test_export_pdf(note_env):
    settings, record = note_env
    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if not edge.exists():
        pytest.skip("本机没有 Edge，跳过 PDF 测试")
    paths = export_note(record, settings, fmt="pdf")
    path = paths[0]
    assert path.exists() and path.suffix == ".pdf"
    assert path.read_bytes()[:4] == b"%PDF"
    assert path.stat().st_size > 10_000


def test_export_reuses_cached_file(note_env):
    settings, record = note_env
    first = export_note(record, settings, fmt="docx")[0]
    stamp = first.stat().st_mtime_ns
    import time

    time.sleep(0.1)
    second = export_note(record, settings, fmt="docx")[0]
    assert second == first
    assert second.stat().st_mtime_ns == stamp


def test_export_missing_json(tmp_path: Path):
    settings = Settings()
    settings.output_dir = tmp_path / "output"
    settings.cache_dir = tmp_path / "cache"
    settings.ensure_dirs()
    md = tmp_path / "output" / "x.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# x", encoding="utf-8")
    record = {"platform": "bilibili", "video_id": "NOPE", "md_path": str(md)}
    with pytest.raises(VNError) as exc:
        export_note(record, settings, fmt="docx")
    assert exc.value.code.value == "E_RENDER"


def test_export_bad_format(note_env):
    settings, record = note_env
    with pytest.raises(VNError):
        export_note(record, settings, fmt="txt")
