"""yt-dlp 封装：小红书 / 抖音 / B站 的通用兜底下载器。"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from ..config import Settings
from ..errors import ErrorCode, VNError, classify_error
from ..models import DownloadResult, Platform, Transcript, VideoMeta
from . import cookies as cookie_utils

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

_SUB_LANGS = "zh-Hans,zh-CN,zh,zh-Hant,en"


class YtDlpDownloader:
    def __init__(self, settings: Settings):
        self.settings = settings

    # ------------------------------------------------------------------
    def _cookie_file(self, platform: Platform) -> Path | None:
        candidates = {
            Platform.BILIBILI: ["bilibili", "bili"],
            Platform.XHS: ["xhs", "xiaohongshu"],
            Platform.DOUYIN: ["douyin"],
        }.get(platform, [platform.value])
        for name in candidates:
            path = self.settings.cookies_dir / f"{name}.txt"
            if path.exists() and path.stat().st_size > 0:
                return path
        return None

    def _build_cmd(
        self,
        url: str,
        workdir: Path,
        platform: Platform,
        extra: list[str] | None = None,
        cookie: Path | None = None,
    ) -> list[str]:
        out_tpl = str(workdir / "source.%(ext)s")
        cmd = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--ignore-config",
            "--no-warnings",
            "--no-playlist",
            "--no-mtime",
            "--newline",
            "--retries",
            "3",
            "--fragment-retries",
            "3",
            "--socket-timeout",
            "30",
            "-o",
            out_tpl,
            "--write-info-json",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs",
            _SUB_LANGS,
            "--sub-format",
            "srt/vtt/best",
            "-f",
            "bv*+ba/b",
            "--merge-output-format",
            "mp4",
        ]
        if self.settings.ffmpeg:
            cmd += ["--ffmpeg-location", str(Path(self.settings.ffmpeg).parent)]
        if cookie and cookie.exists():
            cmd += ["--cookies", str(cookie)]
        cmd += extra or []
        cmd.append(url)
        return cmd

    # ------------------------------------------------------------------
    def fetch(self, url: str, workdir: Path, platform: Platform, timeout: int = 900) -> DownloadResult:
        workdir.mkdir(parents=True, exist_ok=True)
        cookie = self._cookie_file(platform)
        if cookie is None and platform in (Platform.DOUYIN, Platform.XHS):
            from .bootstrap import bootstrap

            cookie = bootstrap(self.settings, platform)
        cmd = self._build_cmd(url, workdir, platform, cookie=cookie)
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired as exc:
            raise VNError(ErrorCode.E_DOWNLOAD, f"yt-dlp 下载超时（{timeout}s）", cause=exc) from exc
        stdout = (proc.stdout or b"").decode("utf-8", "ignore")
        stderr = (proc.stderr or b"").decode("utf-8", "ignore")
        if proc.returncode != 0:
            raise self._classify(stderr or stdout, platform)

        info = self._read_info(workdir)
        video = self._find_video(workdir)
        if video is None:
            raise VNError(ErrorCode.E_DOWNLOAD, f"yt-dlp 未产出视频文件\n{stderr[-800:]}")

        meta = self._build_meta(info, url, platform)
        subtitle = self._find_subtitle(workdir, meta.duration)
        return DownloadResult(meta=meta, video_path=video, subtitle=subtitle)

    # ------------------------------------------------------------------
    def _classify(self, text: str, platform: Platform) -> VNError:
        lowered = text.lower()
        if "fresh cookies" in lowered or "cookies are needed" in lowered or "login required" in lowered:
            return VNError(ErrorCode.E_AUTH_EXPIRED, text[-500:])
        if "sign in" in lowered or "private" in lowered:
            return VNError(ErrorCode.E_AUTH_REQUIRED, text[-500:])
        if "unsupported url" in lowered:
            return VNError(ErrorCode.E_UNSUPPORTED_URL, text[-300:])
        if "unable to extract" in lowered or "no video formats" in lowered:
            if platform is Platform.XHS:
                hint = (
                    "小红书通常需要分享链接里的 xsec_token：请用 App「复制链接」得到的完整链接；"
                    "仍失败则先运行 vn login xhs。"
                )
            else:
                hint = "页面结构可能已变化：先试 vn login 刷新登录态；仍失败请把视频下载后放入 input\\ 目录。"
            return VNError(ErrorCode.E_RESOLVE, text[-500:], hint)
        return classify_error(VNError(ErrorCode.E_DOWNLOAD, text[-500:]))

    def _read_info(self, workdir: Path) -> dict:
        candidates = sorted(workdir.glob("source*.info.json"))
        for path in candidates:
            try:
                return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            except (OSError, json.JSONDecodeError):
                continue
        return {}

    def _find_video(self, workdir: Path) -> Path | None:
        preferred = workdir / "source.mp4"
        if preferred.exists() and preferred.stat().st_size > 0:
            return preferred
        videos = [p for p in workdir.glob("source*.mp4") if p.stat().st_size > 0]
        if videos:
            return max(videos, key=lambda p: p.stat().st_size)
        others = [p for p in workdir.glob("source*") if p.suffix.lower() in (".mkv", ".webm", ".flv")]
        return others[0] if others else None

    def _find_subtitle(self, workdir: Path, duration: float) -> Transcript | None:
        from ..asr.subtitle import load_subtitle_file

        files = [
            p
            for p in workdir.glob("source*")
            if p.suffix.lower() in (".srt", ".vtt") and ".info." not in p.name
        ]
        files.sort(key=lambda p: (not any(lang in p.name for lang in ("zh", "zh-Hans", "zh-CN")), len(p.name)))
        for path in files:
            transcript = load_subtitle_file(path, duration)
            if transcript and transcript.segments:
                return transcript
        return None

    def _build_meta(self, info: dict, url: str, platform: Platform) -> VideoMeta:
        video_id = str(info.get("id") or "")
        if not video_id:
            match = re.search(r"/(?:video|note|explore|discovery/item)/([0-9A-Za-z]+)", url)
            video_id = match.group(1) if match else url[-12:]
        author = info.get("uploader") or info.get("channel") or info.get("creator") or ""
        published = str(info.get("upload_date") or "")
        if published and len(published) == 8:
            published = f"{published[:4]}-{published[4:6]}-{published[6:]}"
        return VideoMeta(
            platform=platform,
            video_id=video_id,
            url=url,
            title=str(info.get("title") or info.get("description") or "")[:200],
            author=str(author)[:100],
            duration=float(info.get("duration") or 0.0),
            published_at=published,
            description=str(info.get("description") or "")[:2000],
        )
