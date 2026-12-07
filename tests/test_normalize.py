from __future__ import annotations

import importlib

import pytest

from video_notes.config import Settings
from video_notes.errors import VNError
from video_notes.models import Platform

mod = importlib.import_module("video_notes.download.normalize")


@pytest.fixture()
def settings() -> Settings:
    return Settings()


def test_extract_url_from_share_text():
    text = "7.89 复制打开抖音，看看【某某的作品】https://v.douyin.com/iRNBho6u/ 复制此链接"
    assert mod.extract_first_url(text) == "https://v.douyin.com/iRNBho6u/"


def test_detect_platform():
    assert mod.detect_platform("https://www.bilibili.com/video/BV1xx411c7mD") is Platform.BILIBILI
    assert mod.detect_platform("https://b23.tv/abc") is Platform.BILIBILI
    assert mod.detect_platform("https://www.xiaohongshu.com/explore/6411cf99000000001300b6d9") is Platform.XHS
    assert mod.detect_platform("https://v.douyin.com/iRNBho6u/") is Platform.DOUYIN


def test_normalize_bilibili_page(settings, monkeypatch):
    monkeypatch.setattr(mod, "resolve_short_url", lambda url, s: url)
    resolved = mod.normalize("https://www.bilibili.com/video/BV1xx411c7mD?p=2&spm_id_from=333", settings)
    assert resolved.platform is Platform.BILIBILI
    assert resolved.video_id == "BV1xx411c7mD"
    assert resolved.page == 2


def test_normalize_bilibili_av(settings, monkeypatch):
    monkeypatch.setattr(mod, "resolve_short_url", lambda url, s: url)
    resolved = mod.normalize("https://www.bilibili.com/video/av170001", settings)
    assert resolved.video_id == "av170001"


def test_normalize_xhs(settings, monkeypatch):
    monkeypatch.setattr(mod, "resolve_short_url", lambda url, s: url)
    resolved = mod.normalize(
        "https://www.xiaohongshu.com/discovery/item/674051740000000007027a15?xsec_token=ABC",
        settings,
    )
    assert resolved.platform is Platform.XHS
    assert resolved.video_id == "674051740000000007027a15"


def test_normalize_douyin_modal(settings, monkeypatch):
    monkeypatch.setattr(mod, "resolve_short_url", lambda url, s: url)
    resolved = mod.normalize("https://www.douyin.com/user/x?modal_id=6961737553342991651", settings)
    assert resolved.platform is Platform.DOUYIN
    assert resolved.video_id == "6961737553342991651"


def test_unsupported_site(settings):
    with pytest.raises(VNError) as exc:
        mod.normalize("https://www.youtube.com/watch?v=abc", settings)
    assert exc.value.code.value == "E_UNSUPPORTED_URL"
