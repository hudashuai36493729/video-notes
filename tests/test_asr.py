from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from video_notes.asr import siliconflow as sf
from video_notes.asr.siliconflow import SiliconFlowASR
from video_notes.config import Settings
from video_notes.errors import VNError


class FakeFFmpeg:
    ffmpeg = "ffmpeg"

    def cut_audio(self, wav: Path, start: float, duration: float, out: Path) -> Path:
        out.write_bytes(b"RIFF" + str(start).encode())
        return out


@pytest.fixture()
def settings() -> Settings:
    s = Settings()
    s.siliconflow_api_key = "test-key"
    s.asr_concurrency = 1
    return s


def test_transcribe_merges_windows(settings: Settings, tmp_path: Path, monkeypatch):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(sf, "detect_silences", lambda *a, **k: [])
    monkeypatch.setattr(sf, "plan_windows", lambda *a, **k: [(0.0, 30.0), (30.0, 60.0)])
    responses = iter(["第一段", "第二段"])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": next(responses)})

    with respx.mock(assert_all_called=True) as mock:
        mock.post("https://api.siliconflow.cn/v1/audio/transcriptions").mock(side_effect=handler)
        backend = SiliconFlowASR(settings, FakeFFmpeg())  # type: ignore[arg-type]
        progress: list[float] = []
        transcript = backend.transcribe(audio, duration=60, on_progress=lambda p, m: progress.append(p))

    assert len(transcript.segments) == 2
    assert transcript.segments[0].start == 0.0
    assert transcript.segments[1].text == "第二段"
    assert transcript.source == "siliconflow/FunAudioLLM/SenseVoiceSmall"
    assert progress and progress[-1] == 1.0


def test_transcribe_empty_raises(settings: Settings, tmp_path: Path, monkeypatch):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(sf, "detect_silences", lambda *a, **k: [])
    monkeypatch.setattr(sf, "plan_windows", lambda *a, **k: [(0.0, 10.0)])
    with respx.mock() as mock:
        mock.post("https://api.siliconflow.cn/v1/audio/transcriptions").mock(
            return_value=httpx.Response(200, json={"text": "   "})
        )
        backend = SiliconFlowASR(settings, FakeFFmpeg())  # type: ignore[arg-type]
        with pytest.raises(VNError) as exc:
            backend.transcribe(audio, duration=10)
    assert exc.value.code.value == "E_ASR"


def test_missing_key_raises(tmp_path: Path):
    settings = Settings()
    settings.siliconflow_api_key = ""
    backend = SiliconFlowASR(settings, FakeFFmpeg())  # type: ignore[arg-type]
    with pytest.raises(VNError) as exc:
        backend.transcribe(tmp_path / "a.wav", duration=10)
    assert exc.value.code.value == "E_CONFIG"


def test_401_raises_config_error(settings: Settings, tmp_path: Path, monkeypatch):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(sf, "detect_silences", lambda *a, **k: [])
    monkeypatch.setattr(sf, "plan_windows", lambda *a, **k: [(0.0, 10.0)])
    with respx.mock() as mock:
        mock.post("https://api.siliconflow.cn/v1/audio/transcriptions").mock(
            return_value=httpx.Response(401, json={"message": "bad key"})
        )
        backend = SiliconFlowASR(settings, FakeFFmpeg())  # type: ignore[arg-type]
        with pytest.raises(VNError) as exc:
            backend.transcribe(audio, duration=10)
    assert exc.value.code.value == "E_CONFIG"
