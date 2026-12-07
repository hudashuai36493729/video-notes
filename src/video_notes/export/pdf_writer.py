"""PDF 导出：HTML + Edge 无头打印（不依赖 Word / LaTeX）。"""
from __future__ import annotations

import base64
import html
from pathlib import Path

from ..errors import ErrorCode, VNError
from ..notes.chunker import fmt_ts
from .service import ExportData

CSS = """
@page { size: A4; }
* { box-sizing: border-box; }
body {
  font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif;
  color: #1f2937; line-height: 1.75; font-size: 10.5pt; margin: 0;
}
h1 { font-size: 24pt; margin: 0 0 6pt; color: #111827; }
.one-liner { color: #4b5563; font-style: italic; margin: 0 0 10pt; }
.meta { color: #6b7280; font-size: 9pt; margin-bottom: 4pt; word-break: break-all; }
h2 { font-size: 14pt; margin: 20pt 0 8pt; padding-bottom: 3pt; border-bottom: 1px solid #e5e7eb; color: #111827; page-break-after: avoid; break-after: avoid; }
h3 { font-size: 12pt; margin: 14pt 0 4pt; color: #111827; page-break-after: avoid; break-after: avoid; }
.section { page-break-inside: avoid; margin-bottom: 10pt; }
.time { color: #6b7280; font-size: 9pt; margin: 0 0 4pt; }
ul { margin: 4pt 0 6pt 16pt; padding: 0; }
li { margin: 2pt 0; }
blockquote { margin: 6pt 0 8pt 8pt; padding: 4pt 10pt; border-left: 3px solid #93c5fd; color: #4b5563; font-style: italic; background: #f8fafc; }
pre { background: #f3f4f6; padding: 8pt 10pt; border-radius: 6px; font-family: Consolas, monospace; font-size: 9pt; white-space: pre-wrap; page-break-inside: avoid; }
figure { margin: 8pt 0 12pt; text-align: center; page-break-inside: avoid; }
figure img { max-width: 100%; border: 1px solid #e5e7eb; border-radius: 6px; }
figcaption { color: #6b7280; font-size: 8.5pt; font-style: italic; margin-top: 3pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 9.5pt; }
th, td { border: 1px solid #d1d5db; padding: 4pt 6pt; text-align: left; }
th { background: #f3f4f6; }
.check { margin: 2pt 0; }
.quiz { page-break-inside: avoid; margin-bottom: 8pt; }
.quiz .q { font-weight: 600; }
.quiz .a { margin: 2pt 0 0 12pt; }
.hint { color: #9ca3af; font-size: 9pt; }
.footer { margin-top: 18pt; padding-top: 6pt; border-top: 1px solid #e5e7eb; color: #9ca3af; font-size: 8pt; }
"""


def _img_data_uri(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".") or "jpeg"
    mime = "image/jpeg" if suffix in ("jpg", "jpeg") else f"image/{suffix}"
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def build_html(data: ExportData) -> str:
    note = data.doc
    meta = data.meta
    esc = html.escape
    parts: list[str] = [
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
        f"<style>{CSS}</style></head><body>",
        f"<h1>{esc(note.title)}</h1>",
    ]
    if note.one_liner:
        parts.append(f"<p class='one-liner'>{esc(note.one_liner)}</p>")
    parts.append(
        f"<div class='meta'>来源：{esc(meta.url)}</div>"
        f"<div class='meta'>作者：{esc(meta.author or '—')}　时长：{fmt_ts(meta.duration)}"
        + (f"　适合：{esc(note.audience)}" if note.audience else "")
        + "</div>"
    )

    if note.prerequisites:
        parts.append("<h2>前置知识</h2><ul>")
        parts.extend(f"<li>{esc(item)}</li>" for item in note.prerequisites)
        parts.append("</ul>")

    if note.outline:
        parts.append("<h2>目录</h2><table><tr><th>时间</th><th>小节</th></tr>")
        for section in note.outline:
            span = (
                f"{fmt_ts(section.start)}–{fmt_ts(section.end)}"
                if section.end > section.start
                else fmt_ts(section.start)
            )
            parts.append(f"<tr><td>{span}</td><td>{esc(section.heading)}</td></tr>")
        parts.append("</table>")

    parts.append("<h2>笔记正文</h2>")
    for index, section in enumerate(note.outline, start=1):
        span = (
            f"{fmt_ts(section.start)}–{fmt_ts(section.end)}"
            if section.end > section.start
            else fmt_ts(section.start)
        )
        parts.append(f"<div class='section'><h3>{index}. {esc(section.heading)}</h3>")
        parts.append(f"<div class='time'>⏱ {span}</div><ul>")
        parts.extend(f"<li>{esc(point)}</li>" for point in section.points)
        parts.append("</ul>")
        for quote in section.quotes:
            parts.append(f"<blockquote>“{esc(quote)}”</blockquote>")
        for code_item in section.formulas:
            parts.append(f"<pre>{esc(code_item)}</pre>")
        for code_item in section.code:
            parts.append(f"<pre>{esc(code_item)}</pre>")
        for figure in section.figures:
            path = data.figure_file(figure.path) if figure.path else None
            if path and path.exists():
                parts.append(
                    f"<figure><img src='{_img_data_uri(path)}'>"
                    f"<figcaption>{fmt_ts(figure.ts)} · {esc(figure.caption or '关键画面')}</figcaption></figure>"
                )
        parts.append("</div>")

    if note.pitfalls:
        parts.append("<h2>易错点</h2><ul>")
        parts.extend(f"<li>⚠ {esc(item)}</li>" for item in note.pitfalls)
        parts.append("</ul>")

    if note.glossary:
        parts.append("<h2>术语表</h2><table><tr><th>术语</th><th>解释</th></tr>")
        for item in note.glossary:
            parts.append(f"<tr><td>{esc(item.term)}</td><td>{esc(item.meaning)}</td></tr>")
        parts.append("</table>")

    if note.action_items:
        parts.append("<h2>行动清单</h2>")
        parts.extend(f"<div class='check'>☐ {esc(item)}</div>" for item in note.action_items)

    if note.quiz:
        parts.append("<h2>自测题</h2>")
        for index, item in enumerate(note.quiz, start=1):
            parts.append(
                f"<div class='quiz'><div class='q'>第 {index} 题：{esc(item.q)}</div>"
                f"<div class='a'>参考答案：{esc(item.a)}</div>"
                + (f"<div class='hint'>提示：{esc(item.hint)}</div>" if item.hint else "")
                + "</div>"
            )

    if note.mindmap:
        parts.append("<h2>思维导图（Mermaid 源码）</h2>")
        parts.append(f"<pre>{esc(note.mindmap)}</pre>")
        parts.append("<div class='hint'>贴到 Obsidian / Typora 等支持 Mermaid 的编辑器即可渲染。</div>")

    parts.append(
        f"<div class='footer'>由 video-notes 生成 · 模型 {esc(note.meta.model)} · "
        f"转写 {esc(note.meta.asr_source)} · 仅供个人学习，版权归原作者所有</div>"
    )
    parts.append("</body></html>")
    return "".join(parts)


def write_pdf(data: ExportData, out: Path) -> Path:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise VNError(ErrorCode.E_RENDER, "缺少 playwright，无法导出 PDF", cause=exc) from exc

    out.parent.mkdir(parents=True, exist_ok=True)
    document = build_html(data)
    try:
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
            except Exception:
                browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.set_content(document, wait_until="load")
            page.emulate_media(media="print")
            page.pdf(
                path=str(out),
                format="A4",
                print_background=True,
                display_header_footer=True,
                header_template="<div></div>",
                footer_template=(
                    "<div style='font-size:8px;color:#9ca3af;width:100%;text-align:center;'>"
                    '<span class="pageNumber"></span> / <span class="totalPages"></span></div>'
                ),
                margin={"top": "16mm", "bottom": "16mm", "left": "13mm", "right": "13mm"},
            )
            browser.close()
    except VNError:
        raise
    except Exception as exc:
        raise VNError(
            ErrorCode.E_RENDER,
            f"PDF 生成失败：{exc}",
            "确认已安装 Edge；或执行 python -m playwright install chromium 后再试。",
            cause=exc,
        ) from exc
    if not out.exists() or out.stat().st_size < 1024:
        raise VNError(ErrorCode.E_RENDER, "PDF 生成结果为空")
    return out
