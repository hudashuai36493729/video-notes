from __future__ import annotations

import json

from video_notes.asr.subtitle import parse_bilibili_subtitle, parse_srt
from video_notes.errors import VNError


def test_parse_bilibili_subtitle():
    payload = {
        "body": [
            {"from": 0.0, "to": 2.5, "content": "大家好"},
            {"from": 2.5, "to": 5.0, "content": "今天讲三个要点"},
            {"from": 5.0, "to": 8.0, "content": "今天讲三个要点"},
        ]
    }
    transcript = parse_bilibili_subtitle(json.dumps(payload), duration=10)
    assert transcript.source == "bilibili-subtitle"
    assert len(transcript.segments) == 2
    assert transcript.segments[0].text == "大家好"
    assert transcript.segments[1].end == 8.0


def test_parse_srt():
    content = """1
00:00:00,000 --> 00:00:02,500
第一句话

2
00:00:02,500 --> 00:00:05,000
第二句话
"""
    transcript = parse_srt(content, duration=5)
    assert len(transcript.segments) == 2
    assert transcript.segments[0].start == 0.0
    assert transcript.segments[1].end == 5.0


def test_parse_bilibili_empty_raises():
    try:
        parse_bilibili_subtitle(json.dumps({"body": []}))
    except VNError as exc:
        assert exc.code.value in ("E_RESOLVE",)
    else:  # pragma: no cover
        raise AssertionError("应当抛出异常")
