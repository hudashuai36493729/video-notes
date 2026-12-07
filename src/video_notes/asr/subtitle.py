"""字幕解析：B站字幕 JSON / SRT / VTT → Transcript。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..errors import ErrorCode, VNError
from ..models import Segment, Transcript


def parse_bilibili_subtitle(payload: str | dict, duration: float = 0.0) -> Transcript:
    try:
        data = json.loads(payload) if isinstance(payload, str) else payload
    except json.JSONDecodeError as exc:
        raise VNError(ErrorCode.E_RESOLVE, "B站字幕不是合法 JSON", cause=exc) from exc
    body = data.get("body") or []
    segments: list[Segment] = []
    for item in body:
        text = str(item.get("content") or "").strip()
        if not text:
            continue
        segments.append(Segment(start=float(item.get("from") or 0), end=float(item.get("to") or 0), text=text))
    if not segments:
        raise VNError(ErrorCode.E_RESOLVE, "字幕内容为空")
    deduped = _dedupe(segments)
    return Transcript(duration=duration or (deduped[-1].end if deduped else 0.0), segments=deduped, source="bilibili-subtitle")


_TIME_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")


def _parse_timestamp(text: str) -> float:
    match = _TIME_RE.search(text)
    if not match:
        return 0.0
    hour, minute, second, milli = match.groups()
    return int(hour) * 3600 + int(minute) * 60 + int(second) + int(milli.ljust(3, "0")) / 1000


def parse_srt(content: str, duration: float = 0.0) -> Transcript:
    blocks = re.split(r"\r?\n\r?\n", content.strip())
    segments: list[Segment] = []
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        timing = next((line for line in lines if "-->" in line), "")
        if not timing:
            continue
        start_text, _, end_text = timing.partition("-->")
        start, end = _parse_timestamp(start_text), _parse_timestamp(end_text)
        body = " ".join(line for line in lines if line != timing and not line.isdigit())
        body = re.sub(r"<[^>]+>", "", body).strip()
        if body:
            segments.append(Segment(start=start, end=end, text=body))
    if not segments:
        raise VNError(ErrorCode.E_RESOLVE, "字幕文件解析为空")
    deduped = _dedupe(segments)
    return Transcript(duration=duration or (deduped[-1].end if deduped else 0.0), segments=deduped, source="subtitle-file")


def load_subtitle_file(path: Path, duration: float = 0.0) -> Transcript | None:
    if not path.exists():
        return None
    content = path.read_text(encoding="utf-8", errors="ignore")
    suffix = path.suffix.lower()
    try:
        if suffix == ".json":
            return parse_bilibili_subtitle(content, duration)
        if suffix in (".srt", ".vtt"):
            return parse_srt(content, duration)
    except VNError:
        return None
    return None


def _dedupe(segments: list[Segment]) -> list[Segment]:
    """滚动字幕会产生连续重复行，这里合并相邻同文并延长结束时间。"""
    out: list[Segment] = []
    last_text = ""
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        if out and text == last_text:
            out[-1] = Segment(start=out[-1].start, end=max(out[-1].end, seg.end), text=text)
            continue
        if out and text.startswith(last_text) and len(last_text) > 6:
            out[-1] = Segment(start=out[-1].start, end=seg.end, text=text)
            last_text = text
            continue
        out.append(Segment(start=seg.start, end=seg.end, text=text))
        last_text = text
    return out
