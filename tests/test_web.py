from __future__ import annotations

from video_notes.web.app import _markdown_to_html


def test_markdown_strips_front_matter():
    text = "---\ntitle: 测试\n---\n\n# 标题\n\n正文"
    html = _markdown_to_html(text)
    assert "title: 测试" not in html
    assert "<h1>标题</h1>" in html


def test_markdown_table_and_code():
    text = "| a | b |\n|---|---|\n| 1 | 2 |\n\n```python\nprint(1)\n```\n"
    html = _markdown_to_html(text)
    assert "<table>" in html
    assert "<pre><code" in html


def test_markdown_details_preserved():
    text = "<details><summary>题</summary>答</details>"
    html = _markdown_to_html(text)
    assert "<details>" in html
