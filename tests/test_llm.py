from __future__ import annotations

import pytest

from video_notes.errors import VNError
from video_notes.notes.llm import _parse_json


def test_parse_plain_json():
    assert _parse_json('{"a": 1}') == {"a": 1}


def test_parse_fenced_json():
    assert _parse_json('```json\n{"a": 2}\n```') == {"a": 2}


def test_parse_json_with_prefix():
    assert _parse_json('好的，结果如下：{"a": 3}') == {"a": 3}


def test_parse_invalid_raises():
    with pytest.raises(VNError):
        _parse_json("完全不是 JSON")


def test_parse_non_object_raises():
    with pytest.raises(VNError):
        _parse_json("[1, 2, 3]")
