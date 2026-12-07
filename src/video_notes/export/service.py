"""导出编排：定位结构化数据、生成目标文件、复用已有产物。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import ErrorCode, VNError
from ..models import NoteDoc, VideoMeta
from ..notes.render import slugify


@dataclass
class ExportData:
    doc: NoteDoc
    meta: VideoMeta
    md_path: Path
    base_dir: Path

    def figure_file(self, figure_path: str) -> Path:
        return (self.base_dir / figure_path).resolve()


def _candidate_json(record: dict[str, Any], settings: Settings, md_path: Path) -> list[Path]:
    platform = str(record.get("platform") or "")
    video_id = str(record.get("video_id") or "")
    candidates = []
    if platform and video_id:
        candidates.append(settings.output_dir / platform / f"{video_id}.json")
        candidates.append(settings.cache_dir / platform / video_id / "note.json")
    candidates.append(md_path.with_suffix(".json"))
    return candidates


def load_export_data(record: dict[str, Any], settings: Settings) -> ExportData:
    md_path = Path(record.get("md_path") or "")
    if not md_path.exists():
        raise VNError(ErrorCode.E_RENDER, "笔记文件不存在，无法导出", "重新生成一次笔记，或检查文件是否被移动。")
    for candidate in _candidate_json(record, settings, md_path):
        if not candidate.exists():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
            doc = NoteDoc.model_validate(payload["doc"])
            meta = VideoMeta.model_validate(payload["meta"])
        except Exception:
            continue
        return ExportData(doc=doc, meta=meta, md_path=md_path, base_dir=md_path.parent)
    raise VNError(
        ErrorCode.E_RENDER,
        "缺少结构化笔记数据（.json），无法导出排版文件",
        "用 vn note 重新生成该视频（会重建 json）；Markdown 原文仍可直接打开。",
    )


def _target_paths(data: ExportData, settings: Settings, fmt: str, out: Path | None) -> dict[str, Path]:
    slug = f"{data.meta.video_id}-{slugify(data.doc.title)}"
    if out is not None:
        if out.suffix.lower() in (".docx", ".pdf"):
            base = out.with_suffix("")
        else:
            base = out / slug
        base.parent.mkdir(parents=True, exist_ok=True)
    else:
        directory = settings.output_dir / data.meta.platform.value / "exports"
        directory.mkdir(parents=True, exist_ok=True)
        base = directory / slug
    wanted = ("docx", "pdf") if fmt == "both" else (fmt,)
    return {ext: base.with_suffix(f".{ext}") for ext in wanted}


def export_note(
    record: dict[str, Any],
    settings: Settings,
    fmt: str = "both",
    out: Path | None = None,
    force: bool = False,
) -> list[Path]:
    if fmt not in ("docx", "pdf", "both"):
        raise VNError(ErrorCode.E_RENDER, f"不支持的导出格式：{fmt}")
    data = load_export_data(record, settings)
    targets = _target_paths(data, settings, fmt, out)
    json_path = _candidate_json(record, settings, data.md_path)[0]
    source_mtime = max(data.md_path.stat().st_mtime, json_path.stat().st_mtime if json_path.exists() else 0)

    produced: list[Path] = []
    for ext, target in targets.items():
        if not force and target.exists() and target.stat().st_mtime >= source_mtime and target.stat().st_size > 1024:
            produced.append(target)
            continue
        if ext == "docx":
            from .docx_writer import write_docx

            write_docx(data, target)
        else:
            from .pdf_writer import write_pdf

            write_pdf(data, target)
        produced.append(target)
    return produced
