from __future__ import annotations

from video_notes.media.frames import build_frame_plan


def test_plan_covers_duration_and_caps():
    plan = build_frame_plan(duration=600, scene_ts=[10, 20, 30], max_frames=10, interval=60)
    assert len(plan) <= 10
    assert plan == sorted(plan)
    assert all(0 < ts < 600 for ts in plan)


def test_plan_prefers_forced():
    plan = build_frame_plan(duration=100, scene_ts=[], forced_ts=[12.3, 45.6], max_frames=5, interval=30)
    assert 12.3 in plan and 45.6 in plan


def test_plan_min_gap():
    plan = build_frame_plan(duration=100, scene_ts=[], forced_ts=[10, 10.5, 11], max_frames=10, interval=20)
    for previous, current in zip(plan, plan[1:]):
        assert current - previous >= 2


def test_plan_short_video():
    plan = build_frame_plan(duration=3, scene_ts=[], max_frames=10, interval=8)
    assert plan
    assert all(ts <= 3 for ts in plan)


def test_plan_zero_duration():
    assert build_frame_plan(duration=0, scene_ts=[]) == []
