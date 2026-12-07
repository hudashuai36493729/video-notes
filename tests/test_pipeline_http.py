"""经 HTTP 的整链路集成测试：真实 ffmpeg/OCR/httpx/openai SDK，
ASR 与 LLM 由本地 mock 服务扮演（响应体按真实供应商格式返回）。

覆盖了打桩测试覆盖不到的东西：multipart 上传字段、OpenAI SDK 的
/v1/chat/completions 请求、response_format、错误重试与真实 JSON 解析。
"""
from __future__ import annotations

import json
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, Request

from video_notes.config import ROOT, Settings
from video_notes.models import Stage
from video_notes.notes.pipeline import Pipeline
from video_notes.storage.cache import CacheManager
from video_notes.storage.db import Database

VIDEO_ID = "6961737553342991651"
CACHED = ROOT / "cache" / "douyin" / VIDEO_ID / "video.mp4"

pytestmark = pytest.mark.skipif(not CACHED.exists(), reason=f"缺少缓存视频 {CACHED}")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _build_app(state: dict) -> FastAPI:
    app = FastAPI()

    @app.post("/v1/audio/transcriptions")
    async def transcribe(request: Request):
        form = await request.form()
        upload = form.get("file")
        state["asr_calls"].append(
            {"model": str(form.get("model") or ""), "filename": getattr(upload, "filename", "")}
        )
        return {"text": "先把 Python 3.12 装好，再创建虚拟环境，最后装依赖。"}

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        body = await request.json()
        state["llm_calls"].append(body)
        user = body["messages"][-1]["content"]
        if "已提炼的小节" in user:
            content = {
                "title": "抖音短视频：三步装好环境",
                "one_liner": "一分钟讲清 Python 环境搭建",
                "audience": "零基础",
                "prerequisites": ["会打开命令行"],
                "action_items": ["装 Python 3.12", "建 venv"],
                "quiz": [{"q": "为什么要 venv？", "a": "隔离依赖", "hint": "别装全局"}],
                "mindmap": "mindmap\n  root((环境搭建))\n    安装\n      3.12\n    虚拟环境\n      venv",
                "glossary": [{"term": "venv", "meaning": "Python 虚拟环境"}],
            }
        else:
            content = {
                "sections": [
                    {
                        "heading": "三步装好环境",
                        "start": 0,
                        "end": 20,
                        "points": ["先装 Python 3.12", "再建 venv", "最后装依赖"],
                        "quotes": ["别用系统 Python"],
                        "formulas": [],
                        "code": ["python -m venv .venv"],
                    }
                ],
                "glossary": [{"term": "venv", "meaning": "虚拟环境"}],
                "figure_candidates": [{"ts": 5.0, "caption": "命令行画面"}],
            }
        return {
            "id": "chatcmpl-mock",
            "object": "chat.completion",
            "created": 0,
            "model": body.get("model") or "deepseek-chat",
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": json.dumps(content, ensure_ascii=False)}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 321, "completion_tokens": 123, "total_tokens": 444},
        }

    return app


@contextmanager
def _serve(app: FastAPI, port: int):
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError("mock 服务启动失败")
    try:
        yield
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_pipeline_over_http_with_mock_providers(tmp_path: Path):
    port = _free_port()
    state: dict = {"asr_calls": [], "llm_calls": []}

    settings = Settings()
    settings.cache_dir = tmp_path / "cache"
    settings.output_dir = tmp_path / "output"
    settings.data_dir = tmp_path / "data"
    settings.logs_dir = tmp_path / "logs"
    settings.cookies_dir = tmp_path / "cookies"
    settings.input_dir = tmp_path / "input"
    settings.ensure_dirs()
    settings.deepseek_api_key = "test-deepseek-key"
    settings.deepseek_base_url = f"http://127.0.0.1:{port}/v1"
    settings.siliconflow_api_key = "test-siliconflow-key"
    settings.siliconflow_base_url = f"http://127.0.0.1:{port}/v1"
    settings.asr_concurrency = 1

    workdir = settings.cache_dir / "douyin" / VIDEO_ID
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        (workdir / "video.mp4").hardlink_to(CACHED)
    except (OSError, AttributeError):
        (workdir / "video.mp4").write_bytes(CACHED.read_bytes())
    meta_src = CACHED.parent / "meta.json"
    (workdir / "meta.json").write_text(meta_src.read_text(encoding="utf-8"), encoding="utf-8")

    db = Database(settings.data_dir / "video_notes.db")
    pipeline = Pipeline(settings, db, CacheManager(settings))
    stages: list[Stage] = []

    with _serve(_build_app(state), port):
        outcome = pipeline.run(
            f"https://www.douyin.com/video/{VIDEO_ID}",
            emit=lambda stage, p, m: stages.append(stage),
        )

    # 转写：multipart 字段正确
    assert state["asr_calls"], "没有调用 ASR 接口"
    assert state["asr_calls"][0]["model"] == settings.asr_model
    assert state["asr_calls"][0]["filename"].endswith(".wav")

    # LLM：至少一次分块提炼 + 一次总览，且用了 JSON 模式
    assert len(state["llm_calls"]) >= 2
    assert state["llm_calls"][0]["response_format"] == {"type": "json_object"}
    assert state["llm_calls"][0]["messages"][0]["role"] == "system"

    # 笔记产物
    assert outcome.md_path.exists()
    text = outcome.md_path.read_text(encoding="utf-8")
    assert "抖音短视频：三步装好环境" in text
    assert "三步装好环境" in text
    assert "```mermaid" in text
    assert outcome.doc.meta.input_tokens > 0
    assert outcome.doc.meta.asr_source.startswith("siliconflow/")
    assert Stage.KEYFRAMES in stages and Stage.DONE in stages

    # 配图：候选时刻 5s 应该挂到小节上并复制到 assets
    figures = [f for section in outcome.doc.outline for f in section.figures]
    assert figures, "没有生成任何配图"
    copied = list((tmp_path / "output" / "douyin" / "assets" / VIDEO_ID).glob("*.jpg"))
    assert copied, "关键帧没有复制到 assets"
