"""转写分块：按时间连续切块，保留重叠，控制单块字数。"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..models import Segment, Transcript


@dataclass
class Chunk:
    index: int
    start: float
    end: float
    segments: list[Segment] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(seg.text for seg in self.segments)

    def lines(self, max_chars: int = 90) -> list[str]:
        """把 segment 按长度拼成带时间前缀的文本行。"""
        lines: list[str] = []
        buffer = ""
        start = self.start
        for seg in self.segments:
            if not buffer:
                start = seg.start
            buffer += seg.text
            if len(buffer) >= max_chars:
                lines.append(f"[{fmt_ts(start)}] {buffer.strip()}")
                buffer = ""
        if buffer.strip():
            lines.append(f"[{fmt_ts(start)}] {buffer.strip()}")
        return lines


def fmt_ts(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _split_long_segments(segments: list[Segment], max_len: int) -> list[Segment]:
    """把超长字幕行按字数切开，时间按比例分配，避免单块超预算。"""
    if max_len <= 0:
        return segments
    out: list[Segment] = []
    for seg in segments:
        text = seg.text
        if len(text) <= max_len:
            out.append(seg)
            continue
        parts = [text[i : i + max_len] for i in range(0, len(text), max_len)]
        span = max(seg.end - seg.start, 0.0) / len(parts)
        for index, part in enumerate(parts):
            out.append(
                Segment(
                    start=seg.start + span * index,
                    end=seg.start + span * (index + 1),
                    text=part,
                )
            )
    return out


def plan_chunks(transcript: Transcript, chunk_chars: int = 6000, overlap: int = 500) -> list[Chunk]:
    segments = [seg for seg in transcript.segments if seg.text.strip()]
    if not segments:
        return []
    segments = _split_long_segments(segments, max(chunk_chars // 2, 500))
    chunks: list[Chunk] = []
    buffer: list[Segment] = []
    size = 0
    index = 0

    def emit() -> None:
        nonlocal buffer, size, index
        if not buffer:
            return
        chunks.append(
            Chunk(
                index=index,
                start=buffer[0].start,
                end=buffer[-1].end,
                segments=list(buffer),
            )
        )
        index += 1
        tail: list[Segment] = []
        tail_size = 0
        for seg in reversed(buffer):
            if tail_size + len(seg.text) > overlap:
                break
            tail.insert(0, seg)
            tail_size += len(seg.text)
        buffer = tail
        size = tail_size

    for seg in segments:
        buffer.append(seg)
        size += len(seg.text)
        if size >= chunk_chars and len(buffer) > 2:
            emit()

    if buffer and (not chunks or buffer[-1].end > chunks[-1].end):
        chunks.append(Chunk(index=index, start=buffer[0].start, end=buffer[-1].end, segments=list(buffer)))
    return chunks


def condense(chunks: list[Chunk], max_chars: int = 20000) -> str:
    """把多块转写压缩成供“总览”使用的文本。"""
    text = "\n".join(
        f"[{fmt_ts(chunk.start)}-{fmt_ts(chunk.end)}] {chunk.text}" for chunk in chunks
    )
    if len(text) <= max_chars:
        return text
    keep = max(60, max_chars // max(len(chunks), 1))
    condensed = "\n".join(f"[{fmt_ts(c.start)}-{fmt_ts(c.end)}] {c.text[:keep]}" for c in chunks)
    return condensed[: max_chars + 200]
