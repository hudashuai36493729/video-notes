from __future__ import annotations

from types import SimpleNamespace

import pytest

from video_notes.config import Settings
from video_notes.errors import VNError
from video_notes.notes.llm import LLMClient

# 注意：openai>=3 使用 httpx2，respx 只能拦截 httpx，
# 所以这里在 SDK 方法层打桩，验证的是调用参数、解析与计费逻辑。


def make_settings() -> Settings:
    settings = Settings()
    settings.deepseek_api_key = "test-key"
    settings.deepseek_base_url = "https://api.deepseek.com"
    settings.deepseek_model = "deepseek-chat"
    return settings


def completion(content: str, prompt_tokens: int = 100, completion_tokens: int = 20):
    return SimpleNamespace(
        choices=[SimpleNamespace(index=0, message=SimpleNamespace(role="assistant", content=content))],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


def test_json_chat_parses_and_accounts_tokens(monkeypatch):
    settings = make_settings()
    client = LLMClient(settings)
    captured: dict = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return completion('{"sections": []}', 120, 30)

    monkeypatch.setattr(client.client.chat.completions, "create", fake_create)
    data = client.json_chat("sys", "user", max_tokens=2048, temperature=0.2)
    assert data == {"sections": []}
    assert client.input_tokens == 120
    assert client.output_tokens == 30
    assert client.cost > 0
    assert captured["model"] == "deepseek-chat"
    assert captured["max_tokens"] == 2048
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["messages"][0]["content"] == "sys"


def test_response_format_rejected_falls_back(monkeypatch):
    settings = make_settings()
    client = LLMClient(settings)
    calls: list[dict] = []

    def fake_create(**kwargs):
        calls.append(kwargs)
        if "response_format" in kwargs:
            raise ValueError("response_format is not supported for this model")
        return completion('```json\n{"ok": true}\n```', 10, 5)

    monkeypatch.setattr(client.client.chat.completions, "create", fake_create)
    data = client.json_chat("sys", "user")
    assert data == {"ok": True}
    assert len(calls) == 2
    assert "response_format" not in calls[-1]


def test_invalid_key_raises(monkeypatch):
    settings = make_settings()
    client = LLMClient(settings)

    def fake_create(**kwargs):
        raise PermissionError("Error code: 401 - Authentication Fails, Your api key is invalid")

    monkeypatch.setattr(client.client.chat.completions, "create", fake_create)
    with pytest.raises(VNError) as exc:
        client.json_chat("sys", "user")
    assert exc.value.code.value == "E_LLM"


def test_missing_key_raises_config():
    settings = make_settings()
    settings.deepseek_api_key = ""
    with pytest.raises(VNError) as exc:
        LLMClient(settings)
    assert exc.value.code.value == "E_CONFIG"


def test_non_json_content_raises(monkeypatch):
    settings = make_settings()
    client = LLMClient(settings)
    monkeypatch.setattr(client.client.chat.completions, "create", lambda **kw: completion("抱歉，我无法完成"))
    with pytest.raises(VNError) as exc:
        client.json_chat("sys", "user")
    assert exc.value.code.value == "E_LLM"
