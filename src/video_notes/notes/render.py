"""Markdown 渲染。"""
from __future__ import annotations

import re
from datetime import datetime

from ..models import NoteDoc, VideoMeta
from .chunker import fmt_ts

PLATFORM_LABEL = {"bilibili": "B站", "xhs": "小红书", "douyin": "抖音", "local": "本地文件"}


def slugify(text: str, max_len: int = 40) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", text or "")
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return (cleaned or "note")[:max_len]


def render_markdown(doc: NoteDoc, meta: VideoMeta, created: str | None = None) -> str:
    created = created or datetime.now().strftime("%Y-%m-%d %H:%M")
    labels = PLATFORM_LABEL.get(meta.platform.value, meta.platform.value)
    lines: list[str] = []

    lines.append("---")
    lines.append(f'title: "{_yaml_escape(doc.title)}"')
    lines.append(f"source: {meta.url}")
    lines.append(f"platform: {meta.platform.value}")
    lines.append(f'duration: "{_duration_label(meta)}"')
    lines.append(f'author: "{_yaml_escape(meta.author)}"')
    lines.append(f'created: "{created}"')
    lines.append("tags: [视频笔记, " + labels + "]")
    lines.append("---")
    lines.append("")

    lines.append(f"# {doc.title}")
    lines.append("")
    if doc.one_liner:
        lines.append(f"> {doc.one_liner}")
        lines.append("")
    lines.append(f"**来源**：[{labels} · {meta.title or meta.video_id}]({meta.url})")
    if meta.author:
        lines.append(f"**作者**：{meta.author}")
    if _is_article(meta):
        lines.append("**类型**：B站专栏文章")
    else:
        lines.append(f"**时长**：{fmt_ts(meta.duration)}")
    if doc.audience:
        lines.append(f"**适合**：{doc.audience}")
    lines.append(f"**生成时间**：{created}")
    lines.append("")

    if doc.prerequisites:
        lines.append("## 前置知识")
        lines.append("")
        for item in doc.prerequisites:
            lines.append(f"- {item}")
        lines.append("")

    if doc.outline:
        lines.append("## 目录")
        lines.append("")
        lines.append("| 时间 | 小节 |")
        lines.append("|---|---|")
        for section in doc.outline:
            span = f"{fmt_ts(section.start)}–{fmt_ts(section.end)}" if section.end > section.start else fmt_ts(section.start)
            lines.append(f"| {span} | {section.heading} |")
        lines.append("")

    lines.append("## 笔记正文")
    lines.append("")
    for idx, section in enumerate(doc.outline, start=1):
        span = f"{fmt_ts(section.start)}–{fmt_ts(section.end)}" if section.end > section.start else fmt_ts(section.start)
        time_token = _time_link(meta, section.start, span)
        lines.append(f"### {idx}. {section.heading} `{time_token}`")
        lines.append("")
        for point in section.points:
            lines.append(f"- {point}")
        if section.points:
            lines.append("")
        for quote in section.quotes:
            lines.append(f"> 💬 {quote}")
            lines.append("")
        for formula in section.formulas:
            lines.append("```text")
            lines.append(formula)
            lines.append("```")
            lines.append("")
        for code in section.code:
            lines.append("```")
            lines.append(code)
            lines.append("```")
            lines.append("")
        for figure in section.figures:
            if not figure.path:
                continue
            caption = figure.caption or "关键画面"
            lines.append(f"![{caption}]({figure.path})")
            lines.append(f"*{fmt_ts(figure.ts)} · {caption}*")
            lines.append("")

    if doc.pitfalls:
        lines.append("## 易错点")
        lines.append("")
        for item in doc.pitfalls:
            lines.append(f"- ⚠️ {item}")
        lines.append("")

    if doc.glossary:
        lines.append("## 术语表")
        lines.append("")
        lines.append("| 术语 | 解释 |")
        lines.append("|---|---|")
        for item in doc.glossary:
            lines.append(f"| {item.term} | {item.meaning.replace('|', '/')} |")
        lines.append("")

    if doc.action_items:
        lines.append("## 行动清单")
        lines.append("")
        for item in doc.action_items:
            lines.append(f"- [ ] {item}")
        lines.append("")

    if doc.quiz:
        lines.append("## 自测题")
        lines.append("")
        for idx, item in enumerate(doc.quiz, start=1):
            lines.append("<details>")
            lines.append(f"<summary>第 {idx} 题：{item.q}</summary>")
            lines.append("")
            lines.append(f"**参考答案**：{item.a}")
            if item.hint:
                lines.append("")
                lines.append(f"**提示**：{item.hint}")
            lines.append("")
            lines.append("</details>")
            lines.append("")

    if doc.mindmap:
        lines.append("## 思维导图")
        lines.append("")
        lines.append("```mermaid")
        lines.append(doc.mindmap)
        lines.append("```")
        lines.append("")

    lines.append("---")
    lines.append(
        f"<sub>由 video-notes 生成 · 模型 {doc.meta.model} · 转写 {doc.meta.asr_source} · "
        f"tokens {doc.meta.input_tokens}/{doc.meta.output_tokens} · 预估成本 ¥{doc.meta.cost}</sub>"
    )
    lines.append("")
    lines.append("<sub>仅供个人学习使用，内容版权归原作者所有；请勿二次传播。</sub>")
    lines.append("")
    return "\n".join(lines)


def _is_article(meta: VideoMeta) -> bool:
    return meta.video_id.lower().startswith("cv")


def _duration_label(meta: VideoMeta) -> str:
    return "文章" if _is_article(meta) else fmt_ts(meta.duration)


def _time_link(meta: VideoMeta, start: float, span: str) -> str:
    """B站支持 ?t= 秒数跳转，给时间戳生成可点击链接；其他平台保持纯文本。"""
    if meta.platform.value != "bilibili" or not meta.url.startswith("http"):
        return span
    if _is_article(meta):
        return span  # 专栏文章没有可跳转的时间点
    sep = "&" if "?" in meta.url else "?"
    return f"[{span}]({meta.url}{sep}t={max(0, int(start))})"


def _yaml_escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace('"', '\\"')[:200]
