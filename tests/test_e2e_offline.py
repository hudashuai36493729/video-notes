"""离线端到端：真实视频 + 真实 ffmpeg/OCR，ASR 与 LLM 用桩替代。

目的：在没有 API Key 的环境下验证「下载缓存 → 抽帧 → OCR → 分块合并 → 渲染」整条链路。
需要本地已缓存 B站视频（运行过 vn probe / vn note 即可），否则跳过。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_notes.config import ROOT, Settings
from video_notes.models import Segment, Stage, Transcript
from video_notes.notes import pipeline as pipeline_module
from video_notes.notes.pipeline import Pipeline
from video_notes.storage.cache import CacheManager
from video_notes.storage.db import Database

VIDEO_ID = "BV1GJ411x7h7"
CACHED_VIDEO = ROOT / "cache" / "bilibili" / VIDEO_ID / "video.mp4"

pytestmark = pytest.mark.skipif(
    not CACHED_VIDEO.exists(),
    reason=f"缺少缓存视频 {CACHED_VIDEO}，先运行 vn probe 再测",
)


class StubAsr:
    name = "stub-asr"

    def transcribe(self, audio_path: Path, duration: float, on_progress=None) -> Transcript:
        texts = [
            "今天我们讲三个步骤：第一步安装 Python 3.12",
            "第二步创建虚拟环境，执行 python -m venv .venv",
            "第三步安装依赖，注意不要用系统 Python",
            "最后运行 doctor 检查环境是否完整",
        ]
        step = max(duration / len(texts), 1.0)
        segments = [
            Segment(start=i * step, end=(i + 1) * step, text=text) for i, text in enumerate(texts)
        ]
        if on_progress:
            on_progress(1.0, "stub done")
        return Transcript(duration=duration, segments=segments, source="stub-asr")


class StubLLM:
    model = "stub-model"

    def __init__(self, settings):
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost = 0.0

    def json_chat(self, system: str, user: str, max_tokens: int = 3000, temperature: float = 0.3):
        self.input_tokens += 500
        self.output_tokens += 200
        if "已提炼的小节" in user:
            return {
                "title": "环境搭建三步走",
                "one_liner": "十分钟搭好 Python 学习环境",
                "audience": "零基础新手",
                "prerequisites": ["会用命令行"],
                "action_items": ["装好 Python 3.12", "建一个 venv"],
                "quiz": [{"q": "为什么要用虚拟环境？", "a": "隔离项目依赖", "hint": "避免污染全局"}],
                "mindmap": "mindmap\n  root((环境搭建))\n    安装\n      3.12\n    虚拟环境\n      venv",
                "glossary": [{"term": "venv", "meaning": "Python 自带的虚拟环境工具"}],
            }
        return {
            "sections": [
                {
                    "heading": "安装与建环境",
                    "start": 0,
                    "end": 60,
                    "points": ["用 Python 3.12", "创建 venv 隔离依赖"],
                    "quotes": ["不要用系统 Python"],
                    "formulas": [],
                    "code": ["python -m venv .venv"],
                }
            ],
            "glossary": [{"term": "venv", "meaning": "虚拟环境"}],
            "figure_candidates": [{"ts": 15.0, "caption": "安装步骤"}],
        }


@pytest.fixture()
def pipeline(tmp_path: Path, monkeypatch) -> Pipeline:
    settings = Settings()
    settings.cache_dir = tmp_path / "cache"
    settings.output_dir = tmp_path / "output"
    settings.data_dir = tmp_path / "data"
    settings.logs_dir = tmp_path / "logs"
    settings.cookies_dir = tmp_path / "cookies"
    settings.input_dir = tmp_path / "input"
    settings.ensure_dirs()

    # 隔离缓存：只复用真实视频文件与元数据，避免污染真实 cache（转写/抽帧结果）
    workdir = settings.cache_dir / "bilibili" / VIDEO_ID
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        workdir.joinpath("video.mp4").hardlink_to(CACHED_VIDEO)
    except (OSError, AttributeError):
        workdir.joinpath("video.mp4").write_bytes(CACHED_VIDEO.read_bytes())
    meta_src = CACHED_VIDEO.parent / "meta.json"
    if meta_src.exists():
        workdir.joinpath("meta.json").write_text(meta_src.read_text(encoding="utf-8"), encoding="utf-8")

    db = Database(tmp_path / "data" / "test.db")
    monkeypatch.setattr(pipeline_module, "build_asr", lambda settings, ffmpeg: StubAsr())
    monkeypatch.setattr(pipeline_module, "LLMClient", StubLLM)
    return Pipeline(settings, db, CacheManager(settings))


def test_full_pipeline_offline(pipeline: Pipeline, tmp_path: Path):
    stages: list[Stage] = []
    url = f"https://www.bilibili.com/video/{VIDEO_ID}"
    outcome = pipeline.run(url, emit=lambda stage, p, m: stages.append(stage))

    assert outcome.md_path.exists()
    text = outcome.md_path.read_text(encoding="utf-8")
    assert "环境搭建三步走" in text
    assert "安装与建环境" in text
    assert "<details>" in text
    assert "```mermaid" in text
    assert outcome.doc.outline
    assert outcome.doc.quiz
    assert Stage.KEYFRAMES in stages and Stage.RENDERING in stages
    # 至少应有 1 张截图被复制进 assets
    assets = list((tmp_path / "output" / "bilibili" / "assets" / VIDEO_ID).glob("*.jpg"))
    assert assets, "没有复制任何关键帧"
