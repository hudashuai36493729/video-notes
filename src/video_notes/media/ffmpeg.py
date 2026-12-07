"""ffmpeg / ffprobe 封装。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings
from ..errors import ErrorCode, VNError

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class MediaInfo:
    duration: float = 0.0
    width: int = 0
    height: int = 0
    has_audio: bool = False
    has_video: bool = False


class FFmpeg:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.ffmpeg = settings.ffmpeg
        self.ffprobe = settings.ffprobe

    # ------------------------------------------------------------------
    def available(self) -> bool:
        return bool(self.ffmpeg) and (Path(self.ffmpeg).exists() or shutil.which(self.ffmpeg) is not None)

    def run(self, args: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
        if not self.available():
            raise VNError(ErrorCode.E_FFMPEG, f"找不到 ffmpeg：{self.ffmpeg}")
        cmd = [self.ffmpeg, "-hide_banner", "-nostdin", *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout,
                creationflags=_CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            raise VNError(ErrorCode.E_FFMPEG, f"ffmpeg 超时（{timeout}s）", cause=exc) from exc
        if proc.returncode != 0:
            tail = (proc.stderr or b"").decode("utf-8", "ignore")[-1200:]
            raise VNError(ErrorCode.E_FFMPEG, f"ffmpeg 失败：{tail}")
        return proc

    # ------------------------------------------------------------------
    def probe(self, path: Path) -> MediaInfo:
        cmd = [
            self.ffprobe or "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height",
            "-of",
            "json",
            str(path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=_CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as exc:
            raise VNError(ErrorCode.E_FFMPEG, f"ffprobe 不可用：{exc}", cause=exc) from exc
        if proc.returncode != 0:
            raise VNError(ErrorCode.E_FFMPEG, "ffprobe 无法读取视频信息")
        data = json.loads(proc.stdout.decode("utf-8", "ignore") or "{}")
        info = MediaInfo()
        try:
            info.duration = float(data.get("format", {}).get("duration") or 0.0)
        except (TypeError, ValueError):
            info.duration = 0.0
        for stream in data.get("streams", []):
            codec_type = stream.get("codec_type")
            if codec_type == "video":
                info.has_video = True
                info.width = int(stream.get("width") or 0)
                info.height = int(stream.get("height") or 0)
            elif codec_type == "audio":
                info.has_audio = True
        return info

    # ------------------------------------------------------------------
    def mux(self, video: Path, audio: Path | None, out: Path) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        if audio is None:
            self.run(["-y", "-i", str(video), "-c", "copy", "-movflags", "+faststart", str(out)])
            return out
        try:
            self.run(
                [
                    "-y",
                    "-i", str(video),
                    "-i", str(audio),
                    "-c", "copy",
                    "-movflags", "+faststart",
                    str(out),
                ]
            )
        except VNError:
            # 容器不兼容时退回重编码音频
            self.run(
                [
                    "-y",
                    "-i", str(video),
                    "-i", str(audio),
                    "-c:v", "copy",
                    "-c:a", "aac",
                    "-b:a", "128k",
                    "-movflags", "+faststart",
                    str(out),
                ]
            )
        return out

    def extract_audio(self, video: Path, out: Path) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        self.run(
            [
                "-y",
                "-i", str(video),
                "-vn",
                "-ac", "1",
                "-ar", "16000",
                "-c:a", "pcm_s16le",
                str(out),
            ]
        )
        return out

    def cut_audio(self, wav: Path, start: float, duration: float, out: Path) -> Path:
        self.run(
            [
                "-y",
                "-ss", f"{start:.3f}",
                "-t", f"{duration:.3f}",
                "-i", str(wav),
                "-c", "copy",
                str(out),
            ]
        )
        return out

    def frame_at(self, video: Path, ts: float, out: Path, width: int = 1280) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        self.run(
            [
                "-y",
                "-ss", f"{ts:.3f}",
                "-i", str(video),
                "-frames:v", "1",
                "-vf", f"scale={width}:-2",
                "-q:v", "3",
                str(out),
            ],
            timeout=120,
        )
        return out

    # ------------------------------------------------------------------
    def scene_timestamps(self, video: Path, threshold: float = 0.3, max_scan_sec: int = 3600) -> list[float]:
        """用 ffmpeg scene 检测列出画面切换时刻（秒）。"""
        args = [
            "-ss", "0",
            "-t", str(max_scan_sec),
            "-i", str(video),
            "-filter:v", f"select='gt(scene,{threshold})',showinfo",
            "-an",
            "-f", "null",
            "-",
        ]
        try:
            proc = subprocess.run(
                [self.ffmpeg, "-hide_banner", "-nostdin", *args],
                capture_output=True,
                timeout=600,
                creationflags=_CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        text = (proc.stderr or b"").decode("utf-8", "ignore")
        stamps = [float(m) for m in re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", text)]
        return sorted({round(s, 2) for s in stamps})
