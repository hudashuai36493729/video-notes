from __future__ import annotations

from video_notes.asr.window import plan_windows


def test_short_audio_single_window():
    assert plan_windows(30, []) == [(0.0, 30)]


def test_windows_cover_duration():
    windows = plan_windows(600, [])
    assert windows[0][0] == 0.0
    assert windows[-1][1] == 600
    for start, end in windows:
        assert 0 < end - start <= 60
    for previous, current in zip(windows, windows[1:]):
        assert abs(current[0] - previous[1]) < 1e-6


def test_windows_snap_to_silence():
    windows = plan_windows(300, [(42.0, 44.0), (88.0, 90.0)], target_sec=45)
    assert abs(windows[0][1] - 43.0) < 0.01


def test_windows_no_tiny_tail():
    windows = plan_windows(95, [], target_sec=45, min_sec=15)
    for start, end in windows:
        assert end - start >= 10


def test_zero_duration():
    assert plan_windows(0, []) == []
