"""按静音切分转写窗口。

SenseVoice 接口不返回时间戳，因此把音频切成 30~60 秒的窗口，
每个窗口单独转写，窗口起点即该段文字的近似时间锚。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def detect_silences(ffmpeg: str, wav: Path, noise_db: int = -35, min_duration: float = 0.4) -> list[tuple[float, float]]:
    """返回 [(silence_start, silence_end), ...]，失败时返回空列表。"""
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-i",
        str(wav),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_duration}",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=_CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    text = (proc.stderr or b"").decode("utf-8", "ignore")
    starts = [float(m) for m in re.findall(r"silence_start:\s*(-?[0-9.]+)", text)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*(-?[0-9.]+)", text)]
    pairs: list[tuple[float, float]] = []
    for start, end in zip(starts, ends):
        if end > start >= 0:
            pairs.append((start, end))
    return pairs


def plan_windows(
    duration: float,
    silences: list[tuple[float, float]],
    target_sec: int = 45,
    min_sec: float = 15.0,
    max_sec: float = 60.0,
) -> list[tuple[float, float]]:
    """生成互不重叠、尽量在静音处下刀的窗口列表。"""
    if duration <= 0:
        return []
    if duration <= max_sec:
        return [(0.0, duration)]

    mids = [round((s + e) / 2, 2) for s, e in silences if e - s >= 0.3]
    windows: list[tuple[float, float]] = []
    start = 0.0
    guard = 0
    while start < duration - min_sec and guard < 10_000:
        guard += 1
        target = min(start + target_sec, duration)
        cut = min(target, duration)
        lo, hi = start + min_sec, min(start + max_sec, duration)
        nearby = [m for m in mids if lo <= m <= hi]
        if nearby:
            cut = min(nearby, key=lambda m: abs(m - target))
        cut = max(cut, start + min_sec)
        cut = min(cut, duration)
        windows.append((round(start, 2), round(cut, 2)))
        start = cut
        if duration - start < min_sec:
            break
    if start < duration:
        if windows and duration - windows[-1][1] < min_sec:
            last_start, _ = windows[-1]
            windows[-1] = (last_start, duration)
        else:
            windows.append((round(start, 2), duration))
    return windows
