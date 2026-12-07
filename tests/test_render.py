from __future__ import annotations

from pathlib import Path

from video_notes.models import (
    Figure,
    GlossaryItem,
    NoteDoc,
    OutlineSection,
    QuizItem,
    VideoMeta,
)
from video_notes.notes.render import render_markdown, slugify


def make_doc() -> NoteDoc:
    return NoteDoc(
        title="三分钟学会装环境",
        one_liner="一句话总结",
        audience="零基础",
        prerequisites=["会用命令行"],
        pitfalls=["安装时忘记勾选 Add to PATH"],
        outline=[
            OutlineSection(
                heading="安装 Python",
                start=0,
                end=65,
                points=["下载 3.12", "勾选 Add to PATH"],
                quotes=["这一步最容易出错"],
                formulas=["a^2 + b^2 = c^2"],
                code=["pip install -r requirements.txt"],
                figures=[Figure(ts=12, path="assets/BV1/frame_1.jpg", caption="安装界面", ocr_text="Python 3.12")],
            )
        ],
        glossary=[GlossaryItem(term="venv", meaning="虚拟环境")],
        action_items=["建一个 venv"],
        quiz=[QuizItem(q="为什么要用 venv？", a="隔离依赖", hint="")],
        mindmap="mindmap\n  root((主题))\n    分支",
    )


def test_render_contains_sections():
    meta = VideoMeta(platform="bilibili", video_id="BV1", url="https://www.bilibili.com/video/BV1", title="原题", duration=65)
    md = render_markdown(make_doc(), meta)
    assert md.startswith("---")
    assert "# 三分钟学会装环境" in md
    assert "### 1. 安装 Python" in md
    assert "![安装界面](assets/BV1/frame_1.jpg)" in md
    assert "<details>" in md
    assert "```mermaid" in md
    assert "| 术语 | 解释 |" in md
    assert "## 易错点" in md
    assert "⚠️ 安装时忘记勾选 Add to PATH" in md


def test_render_escapes_yaml():
    doc = make_doc()
    doc.title = '带"引号"的标题'
    meta = VideoMeta(platform="xhs", video_id="x", url="https://x", duration=1)
    md = render_markdown(doc, meta)
    assert 'title: "带\\"引号\\"的标题"' in md


def test_bilibili_timestamp_is_clickable():
    meta = VideoMeta(platform="bilibili", video_id="BV1", url="https://www.bilibili.com/video/BV1?p=1", title="t", duration=120)
    md = render_markdown(make_doc(), meta)
    assert "https://www.bilibili.com/video/BV1?p=1&t=0" in md


def test_other_platform_has_no_jump_link():
    meta = VideoMeta(platform="douyin", video_id="1", url="https://www.douyin.com/video/1", title="t", duration=120)
    md = render_markdown(make_doc(), meta)
    assert "?t=" not in md


def test_slugify():
    assert slugify('a/b:c*?"<>|') == "a-b-c"
    assert slugify("") == "note"
    assert len(slugify("长" * 100)) == 40
