from __future__ import annotations

from pathlib import Path

from video_notes.download import cookies as ck


def test_write_and_load_roundtrip(tmp_path: Path):
    path = tmp_path / "cookies.txt"
    ck.write_netscape(
        path,
        [
            {"domain": ".douyin.com", "path": "/", "secure": True, "expires": 1700000000, "name": "ttwid", "value": "abc"},
            {"domain": "www.douyin.com", "path": "/", "secure": False, "expires": 0, "name": "s_v_web_id", "value": "def"},
        ],
    )
    content = path.read_text(encoding="utf-8")
    lines = [line for line in content.splitlines() if line and not line.startswith("#")]
    fields = [line.split("\t") for line in lines]
    for row in fields:
        assert len(row) == 7
        # Netscape 规范：域名以 . 开头时 include_sub 必须为 TRUE，否则 FALSE
        assert (row[0].startswith(".")) == (row[1] == "TRUE")

    loaded = ck.load_netscape(path)
    assert loaded["ttwid"] == "abc"
    assert loaded["s_v_web_id"] == "def"


def test_cookie_header(tmp_path: Path):
    path = tmp_path / "c.txt"
    ck.write_netscape(path, [{"domain": ".x.com", "name": "a", "value": "1"}])
    assert ck.cookie_header(path) == "a=1"
