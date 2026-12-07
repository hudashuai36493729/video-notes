"""端到端流水线：下载 → 转写 → 抽帧 OCR → LLM 成稿 → 渲染落盘。"""
from __future__ import annotations

import json
import logging
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..asr import build_asr
from ..config import Settings
from ..download.normalize import ResolvedURL, normalize
from ..download.router import DownloaderRouter
from ..errors import ErrorCode, VNError
from ..media.ffmpeg import FFmpeg
from ..media.frames import FrameExtractor
from ..models import (
    DownloadResult,
    Frame,
    JobStatus,
    NoteDoc,
    Platform,
    Segment,
    Stage,
    Transcript,
    VideoMeta,
)
from ..ocr import get_ocr
from ..storage.cache import CacheManager
from ..storage.db import Database
from .chunker import Chunk, fmt_ts, plan_chunks
from .llm import LLMClient
from .merge import (
    attach_figures,
    build_note,
    clamp_sections,
    collect_candidates,
    ensure_min_figures,
    merge_glossary,
    merge_sections,
)
from .prompts import (
    EXTRACT_SYSTEM,
    OVERVIEW_SYSTEM,
    build_extract_prompt,
    build_overview_prompt,
)
from .render import render_markdown, slugify
from .schema import ExtractedChunk, Overview

logger = logging.getLogger(__name__)

EmitFn = Callable[[Stage, float, str], None]


@dataclass
class NoteOutcome:
    note_id: str
    md_path: Path
    doc: NoteDoc
    meta: VideoMeta
    reused: bool = False


class Pipeline:
    def __init__(self, settings: Settings, db: Database, cache: CacheManager):
        self.settings = settings
        self.db = db
        self.cache = cache
        self.ffmpeg = FFmpeg(settings)
        self.router = DownloaderRouter(settings, self.ffmpeg, cache)
        self.extractor = FrameExtractor(settings, self.ffmpeg)

    # ------------------------------------------------------------------
    def run(
        self,
        raw: str,
        force: bool = False,
        ocr: bool | None = None,
        emit: EmitFn | None = None,
    ) -> NoteOutcome:
        emit = emit or (lambda *_: None)
        self.settings.ensure_dirs()
        started = time.time()
        ocr_enabled = self.settings.enable_ocr if ocr is None else ocr

        emit(Stage.RESOLVING, 0.02, "解析链接")
        existing = self._find_existing(raw)
        if existing and not force:
            emit(Stage.DONE, 1.0, "已有笔记，直接复用（--force 可重新生成）")
            return existing

        resolved = normalize(raw, self.settings)
        if resolved.kind == "article":
            return self._run_article(resolved, force, emit)

        if not self.cache.has_space(600 * 1024 * 1024):
            raise VNError(ErrorCode.E_DISK, "磁盘剩余空间不足 600MB")

        emit(Stage.DOWNLOADING, 0.08, "下载视频")
        result = self.router.fetch(
            raw,
            force=force,
            on_progress=lambda p, m: emit(Stage.DOWNLOADING, 0.08 + p * 0.22, m),
        )
        meta = result.meta
        workdir = self.cache.dir_for(meta.platform.value, meta.video_id)
        logger.info("视频信息：%s / %s / %.0fs", meta.platform.value, meta.title, meta.duration)

        transcript = self._transcript(result, workdir, force, emit)
        frames = self._frames(result.video_path, workdir, meta.duration, force, ocr_enabled, emit)
        doc = self._summarize(meta, transcript, frames, workdir, force, emit)
        outcome = self._render(doc, meta, workdir, emit)
        logger.info("完成，用时 %.1fs → %s", time.time() - started, outcome.md_path)
        return outcome

    # ------------------------------------------------------------------
    def _run_article(self, resolved: ResolvedURL, force: bool, emit: EmitFn) -> NoteOutcome:
        """B站专栏文章分支：抓正文 → 复用提炼流水线生成笔记（无视频/无画面）。"""
        from ..download.bilibili_article import fetch_article

        cv_id = resolved.video_id  # 形如 cv123456
        emit(Stage.DOWNLOADING, 0.08, "抓取专栏文章")
        article = fetch_article(cv_id, self.settings)
        meta = VideoMeta(
            platform=Platform.BILIBILI,
            video_id=cv_id,
            url=resolved.url,
            title=article.title,
            author=article.author,
            published_at=article.published_at,
            description=article.summary,
        )
        workdir = self.cache.dir_for(Platform.BILIBILI.value, cv_id)
        text = article.content_text.strip()
        if not text:
            raise VNError(ErrorCode.E_DOWNLOAD, "专栏正文为空，可能已删除或需登录")
        # 文章没有时间轴：用「字符偏移」充当虚拟秒，让分块/去重/排序逻辑复用
        transcript = Transcript(
            duration=float(len(text)),
            segments=[Segment(start=0.0, end=float(len(text)), text=text)],
            source="bilibili-article",
            language="zh",
        )
        emit(Stage.SUMMARIZING, 0.4, "提炼文章要点")
        doc = self._summarize(meta, transcript, [], workdir, force, emit)
        return self._render(doc, meta, workdir, emit)

    # ------------------------------------------------------------------
    def _find_existing(self, raw: str) -> NoteOutcome | None:
        from ..download.router import resolve_local_path

        try:
            local = resolve_local_path(raw, self.settings)
            if local is not None:
                platform, video_id = "local", local.stem
            else:
                resolved = normalize(raw, self.settings)
                platform, video_id = resolved.platform.value, resolved.video_id
        except VNError:
            return None
        record = self.db.find_note_by_video(platform, video_id)
        if not record:
            return None
        md_path = Path(record.get("md_path") or "")
        if not md_path.exists():
            return None
        workdir = self.cache.dir_for(platform, video_id)
        note_json = workdir / "note.json"
        if not note_json.exists():
            return None
        try:
            payload = json.loads(note_json.read_text(encoding="utf-8"))
            doc = NoteDoc.model_validate(payload["doc"])
            meta = VideoMeta.model_validate(payload["meta"])
        except Exception:
            return None
        return NoteOutcome(note_id=record["id"], md_path=md_path, doc=doc, meta=meta, reused=True)

    # ------------------------------------------------------------------
    def _transcript(self, result: DownloadResult, workdir: Path, force: bool, emit: EmitFn):
        cache_path = workdir / "transcript.json"
        if cache_path.exists() and not force:
            try:
                from ..models import Transcript

                transcript = Transcript.model_validate_json(cache_path.read_text(encoding="utf-8"))
                if transcript.segments:
                    emit(Stage.TRANSCRIBING, 0.4, "复用已缓存的转写")
                    return transcript
            except Exception:
                pass

        if result.subtitle and result.subtitle.segments:
            emit(Stage.TRANSCRIBING, 0.42, "使用平台字幕")
            transcript = result.subtitle
        else:
            emit(Stage.TRANSCRIBING, 0.3, "提取音频")
            audio = result.audio_path or self.cache.audio_path(result.meta.platform.value, result.meta.video_id)
            if not audio.exists() or force:
                self.ffmpeg.extract_audio(result.video_path, audio)
            emit(Stage.TRANSCRIBING, 0.35, "云端转写中")
            backend = build_asr(self.settings, self.ffmpeg)
            info = self.ffmpeg.probe(result.video_path)
            transcript = backend.transcribe(
                audio,
                duration=info.duration or result.meta.duration,
                on_progress=lambda p, m: emit(Stage.TRANSCRIBING, 0.35 + p * 0.25, m),
            )
        try:
            cache_path.write_text(transcript.model_dump_json(indent=2), encoding="utf-8")
        except OSError as exc:
            logger.warning("写入转写缓存失败：%s", exc)
        return transcript

    # ------------------------------------------------------------------
    def _frames(
        self,
        video_path: Path,
        workdir: Path,
        duration: float,
        force: bool,
        ocr_enabled: bool,
        emit: EmitFn,
    ) -> list[Frame]:
        frames_json = workdir / "frames.json"
        if frames_json.exists() and not force:
            try:
                payload = json.loads(frames_json.read_text(encoding="utf-8"))
                frames = [Frame.model_validate(item) for item in payload]
                frames = [f for f in frames if Path(f.path).exists()]
                if frames:
                    emit(Stage.KEYFRAMES, 0.62, "复用已抽帧")
                    return frames
            except Exception:
                pass

        emit(Stage.KEYFRAMES, 0.56, "抽取关键帧")
        frames = self.extractor.extract(
            video_path,
            workdir / "frames",
            duration=duration,
        )
        if not frames:
            logger.warning("没有抽到任何关键帧")
        if ocr_enabled and frames:
            engine = get_ocr()
            total = len(frames)
            for idx, frame in enumerate(frames, start=1):
                frame.ocr_text = engine.read(frame.path)
                emit(Stage.OCR, 0.62 + 0.08 * idx / total, f"识别画面文字 {idx}/{total}")
        try:
            frames_json.write_text(
                json.dumps([f.model_dump(mode="json") for f in frames], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("写入抽帧缓存失败：%s", exc)
        return frames

    # ------------------------------------------------------------------
    def _summarize(
        self,
        meta: VideoMeta,
        transcript,
        frames: list[Frame],
        workdir: Path,
        force: bool,
        emit: EmitFn,
    ) -> NoteDoc:
        emit(Stage.SUMMARIZING, 0.72, "提炼知识点")
        llm = LLMClient(self.settings)
        chunk_chars = self.settings.chunk_chars
        chunks = plan_chunks(transcript, chunk_chars, self.settings.chunk_overlap)
        # 长视频保护：块数过多时逐步合并，避免几十次串行 LLM 调用与成本失控
        while len(chunks) > 40 and chunk_chars < 40_000:
            chunk_chars = int(chunk_chars * 1.5)
            chunks = plan_chunks(transcript, chunk_chars, self.settings.chunk_overlap)
        if not chunks:
            raise VNError(ErrorCode.E_ASR, "转写内容为空，无法生成笔记")

        extracted: list[ExtractedChunk | None] = [None] * len(chunks)
        total = len(chunks)
        done = 0
        workers = min(3, total)
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {
                pool.submit(
                    self._extract_chunk,
                    llm,
                    meta,
                    chunk,
                    frames,
                ): chunk.index
                for chunk in chunks
            }
            for future in as_completed(futures):
                index = futures[future]
                extracted[index] = future.result()
                done += 1
                emit(Stage.SUMMARIZING, 0.72 + 0.08 * done / total, f"提炼 {done}/{total} 段")

        sections = merge_sections([item for item in extracted if item])
        candidates = collect_candidates([item for item in extracted if item])
        frames = self._ensure_candidate_frames(frames, candidates, meta, workdir, emit)
        assets_rel = f"assets/{meta.video_id}"
        attach_figures(sections, candidates, frames, assets_rel)
        ensure_min_figures(sections, frames, assets_rel)

        emit(Stage.SUMMARIZING, 0.82, "生成总览与自测题")
        overview = self._overview(llm, meta, sections, transcript)
        glossary = merge_glossary([item for item in extracted if item], overview)
        doc = build_note(
            meta=meta,
            overview=overview,
            sections=sections,
            glossary=glossary,
            asr_source=transcript.source,
            model=llm.model,
            input_tokens=llm.input_tokens,
            output_tokens=llm.output_tokens,
            cost=llm.cost,
        )
        doc_path = workdir / "note.json"
        try:
            doc_path.write_text(
                json.dumps({"doc": doc.model_dump(mode="json"), "meta": meta.model_dump(mode="json")}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("写入笔记缓存失败：%s", exc)
        return doc

    def _extract_chunk(self, llm: LLMClient, meta: VideoMeta, chunk: Chunk, frames: list[Frame]) -> ExtractedChunk:
        ocr_lines = [
            f"- {fmt_ts(frame.ts)}: {frame.ocr_text.splitlines()[0]}"
            for frame in frames
            if frame.ocr_text and chunk.start - 5 <= frame.ts <= chunk.end + 5
        ][:12]
        prompt = build_extract_prompt(meta, chunk.start, chunk.end, chunk.lines(), ocr_lines, fmt_ts)
        last_error: Exception | None = None
        for attempt in range(2):
            data = llm.json_chat(EXTRACT_SYSTEM, prompt, max_tokens=2600, temperature=0.2)
            try:
                extracted = ExtractedChunk.model_validate(data)
                extracted.sections = clamp_sections(extracted.sections, chunk.start, chunk.end)
                return extracted
            except Exception as exc:
                last_error = exc
                logger.warning("第 %s 段结构化失败（第 %s 次）：%s", chunk.index + 1, attempt + 1, exc)
        raise VNError(
            ErrorCode.E_LLM,
            f"第 {chunk.index + 1} 段笔记结构不合规：{last_error}",
            "模型返回格式异常，重跑一次通常可恢复；持续失败请更换 DEEPSEEK_MODEL。",
        )

    def _overview(self, llm: LLMClient, meta: VideoMeta, sections, transcript) -> Overview:
        condensed = "\n".join(
            f"- [{fmt_ts(s.start)}-{fmt_ts(s.end)}] {s.heading}：" + "；".join(s.points[:4]) for s in sections
        )
        prompt = build_overview_prompt(meta, fmt_ts(meta.duration), condensed)
        last_error: Exception | None = None
        for attempt in range(2):
            data = llm.json_chat(OVERVIEW_SYSTEM, prompt, max_tokens=2200, temperature=0.4)
            try:
                return Overview.model_validate(data)
            except Exception as exc:
                last_error = exc
                logger.warning("总览结构化失败（第 %s 次）：%s", attempt + 1, exc)
        raise VNError(ErrorCode.E_LLM, f"总览结构不合规：{last_error}")

    def _ensure_candidate_frames(
        self,
        frames: list[Frame],
        candidates,
        meta: VideoMeta,
        workdir: Path,
        emit: EmitFn,
    ) -> list[Frame]:
        if not candidates:
            return frames
        frames_dir = workdir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        added: list[Frame] = []
        for candidate in candidates:
            if any(abs(f.ts - candidate.ts) <= 6 for f in frames):
                continue
            out = frames_dir / f"frame_{int(candidate.ts * 1000):08d}.jpg"
            try:
                self.ffmpeg.frame_at(workdir / "video.mp4", candidate.ts, out, width=1280)
            except Exception:
                continue
            frame = Frame(ts=candidate.ts, path=out)
            frame.ocr_text = get_ocr().read(out)
            added.append(frame)
        if added:
            frames = sorted(frames + added, key=lambda f: f.ts)
        return frames

    # ------------------------------------------------------------------
    def _render(self, doc: NoteDoc, meta: VideoMeta, workdir: Path, emit: EmitFn) -> NoteOutcome:
        emit(Stage.RENDERING, 0.92, "写入笔记文件")
        platform_dir = self.settings.output_dir / meta.platform.value
        assets_dir = platform_dir / "assets" / meta.video_id
        assets_dir.mkdir(parents=True, exist_ok=True)
        for section in doc.outline:
            for figure in section.figures:
                source = workdir / "frames" / Path(figure.path).name
                if source.exists():
                    shutil.copy2(source, assets_dir / source.name)
                else:
                    figure.path = ""
        md = render_markdown(doc, meta)
        md_path = platform_dir / f"{meta.video_id}-{slugify(doc.title)}.md"
        # 结构化数据随笔记落盘，供 Word/PDF 导出复用（缓存被清理也不影响）
        sidecar = platform_dir / f"{meta.video_id}.json"
        try:
            sidecar.write_text(
                json.dumps(
                    {"doc": doc.model_dump(mode="json"), "meta": meta.model_dump(mode="json")},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("写入导出用 json 失败：%s", exc)
        # 重新生成时标题可能变化，清掉同一视频的旧文件，避免 output 里堆重复笔记
        for old in platform_dir.glob(f"{meta.video_id}-*.md"):
            if old.resolve() != md_path.resolve():
                old.unlink(missing_ok=True)
        md_path.write_text(md, encoding="utf-8")

        transcript_path = workdir / "transcript.json"
        note_id = self.db.add_note(
            job_id="",
            platform=meta.platform.value,
            video_id=meta.video_id,
            title=doc.title,
            md_path=str(md_path),
            transcript_path=str(transcript_path) if transcript_path.exists() else "",
            duration=meta.duration,
            model=doc.meta.model,
            cost=doc.meta.cost,
        )
        emit(Stage.DONE, 1.0, "完成")
        return NoteOutcome(note_id=note_id, md_path=md_path, doc=doc, meta=meta)
