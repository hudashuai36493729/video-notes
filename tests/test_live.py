"""真实网络端到端测试（默认跳过）。

运行方式：
    $env:LIVE="1"; pytest -m live -s
需要 .env 中配置 DEEPSEEK_API_KEY 与 SILICONFLOW_API_KEY。
"""
from __future__ import annotations

import os

import pytest

from video_notes.config import get_settings
from video_notes.models import Stage
from video_notes.notes.pipeline import Pipeline
from video_notes.storage.cache import CacheManager
from video_notes.storage.db import Database

LIVE = os.environ.get("LIVE") == "1"

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not LIVE, reason="设置环境变量 LIVE=1 才运行真实网络测试"),
]


def _pipeline() -> Pipeline:
    settings = get_settings()
    settings.ensure_dirs()
    db = Database(settings.data_dir / "video_notes.db")
    return Pipeline(settings, db, CacheManager(settings))


@pytest.mark.parametrize("url", ["https://www.bilibili.com/video/BV1GJ411x7h7"])
def test_bilibili_end_to_end(url: str):
    settings = get_settings()
    if not settings.deepseek_api_key or not settings.siliconflow_api_key:
        pytest.skip("缺少 API Key")
    stages: list[Stage] = []
    outcome = _pipeline().run(url, force=True, emit=lambda stage, p, m: stages.append(stage))
    assert outcome.md_path.exists()
    assert outcome.doc.outline
    assert Stage.SUMMARIZING in stages
