"""DeepSeek（OpenAI 兼容）调用封装。"""
from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any

from ..config import Settings
from ..errors import ErrorCode, VNError

logger = logging.getLogger(__name__)

# 粗略计价（元 / 百万 tokens），仅用于展示估算成本
PRICE_INPUT = 3.0
PRICE_OUTPUT = 6.0


class LLMClient:
    def __init__(self, settings: Settings):
        if not settings.deepseek_api_key:
            raise VNError(ErrorCode.E_CONFIG, "未配置 DEEPSEEK_API_KEY", "在 .env 中填写 DeepSeek API Key 后重试。")
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise VNError(ErrorCode.E_CONFIG, "缺少 openai 依赖，请重新安装项目依赖", cause=exc) from exc
        self.settings = settings
        self.model = settings.deepseek_model
        self.client = OpenAI(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            timeout=180.0,
            max_retries=2,
        )
        self.input_tokens = 0
        self.output_tokens = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    @property
    def cost(self) -> float:
        return self.input_tokens / 1_000_000 * PRICE_INPUT + self.output_tokens / 1_000_000 * PRICE_OUTPUT

    def json_chat(self, system: str, user: str, max_tokens: int = 3000, temperature: float = 0.3) -> dict[str, Any]:
        last_error: Exception | None = None
        use_response_format = True
        for attempt in range(3):
            try:
                kwargs: dict[str, Any] = dict(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                if use_response_format:
                    kwargs["response_format"] = {"type": "json_object"}
                try:
                    response = self.client.chat.completions.create(**kwargs)
                except Exception as exc:
                    text = str(exc).lower()
                    if use_response_format and ("response_format" in text or "not supported" in text):
                        use_response_format = False
                        continue
                    raise
                usage = getattr(response, "usage", None)
                if usage:
                    with self._lock:
                        self.input_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
                        self.output_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
                content = (response.choices[0].message.content or "").strip()
                return _parse_json(content)
            except VNError:
                raise
            except Exception as exc:  # 网络/额度/格式
                last_error = exc
                logger.warning("LLM 调用失败（第 %s 次）：%s", attempt + 1, exc)
                if _is_fatal(exc):
                    break
        raise VNError(ErrorCode.E_LLM, f"模型调用失败：{last_error}", cause=last_error if isinstance(last_error, Exception) else None)


def _is_fatal(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(key in text for key in ("401", "invalid api key", "insufficient", "余额", "402"))


def _parse_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            raise VNError(ErrorCode.E_LLM, f"模型返回不是 JSON：{content[:200]}")
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise VNError(ErrorCode.E_LLM, f"模型返回 JSON 解析失败：{content[:200]}", cause=exc) from exc
    if not isinstance(data, dict):
        raise VNError(ErrorCode.E_LLM, "模型返回的 JSON 顶层不是对象")
    return data
