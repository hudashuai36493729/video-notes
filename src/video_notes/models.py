"""数据模型：下载结果、转写、关键帧、笔记文档。"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator


class Platform(str, Enum):
    BILIBILI = "bilibili"
    XHS = "xhs"
    DOUYIN = "douyin"
    LOCAL = "local"


class VideoMeta(BaseModel):
    platform: Platform
    video_id: str
    url: str
    title: str = ""
    author: str = ""
    duration: float = 0.0
    published_at: str = ""
    description: str = ""


class Segment(BaseModel):
    start: float
    end: float
    text: str

    @field_validator("text")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class Transcript(BaseModel):
    duration: float = 0.0
    segments: list[Segment] = Field(default_factory=list)
    source: str = ""          # 例如 bilibili-subtitle / siliconflow/SenseVoiceSmall
    language: str = "zh"

    @property
    def full_text(self) -> str:
        return "".join(seg.text for seg in self.segments)

    def slice(self, start: float, end: float) -> "Transcript":
        segs = [s for s in self.segments if s.end > start and s.start < end]
        return Transcript(duration=end - start, segments=segs, source=self.source, language=self.language)


class Frame(BaseModel):
    ts: float
    path: Path
    ocr_text: str = ""
    width: int = 0
    height: int = 0


class DownloadResult(BaseModel):
    meta: VideoMeta
    video_path: Path
    subtitle: Transcript | None = None
    audio_path: Path | None = None


# ---------------------------------------------------------------------------
# 笔记文档
# ---------------------------------------------------------------------------
class Figure(BaseModel):
    ts: float = 0.0
    path: str = ""
    caption: str = ""
    ocr_text: str = ""


class OutlineSection(BaseModel):
    heading: str
    start: float = 0.0
    end: float = 0.0
    points: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list)
    formulas: list[str] = Field(default_factory=list)
    code: list[str] = Field(default_factory=list)
    figures: list[Figure] = Field(default_factory=list)


class GlossaryItem(BaseModel):
    term: str
    meaning: str


class QuizItem(BaseModel):
    q: str
    a: str
    hint: str = ""


class NoteMeta(BaseModel):
    model: str = ""
    asr_source: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"))


class NoteDoc(BaseModel):
    title: str
    one_liner: str = ""
    audience: str = ""
    prerequisites: list[str] = Field(default_factory=list)
    pitfalls: list[str] = Field(default_factory=list)
    outline: list[OutlineSection] = Field(default_factory=list)
    glossary: list[GlossaryItem] = Field(default_factory=list)
    action_items: list[str] = Field(default_factory=list)
    quiz: list[QuizItem] = Field(default_factory=list)
    mindmap: str = ""
    meta: NoteMeta = Field(default_factory=NoteMeta)


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class Stage(str, Enum):
    QUEUED = "queued"
    RESOLVING = "resolving"
    DOWNLOADING = "downloading"
    TRANSCRIBING = "transcribing"
    KEYFRAMES = "keyframes"
    OCR = "ocr"
    SUMMARIZING = "summarizing"
    RENDERING = "rendering"
    DONE = "done"
    FAILED = "failed"


class Job(BaseModel):
    id: str
    url: str
    platform: str = ""
    video_id: str = ""
    status: JobStatus = JobStatus.QUEUED
    stage: Stage = Stage.QUEUED
    progress: float = 0.0
    message: str = ""
    error_code: str = ""
    hint: str = ""
    note_id: str | None = None
    created_at: str = ""
    updated_at: str = ""


class NoteRecord(BaseModel):
    id: str
    job_id: str = ""
    platform: str = ""
    video_id: str = ""
    title: str = ""
    md_path: str = ""
    transcript_path: str = ""
    duration: float = 0.0
    model: str = ""
    cost: float = 0.0
    created_at: str = ""
