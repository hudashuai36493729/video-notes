"""下载路由：按平台选择下载器，带缓存与兜底。"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

from ..config import Settings
from ..errors import ErrorCode, VNError
from ..media.ffmpeg import FFmpeg
from ..models import DownloadResult, Platform, Transcript, VideoMeta
from ..storage.cache import CacheManager
from .bilibili import BilibiliDownloader
from .normalize import ResolvedURL, normalize
from .playwright_fallback import BrowserSession
from .ytdlp import YtDlpDownloader

logger = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]


class DownloaderRouter:
    def __init__(self, settings: Settings, ffmpeg: FFmpeg, cache: CacheManager):
        self.settings = settings
        self.ffmpeg = ffmpeg
        self.cache = cache
        self.bilibili = BilibiliDownloader(settings, ffmpeg)
        self.ytdlp = YtDlpDownloader(settings)
        self.browser = BrowserSession(settings)

    # ------------------------------------------------------------------
    def fetch(
        self,
        raw: str,
        force: bool = False,
        on_progress: ProgressFn | None = None,
    ) -> DownloadResult:
        local = resolve_local_path(raw, self.settings)
        if local is not None:
            return self._fetch_local(local, on_progress)
        resolved = normalize(raw, self.settings)
        workdir = self.cache.dir_for(resolved.platform.value, resolved.video_id)
        video_path = workdir / "video.mp4"

        if video_path.exists() and video_path.stat().st_size > 0 and not force:
            cached = self._load_cached(resolved, workdir)
            if cached:
                if on_progress:
                    on_progress(1.0, "命中缓存")
                return cached

        if on_progress:
            on_progress(0.05, f"解析 {resolved.platform.value} 链接")
        result = self._dispatch(resolved, workdir, on_progress)
        result = self._normalize_video_path(result, workdir)
        self._validate(result)
        self._save_cached(result, workdir)
        return result

    @staticmethod
    def _normalize_video_path(result: DownloadResult, workdir: Path) -> DownloadResult:
        """统一下载产物为 <workdir>/video.mp4，保证缓存命中与后续步骤一致。"""
        target = workdir / "video.mp4"
        source = Path(result.video_path)
        if source.resolve() == target.resolve():
            return result
        if not source.exists():
            return result
        import shutil

        try:
            shutil.move(str(source), str(target))
        except OSError:
            shutil.copy2(source, target)
        result.video_path = target
        return result

    # ------------------------------------------------------------------
    def _dispatch(self, resolved: ResolvedURL, workdir: Path, on_progress: ProgressFn | None) -> DownloadResult:
        if on_progress:
            on_progress(0.15, "下载视频")
        if resolved.platform is Platform.BILIBILI:
            try:
                return self.bilibili.fetch(resolved, workdir)
            except VNError as exc:
                logger.warning("B站 API 下载失败，改用 yt-dlp：%s", exc)
                return self.ytdlp.fetch(resolved.url, workdir, resolved.platform)

        try:
            return self.ytdlp.fetch(resolved.url, workdir, resolved.platform)
        except VNError as exc:
            logger.warning("%s yt-dlp 失败（%s），尝试浏览器兜底", resolved.platform.value, exc)
            if on_progress:
                on_progress(0.2, "浏览器兜底抓取")
            result = self.browser.fetch_video(resolved.url, workdir, resolved.platform)
            result.meta.video_id = resolved.video_id or result.meta.video_id
            return result

    # ------------------------------------------------------------------
    def _validate(self, result: DownloadResult) -> None:
        info = self.ffmpeg.probe(result.video_path)
        if not info.has_video:
            raise VNError(ErrorCode.E_DOWNLOAD, "下载到的文件没有视频流")
        size = result.video_path.stat().st_size
        if size > self.settings.max_bytes:
            raise VNError(
                ErrorCode.E_TOO_LONG,
                f"视频文件过大：{size / 1024**2:.0f}MB（上限 {self.settings.max_bytes / 1024**2:.0f}MB）",
            )
        duration = info.duration or result.meta.duration
        if duration > self.settings.max_duration:
            raise VNError(
                ErrorCode.E_TOO_LONG,
                f"视频时长 {duration / 60:.0f} 分钟超过上限 {self.settings.max_duration / 60:.0f} 分钟",
            )
        result.meta.duration = duration or result.meta.duration
        if not result.meta.title:
            result.meta.title = f"{result.meta.platform.value}-{result.meta.video_id}"

    # ------------------------------------------------------------------
    def _save_cached(self, result: DownloadResult, workdir: Path) -> None:
        try:
            (workdir / "meta.json").write_text(
                result.meta.model_dump_json(indent=2), encoding="utf-8"
            )
            if result.subtitle:
                (workdir / "subtitle.json").write_text(
                    result.subtitle.model_dump_json(indent=2), encoding="utf-8"
                )
        except OSError as exc:
            logger.warning("缓存元数据失败：%s", exc)

    def _load_cached(self, resolved: ResolvedURL, workdir: Path) -> DownloadResult | None:
        meta_path = workdir / "meta.json"
        if not meta_path.exists():
            return None
        try:
            meta = VideoMeta.model_validate_json(meta_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        subtitle: Transcript | None = None
        subtitle_path = workdir / "subtitle.json"
        if subtitle_path.exists():
            try:
                subtitle = Transcript.model_validate_json(subtitle_path.read_text(encoding="utf-8"))
            except Exception:
                subtitle = None
        return DownloadResult(meta=meta, video_path=workdir / "video.mp4", subtitle=subtitle)

    # ------------------------------------------------------------------
    def _fetch_local(self, path: Path, on_progress: ProgressFn | None = None) -> DownloadResult:
        if not path.exists():
            raise VNError(ErrorCode.E_DOWNLOAD, f"文件不存在：{path}")
        if on_progress:
            on_progress(0.3, "读取本地文件")
        info = self.ffmpeg.probe(path)
        if not info.has_video:
            raise VNError(ErrorCode.E_DOWNLOAD, f"不是视频文件：{path}")
        video_id = path.stem
        workdir = self.cache.dir_for(Platform.LOCAL.value, video_id)
        target = workdir / "video.mp4"
        if target.resolve() != path.resolve():
            import shutil

            shutil.copy2(path, target)
        meta = VideoMeta(
            platform=Platform.LOCAL,
            video_id=video_id,
            url=str(path),
            title=path.stem,
            author="",
            duration=info.duration,
        )
        result = DownloadResult(meta=meta, video_path=target)
        self._validate(result)
        self._save_cached(result, workdir)
        return result


def resolve_local_path(raw: str, settings: Settings) -> Path | None:
    """支持绝对路径、相对路径，以及直接写 input\\ 目录里的文件名。"""
    text = (raw or "").strip().strip('"').strip("'")
    if not text or text.startswith(("http://", "https://")):
        return None
    candidate = Path(text)
    if candidate.is_file():
        return candidate
    in_input = settings.input_dir / text
    if in_input.is_file():
        return in_input
    return None
