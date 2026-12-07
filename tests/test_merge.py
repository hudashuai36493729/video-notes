from __future__ import annotations

from pathlib import Path

from video_notes.models import Frame, GlossaryItem, OutlineSection, VideoMeta
from video_notes.notes.merge import (
    attach_figures,
    build_note,
    clamp_sections,
    collect_candidates,
    merge_glossary,
    merge_sections,
    sanitize_mindmap,
)
from video_notes.notes.schema import (
    ExtractedChunk,
    ExtractedSection,
    FigureCandidate,
    Overview,
)


def make_chunk(heading: str, start: float, end: float, points: list[str]) -> ExtractedChunk:
    return ExtractedChunk(
        sections=[ExtractedSection(heading=heading, start=start, end=end, points=points)],
        glossary=[{"term": "转写", "meaning": "把语音变成文字"}],
        figure_candidates=[FigureCandidate(ts=start + 1, caption="示意图")],
    )


def test_merge_sections_dedupes_points():
    chunks = [
        make_chunk("搭建环境", 0, 60, ["先装 Python", "再装 ffmpeg"]),
        make_chunk("搭建环境", 60, 120, ["再装 ffmpeg", "最后建虚拟环境"]),
    ]
    sections = merge_sections(chunks)
    assert len(sections) == 1
    assert sections[0].start == 0
    assert sections[0].end == 120
    assert sections[0].points == ["先装 Python", "再装 ffmpeg", "最后建虚拟环境"]


def test_merge_sections_drops_empty():
    chunk = ExtractedChunk(sections=[ExtractedSection(heading="空", start=0, end=1)])
    assert merge_sections([chunk]) == []


def test_collect_candidates_dedupes():
    chunks = [
        make_chunk("A", 0, 60, ["x"]),
        make_chunk("B", 60, 120, ["y"]),
    ]
    candidates = collect_candidates(chunks)
    assert len(candidates) == 2


def test_clamp_sections_limits_times():
    sections = [
        OutlineSection(heading="越界前", start=-50, end=3, points=["a"]),
        OutlineSection(heading="越界后", start=1000, end=2000, points=["b"]),
        OutlineSection(heading="正常", start=70, end=90, points=["c"]),
    ]
    clamp_sections(sections, 60, 120)
    assert sections[0].start == 55
    assert sections[1].start == 125 and sections[1].end == 125
    assert sections[2].start == 70 and sections[2].end == 90


def test_sanitize_mindmap_fallback():
    sections = [OutlineSection(heading="小节(一)", start=0, end=10, points=["要点1"])]
    text = sanitize_mindmap("", "标题", sections)
    assert text.startswith("mindmap")
    assert "root((" in text
    assert "小节一" in text


def test_sanitize_mindmap_strips_parentheses():
    raw = "mindmap\n  root((主题))\n    分支(一)\n      要点:一"
    text = sanitize_mindmap(raw, "标题", [])
    assert "分支一" in text
    assert "(" not in text.split("root((", 1)[1]


def test_attach_figures(tmp_path: Path):
    frame_path = tmp_path / "frame_0001.jpg"
    frame_path.write_bytes(b"x")
    frames = [Frame(ts=12.0, path=frame_path, ocr_text="画面：流程图")]
    sections = [OutlineSection(heading="A", start=0, end=30, points=["p"])]
    candidates = [FigureCandidate(ts=11.5, caption="流程图")]
    attach_figures(sections, candidates, frames, "assets/123")
    assert len(sections[0].figures) == 1
    assert sections[0].figures[0].path == "assets/123/frame_0001.jpg"


def test_boundary_figure_goes_to_next_section(tmp_path: Path):
    frame_path = tmp_path / "frame_0048.jpg"
    frame_path.write_bytes(b"x")
    frames = [Frame(ts=48.2, path=frame_path, ocr_text="第二步")]
    sections = [
        OutlineSection(heading="第一步", start=0, end=48, points=["a"]),
        OutlineSection(heading="第二步", start=48, end=114, points=["b"]),
    ]
    attach_figures(sections, [FigureCandidate(ts=48.2, caption="边界画面")], frames, "assets/x")
    assert not sections[0].figures
    assert len(sections[1].figures) == 1


def test_ensure_min_figures_fills_from_ocr(tmp_path: Path):
    from video_notes.notes.merge import ensure_min_figures

    frames = []
    for index, ts in enumerate([5.0, 15.0, 25.0, 35.0]):
        path = tmp_path / f"f{index}.jpg"
        path.write_bytes(b"x")
        frames.append(Frame(ts=ts, path=path, ocr_text="文" * (index + 1)))
    sections = [
        OutlineSection(heading="A", start=0, end=20, points=["a"]),
        OutlineSection(heading="B", start=20, end=40, points=["b"]),
    ]
    total = ensure_min_figures(sections, frames, "assets/x", minimum=3)
    assert total >= 3
    # 文字最多的帧优先被选中
    chosen = {round(f.ts, 1) for s in sections for f in s.figures}
    assert 35.0 in chosen
    assert sum(len(s.figures) for s in sections) == total


def test_build_note_meta():
    meta = VideoMeta(platform="bilibili", video_id="BV1", url="https://x", title="原题", duration=90)
    overview = Overview(
        title="",
        one_liner="一句话",
        audience="新手",
        prerequisites=["Python"],
        pitfalls=["不要用系统 Python"],
        action_items=["动手试一次"],
        quiz=[{"q": "问", "a": "答", "hint": ""}],
        mindmap="",
        glossary=[{"term": "术语", "meaning": "解释"}],
    )
    sections = [OutlineSection(heading="A", start=0, end=90, points=["要点"])]
    glossary = merge_glossary([], overview)
    doc = build_note(meta, overview, sections, glossary, "test", "deepseek", 100, 50, 0.001)
    assert doc.title == "原题"
    assert doc.quiz[0].q == "问"
    assert doc.meta.input_tokens == 100
    assert doc.mindmap.startswith("mindmap")
    assert isinstance(doc.glossary[0], GlossaryItem)
    assert doc.pitfalls == ["不要用系统 Python"]
