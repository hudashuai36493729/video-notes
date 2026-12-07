"""缓存目录管理：按 platform/video_id 存放中间产物，并按总大小做 LRU 清理。"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..config import Settings


class CacheManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.cache_dir

    def dir_for(self, platform: str, video_id: str) -> Path:
        path = self.root / platform / video_id
        path.mkdir(parents=True, exist_ok=True)
        self.touch(path)
        return path

    @staticmethod
    def touch(path: Path) -> None:
        try:
            os.utime(path, None)
        except OSError:
            pass

    def video_path(self, platform: str, video_id: str) -> Path:
        return self.dir_for(platform, video_id) / "video.mp4"

    def audio_path(self, platform: str, video_id: str) -> Path:
        return self.dir_for(platform, video_id) / "audio.wav"

    def transcript_path(self, platform: str, video_id: str) -> Path:
        return self.dir_for(platform, video_id) / "transcript.json"

    def frames_dir(self, platform: str, video_id: str) -> Path:
        path = self.dir_for(platform, video_id) / "frames"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def size_of(self, path: Path) -> int:
        total = 0
        for item in path.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
        return total

    def total_size(self) -> int:
        if not self.root.exists():
            return 0
        return self.size_of(self.root)

    def evict(self, limit_gb: float | None = None) -> int:
        """超过上限时按访问时间最旧优先删除，返回释放的字节数。"""
        limit = int((limit_gb if limit_gb is not None else self.settings.cache_limit_gb) * 1024**3)
        if not self.root.exists():
            return 0
        dirs = [p for p in self.root.rglob("*") if p.is_dir() and p.parent.parent == self.root]
        entries = []
        for d in dirs:
            try:
                entries.append((d.stat().st_mtime, d, self.size_of(d)))
            except OSError:
                continue
        total = sum(size for _, _, size in entries)
        freed = 0
        for _, path, size in sorted(entries):
            if total - freed <= limit:
                break
            shutil.rmtree(path, ignore_errors=True)
            freed += size
        return freed

    def has_space(self, need_bytes: int) -> bool:
        try:
            usage = shutil.disk_usage(self.settings.output_dir)
        except OSError:
            return True
        return usage.free > need_bytes
