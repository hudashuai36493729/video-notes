from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from video_notes.config import Settings
from video_notes.download.bilibili import BilibiliDownloader
from video_notes.download.normalize import ResolvedURL
from video_notes.errors import VNError
from video_notes.models import Platform

API = "https://api.bilibili.com"
VIEW_URL = f"{API}/x/web-interface/view"
PLAY_URL = f"{API}/x/player/playurl"
PLAYER_URL = f"{API}/x/player/v2"

VIEW_PAYLOAD = {
    "code": 0,
    "data": {
        "bvid": "BV1TEST00001",
        "aid": 123,
        "cid": 456,
        "title": "测试课程",
        "duration": 120,
        "pubdate": 1700000000,
        "desc": "课程简介",
        "owner": {"name": "某 UP"},
        "pages": [
            {"cid": 456, "page": 1, "part": "P1"},
            {"cid": 789, "page": 2, "part": "P2"},
        ],
    },
}

PLAY_PAYLOAD = {
    "code": 0,
    "data": {
        "dash": {
            "video": [
                {"id": 32, "baseUrl": "https://cdn.example/v32.m4s", "bandwidth": 100},
                {"id": 64, "baseUrl": "https://cdn.example/v64.m4s", "bandwidth": 300},
            ],
            "audio": [{"id": 30280, "baseUrl": "https://cdn.example/a.m4s", "bandwidth": 64}],
        }
    },
}


class FakeFFmpeg:
    def mux(self, video: Path, audio: Path | None, out: Path) -> Path:
        out.write_bytes(b"muxed-mp4")
        return out


@pytest.fixture()
def settings() -> Settings:
    return Settings()


def _resolved(page: int = 1) -> ResolvedURL:
    return ResolvedURL(platform=Platform.BILIBILI, video_id="BV1TEST00001", url="https://www.bilibili.com/video/BV1TEST00001", page=page)


def test_fetch_downloads_and_muxes(settings: Settings, tmp_path: Path):
    with respx.mock() as mock:
        mock.get(VIEW_URL).mock(return_value=httpx.Response(200, json=VIEW_PAYLOAD))
        mock.get(PLAY_URL).mock(return_value=httpx.Response(200, json=PLAY_PAYLOAD))
        mock.get(PLAYER_URL).mock(return_value=httpx.Response(200, json={"code": 0, "data": {"subtitle": {"subtitles": []}}}))
        mock.get("https://cdn.example/v64.m4s").mock(return_value=httpx.Response(200, content=b"video-bytes"))
        mock.get("https://cdn.example/a.m4s").mock(return_value=httpx.Response(200, content=b"audio-bytes"))
        downloader = BilibiliDownloader(settings, FakeFFmpeg())  # type: ignore[arg-type]
        result = downloader.fetch(_resolved(), tmp_path)

    assert result.video_path.exists()
    assert result.meta.video_id == "BV1TEST00001"
    assert result.meta.title == "测试课程"
    assert result.meta.duration == 120
    assert result.subtitle is None


def test_fetch_uses_page_cid(settings: Settings, tmp_path: Path):
    captured: dict[str, str] = {}

    def play_handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json=PLAY_PAYLOAD)

    with respx.mock() as mock:
        mock.get(VIEW_URL).mock(return_value=httpx.Response(200, json=VIEW_PAYLOAD))
        mock.get(PLAY_URL).mock(side_effect=play_handler)
        mock.get(PLAYER_URL).mock(return_value=httpx.Response(200, json={"code": 0, "data": {"subtitle": {"subtitles": []}}}))
        mock.get("https://cdn.example/v64.m4s").mock(return_value=httpx.Response(200, content=b"v"))
        mock.get("https://cdn.example/a.m4s").mock(return_value=httpx.Response(200, content=b"a"))
        BilibiliDownloader(settings, FakeFFmpeg()).fetch(_resolved(page=2), tmp_path)  # type: ignore[arg-type]
    assert captured.get("cid") == "789"


def test_fetch_parses_subtitle(settings: Settings, tmp_path: Path):
    subtitle_payload = {"body": [{"from": 0.0, "to": 2.0, "content": "第一句话"}]}
    with respx.mock() as mock:
        mock.get(VIEW_URL).mock(return_value=httpx.Response(200, json=VIEW_PAYLOAD))
        mock.get(PLAY_URL).mock(return_value=httpx.Response(200, json=PLAY_PAYLOAD))
        mock.get(PLAYER_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"subtitle": {"subtitles": [{"lan": "zh-CN", "subtitle_url": "//aisubtitle.example/s.json"}]}},
                },
            )
        )
        mock.get("https://aisubtitle.example/s.json").mock(return_value=httpx.Response(200, json=subtitle_payload))
        mock.get("https://cdn.example/v64.m4s").mock(return_value=httpx.Response(200, content=b"v"))
        mock.get("https://cdn.example/a.m4s").mock(return_value=httpx.Response(200, content=b"a"))
        result = BilibiliDownloader(settings, FakeFFmpeg()).fetch(_resolved(), tmp_path)  # type: ignore[arg-type]

    assert result.subtitle is not None
    assert result.subtitle.segments[0].text == "第一句话"
    assert result.subtitle.source == "bilibili-subtitle"


def test_auth_required_mapping(settings: Settings, tmp_path: Path):
    with respx.mock() as mock:
        mock.get(VIEW_URL).mock(return_value=httpx.Response(200, json={"code": -403, "message": "访问权限不足"}))
        with pytest.raises(VNError) as exc:
            BilibiliDownloader(settings, FakeFFmpeg()).fetch(_resolved(), tmp_path)  # type: ignore[arg-type]
    assert exc.value.code.value == "E_AUTH_REQUIRED"


def test_login_required_mapping(settings: Settings, tmp_path: Path):
    with respx.mock() as mock:
        mock.get(VIEW_URL).mock(return_value=httpx.Response(200, json={"code": -101, "message": "账号未登录"}))
        with pytest.raises(VNError) as exc:
            BilibiliDownloader(settings, FakeFFmpeg()).fetch(_resolved(), tmp_path)  # type: ignore[arg-type]
    assert exc.value.code.value == "E_AUTH_EXPIRED"


def test_video_id_not_found(settings: Settings, tmp_path: Path):
    with respx.mock() as mock:
        mock.get(VIEW_URL).mock(return_value=httpx.Response(200, json={"code": -404, "message": "啥都木有"}))
        with pytest.raises(VNError) as exc:
            BilibiliDownloader(settings, FakeFFmpeg()).fetch(_resolved(), tmp_path)  # type: ignore[arg-type]
    assert exc.value.code.value == "E_RESOLVE"
