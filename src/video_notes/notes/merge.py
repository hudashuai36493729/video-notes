"""片段合并：去重、排序、配图关联。"""
from __future__ import annotations

import re
from pathlib import Path

from ..errors import ErrorCode, VNError
from ..models import Figure, Frame, GlossaryItem, NoteDoc, OutlineSection, QuizItem, VideoMeta
from .schema import ExtractedChunk, FigureCandidate, Overview


def clamp_sections(sections: list, start: float, end: float) -> list:
    """把模型返回的小节时间裁剪到本块范围内，避免越界时间导致配图错位。"""
    low = max(0.0, start - 5)
    high = end + 5
    for section in sections:
        section.start = min(max(float(section.start or 0), low), high)
        section.end = min(max(float(section.end or section.start), section.start), high)
    return sections


def merge_sections(chunks: list[ExtractedChunk]) -> list[OutlineSection]:
    sections: list[OutlineSection] = []
    seen_points: set[str] = set()
    for chunk in chunks:
        for raw in chunk.sections:
            heading = (raw.heading or "").strip()[:40]
            if not heading:
                continue
            points: list[str] = []
            for point in raw.points:
                text = _normalize(point)
                if len(text) < 4:
                    continue
                if text in seen_points:
                    continue
                seen_points.add(text)
                points.append(point.strip())
            if not points and not raw.formulas and not raw.code:
                continue
            sections.append(
                OutlineSection(
                    heading=heading,
                    start=float(raw.start or 0),
                    end=float(raw.end or raw.start or 0),
                    points=points[:8],
                    quotes=[q.strip() for q in raw.quotes if q.strip()][:3],
                    formulas=[f.strip() for f in raw.formulas if f.strip()][:6],
                    code=[c.strip("\n") for c in raw.code if c.strip()][:4],
                )
            )
    sections.sort(key=lambda s: s.start)
    return _merge_adjacent(sections)


def _merge_adjacent(sections: list[OutlineSection]) -> list[OutlineSection]:
    out: list[OutlineSection] = []
    for section in sections:
        if out and section.heading == out[-1].heading:
            target = out[-1]
            target.points.extend(p for p in section.points if p not in target.points)
            target.quotes.extend(q for q in section.quotes if q not in target.quotes)
            target.formulas.extend(f for f in section.formulas if f not in target.formulas)
            target.code.extend(c for c in section.code if c not in target.code)
            target.end = max(target.end, section.end)
            continue
        out.append(section)
    return out


def _normalize(text: str) -> str:
    return re.sub(r"[\s，。；、,.!?！？:：\-—()（）]", "", text or "").lower()


def collect_candidates(chunks: list[ExtractedChunk], limit: int = 12) -> list[FigureCandidate]:
    candidates: list[FigureCandidate] = []
    seen: list[float] = []
    for chunk in chunks:
        for item in chunk.figure_candidates:
            ts = float(item.ts or 0)
            if ts <= 0:
                continue
            if any(abs(ts - other) < 4 for other in seen):
                continue
            seen.append(ts)
            candidates.append(FigureCandidate(ts=ts, caption=(item.caption or "").strip()[:30]))
            if len(candidates) >= limit:
                return candidates
    return candidates


def merge_glossary(chunks: list[ExtractedChunk], overview: Overview) -> list[GlossaryItem]:
    items: dict[str, str] = {}
    for raw in overview.glossary:
        term = str(raw.get("term") or "").strip()
        meaning = str(raw.get("meaning") or "").strip()
        if term and meaning:
            items.setdefault(term, meaning)
    for chunk in chunks:
        for raw in chunk.glossary:
            term = str(raw.get("term") or "").strip()
            meaning = str(raw.get("meaning") or "").strip()
            if term and meaning and term not in items:
                items[term] = meaning
    return [GlossaryItem(term=t, meaning=m) for t, m in list(items.items())[:12]]


def attach_figures(
    sections: list[OutlineSection],
    candidates: list[FigureCandidate],
    frames: list[Frame],
    assets_rel: str,
) -> None:
    """把候选时刻匹配到实际抽到的帧，并挂到对应小节上。"""
    if not frames:
        return
    index = sorted(frames, key=lambda f: f.ts)
    for candidate in candidates:
        nearest = min(index, key=lambda f: abs(f.ts - candidate.ts))
        if abs(nearest.ts - candidate.ts) > 8:
            continue
        rel = f"{assets_rel}/{Path(nearest.path).name}"
        figure = Figure(
            ts=nearest.ts,
            path=rel,
            caption=candidate.caption or (nearest.ocr_text.splitlines()[0][:24] if nearest.ocr_text else ""),
            ocr_text=nearest.ocr_text[:600],
        )
        target = _section_for(sections, nearest.ts)
        if target is None:
            continue
        if any(abs(f.ts - figure.ts) < 1 for f in target.figures):
            continue
        target.figures.append(figure)


def ensure_min_figures(
    sections: list[OutlineSection],
    frames: list[Frame],
    assets_rel: str,
    minimum: int = 3,
) -> int:
    """LLM 给的截图时刻不够时，用 OCR 文字最丰富的帧补齐，保证笔记有图可看。"""
    if not sections:
        return 0
    current = sum(len(section.figures) for section in sections)
    if current >= minimum or not frames:
        return current
    used = {round(figure.ts, 1) for section in sections for figure in section.figures}
    pool = [frame for frame in frames if round(frame.ts, 1) not in used]
    pool.sort(key=lambda frame: len(frame.ocr_text), reverse=True)
    for frame in pool:
        if current >= minimum:
            break
        first_line = frame.ocr_text.splitlines()[0][:20] if frame.ocr_text else ""
        attach_figures(
            sections,
            [FigureCandidate(ts=frame.ts, caption=first_line or "关键画面")],
            [frame],
            assets_rel,
        )
        new_total = sum(len(section.figures) for section in sections)
        if new_total > current:
            current = new_total
            used.add(round(frame.ts, 1))
    return current


def _section_for(sections: list[OutlineSection], ts: float) -> OutlineSection | None:
    if not sections:
        return None
    # 小节边界上的画面归后一节（例如 00:48 属于「第二步」而不是「第一步」）
    inside = [s for s in sections if s.start - 0.5 <= ts <= s.end + 0.5]
    if inside:
        return max(inside, key=lambda s: s.start)
    return min(sections, key=lambda s: min(abs(s.start - ts), abs(s.end - ts)))


def sanitize_mindmap(text: str, title: str, sections: list[OutlineSection]) -> str:
    lines = [line.rstrip() for line in (text or "").splitlines() if line.strip()]
    if lines and lines[0].strip().lower().startswith("mindmap"):
        lines = lines[1:]
    cleaned: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if "root((" in stripped:
            inner = stripped.split("root((", 1)[1].split("))", 1)[0]
            inner = _clean_label(inner) or _clean_label(title) or "视频笔记"
            cleaned.append(f"  root(({inner}))")
            continue
        indent = "  " * max(1, (len(line) - len(line.lstrip())) // 2)
        label = _clean_label(stripped)
        if label:
            cleaned.append(f"  {indent}{label}")
    if not cleaned:
        cleaned = [f"  root(({_clean_label(title) or '视频笔记'}))"]
        for section in sections[:5]:
            cleaned.append(f"    {_clean_label(section.heading)}")
            for point in section.points[:3]:
                cleaned.append(f"      {_clean_label(point)[:18]}")
    return "mindmap\n" + "\n".join(cleaned)


def _clean_label(text: str) -> str:
    label = re.sub(r"[()（）\[\]{}<>\"'`:：,，;；|]", "", text or "")
    return label.strip()[:24]


def build_note(
    meta: VideoMeta,
    overview: Overview,
    sections: list[OutlineSection],
    glossary: list[GlossaryItem],
    asr_source: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost: float,
) -> NoteDoc:
    title = (overview.title or meta.title or "").strip() or f"{meta.platform.value}-{meta.video_id}"
    quiz = [
        QuizItem(q=str(item.get("q") or "").strip(), a=str(item.get("a") or "").strip(), hint=str(item.get("hint") or "").strip())
        for item in overview.quiz
        if str(item.get("q") or "").strip()
    ][:5]
    if not sections:
        raise VNError(ErrorCode.E_LLM, "模型没有提炼出任何小节，无法生成笔记")
    doc = NoteDoc(
        title=title,
        one_liner=(overview.one_liner or "").strip(),
        audience=(overview.audience or "").strip(),
        prerequisites=[p.strip() for p in overview.prerequisites if p.strip()][:5],
        pitfalls=[p.strip() for p in overview.pitfalls if p.strip()][:5],
        outline=sections,
        glossary=glossary,
        action_items=[a.strip() for a in overview.action_items if a.strip()][:6],
        quiz=quiz,
        mindmap=sanitize_mindmap(overview.mindmap, title, sections),
    )
    doc.meta.model = model
    doc.meta.asr_source = asr_source
    doc.meta.input_tokens = input_tokens
    doc.meta.output_tokens = output_tokens
    doc.meta.cost = round(cost, 4)
    return doc
