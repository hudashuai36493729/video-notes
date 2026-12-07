"""关键帧计划、抽取与去重。"""
from __future__ import annotations

import shutil
from pathlib import Path

from ..config import Settings
from ..models import Frame
from .ffmpeg import FFmpeg


def build_frame_plan(
    duration: float,
    scene_ts: list[float],
    forced_ts: list[float] | None = None,
    max_frames: int = 40,
    interval: int = 8,
    min_gap: float = 2.0,
) -> list[float]:
    """合并「LLM 指定时刻 + 场景切换 + 均匀采样」，输出有序、去近邻的时刻表。

    LLM 指定的时刻优先级最高：先全部收下，再用场景/均匀采样补齐，且补位不得挤掉指定帧。
    """
    duration = max(duration, 0.0)
    if duration <= 0:
        return []
    budget = max(1, max_frames)
    accepted: list[float] = []

    def try_add(ts: float) -> bool:
        if not (0.3 <= ts <= duration - 0.3):
            return False
        if len(accepted) >= budget:
            return False
        if any(abs(ts - other) < min_gap for other in accepted):
            return False
        accepted.append(round(ts, 1))
        return True

    for ts in forced_ts or []:
        try_add(float(ts))

    scenes = sorted(t for t in scene_ts if 0.5 <= t <= duration - 0.5)
    remaining = budget - len(accepted)
    if scenes and remaining > 0:
        step = max(1, len(scenes) // remaining)
        for ts in scenes[::step]:
            if len(accepted) >= budget:
                break
            try_add(float(ts))

    if interval > 0:
        ts = interval / 2
        while ts < duration and len(accepted) < budget:
            try_add(float(ts))
            ts += interval

    if len(accepted) < min(3, budget):
        step = duration / (min(3, budget) + 1)
        for index in range(1, min(3, budget) + 1):
            try_add(round(step * index, 1))

    return sorted(accepted)[:budget]


def _gray_signature(path: Path) -> list[int]:
    from PIL import Image

    with Image.open(path) as img:
        small = img.convert("L").resize((8, 8))
        return list(small.tobytes())


def _is_duplicate(sig_a: list[int], sig_b: list[int], threshold: float = 5.0) -> bool:
    if not sig_a or len(sig_a) != len(sig_b):
        return False
    diff = sum(abs(a - b) for a, b in zip(sig_a, sig_b)) / len(sig_a)
    return diff < threshold


class FrameExtractor:
    def __init__(self, settings: Settings, ffmpeg: FFmpeg):
        self.settings = settings
        self.ffmpeg = ffmpeg

    def extract(
        self,
        video: Path,
        frames_dir: Path,
        duration: float,
        forced_ts: list[float] | None = None,
        clean: bool = True,
    ) -> list[Frame]:
        if clean and frames_dir.exists():
            shutil.rmtree(frames_dir, ignore_errors=True)
        frames_dir.mkdir(parents=True, exist_ok=True)

        scene_ts: list[float] = []
        if self.settings.scene_threshold > 0:
            try:
                scene_ts = self.ffmpeg.scene_timestamps(video, self.settings.scene_threshold)
            except Exception:
                scene_ts = []

        plan = build_frame_plan(
            duration=duration,
            scene_ts=scene_ts,
            forced_ts=forced_ts,
            max_frames=self.settings.max_frames,
            interval=self.settings.frame_interval_sec,
        )

        frames: list[Frame] = []
        signatures: list[list[int]] = []
        for ts in plan:
            out = frames_dir / f"frame_{int(ts * 1000):08d}.jpg"
            try:
                self.ffmpeg.frame_at(video, ts, out, width=1280)
            except Exception:
                continue
            if not out.exists() or out.stat().st_size == 0:
                continue
            try:
                sig = _gray_signature(out)
            except Exception:
                sig = []
            if any(_is_duplicate(previous, sig) for previous in signatures):
                out.unlink(missing_ok=True)
                continue
            signatures.append(sig)
            frames.append(Frame(ts=ts, path=out, width=0, height=0))
        return frames
