from __future__ import annotations

from pathlib import Path

from video_notes.cli import _load_env_file, _write_env_file


def test_env_roundtrip(tmp_path: Path):
    path = tmp_path / ".env"
    _write_env_file(path, {"DEEPSEEK_API_KEY": "sk-1", "SILICONFLOW_API_KEY": "sf-2"})
    values = _load_env_file(path)
    assert values["DEEPSEEK_API_KEY"] == "sk-1"
    assert values["SILICONFLOW_API_KEY"] == "sf-2"


def test_env_keeps_comments(tmp_path: Path):
    path = tmp_path / ".env"
    _write_env_file(path, {"DEEPSEEK_API_KEY": "sk-x"})
    content = path.read_text(encoding="utf-8")
    assert "#" in content
    assert "DEEPSEEK_API_KEY=sk-x" in content


def test_env_missing_file(tmp_path: Path):
    assert _load_env_file(tmp_path / "nope.env") == {}
