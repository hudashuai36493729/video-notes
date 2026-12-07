"""硅基流动 SenseVoice 云端转写（OpenAI 兼容 /audio/transcriptions）。"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

from ..config import Settings
from ..errors import ErrorCode, VNError
from ..media.ffmpeg import FFmpeg
from ..models import Segment, Transcript
from .base import ProgressFn
from .window import detect_silences, plan_windows


class SiliconFlowASR:
    name = "siliconflow/SenseVoiceSmall"

    def __init__(self, settings: Settings, ffmpeg: FFmpeg):
        self.settings = settings
        self.ffmpeg = ffmpeg
        self.name = f"siliconflow/{settings.asr_model}"

    # ------------------------------------------------------------------
    def _post(self, client: httpx.Client, chunk: Path) -> str:
        url = f"{self.settings.siliconflow_base_url.rstrip('/')}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self.settings.siliconflow_api_key}"}
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                with chunk.open("rb") as fh:
                    resp = client.post(
                        url,
                        headers=headers,
                        data={"model": self.settings.asr_model},
                        files={"file": (chunk.name, fh, "audio/wav")},
                    )
                if resp.status_code == 200:
                    payload = resp.json()
                    return str(payload.get("text") or "").strip()
                if resp.status_code == 401:
                    raise VNError(ErrorCode.E_CONFIG, "硅基流动鉴权失败（401），请检查 SILICONFLOW_API_KEY")
                if resp.status_code == 429 or resp.status_code >= 500:
                    last_error = VNError(
                        ErrorCode.E_RATE_LIMIT if resp.status_code == 429 else ErrorCode.E_ASR,
                        f"ASR 接口返回 {resp.status_code}",
                    )
                    time.sleep(2 * (attempt + 1))
                    continue
                raise VNError(ErrorCode.E_ASR, f"ASR 接口返回 {resp.status_code}: {resp.text[:300]}")
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                time.sleep(2 * (attempt + 1))
        raise VNError(ErrorCode.E_ASR, f"ASR 请求失败：{last_error}", cause=last_error if isinstance(last_error, Exception) else None)

    # ------------------------------------------------------------------
    def transcribe(
        self,
        audio_path: Path,
        duration: float,
        on_progress: ProgressFn | None = None,
    ) -> Transcript:
        if not self.settings.siliconflow_api_key:
            raise VNError(ErrorCode.E_CONFIG, "未配置 SILICONFLOW_API_KEY", "在 .env 中填写硅基流动 API Key。")
        if duration <= 0:
            raise VNError(ErrorCode.E_ASR, "音频时长为 0，无法转写")

        chunks_dir = audio_path.parent / "asr_chunks"
        chunks_dir.mkdir(parents=True, exist_ok=True)
        for old in chunks_dir.glob("*.wav"):
            old.unlink(missing_ok=True)

        silences = detect_silences(self.ffmpeg.ffmpeg, audio_path)
        windows = plan_windows(duration, silences, target_sec=self.settings.asr_window_sec)
        if not windows:
            windows = [(0.0, duration)]

        jobs: list[tuple[int, float, float, Path]] = []
        for idx, (start, end) in enumerate(windows):
            chunk = chunks_dir / f"w{idx:03d}.wav"
            try:
                self.ffmpeg.cut_audio(audio_path, start, end - start, chunk)
            except VNError:
                # 切分失败就整段重试一次
                chunk = audio_path
            jobs.append((idx, start, end, chunk))

        segments: list[Segment | None] = [None] * len(jobs)
        total = len(jobs)
        done = 0
        failures: list[Exception] = []
        timeout = httpx.Timeout(self.settings.asr_timeout_sec, connect=20.0)
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            with ThreadPoolExecutor(max_workers=max(1, self.settings.asr_concurrency)) as pool:
                future_map = {pool.submit(self._post, client, chunk): (idx, start, end) for idx, start, end, chunk in jobs}
                for future in as_completed(future_map):
                    idx, start, end = future_map[future]
                    try:
                        text = future.result()
                    except VNError as exc:
                        if exc.code in (ErrorCode.E_CONFIG, ErrorCode.E_AUTH_REQUIRED):
                            raise
                        failures.append(exc)
                        text = ""
                    except Exception as exc:  # 单段失败不拖垮整条视频
                        failures.append(exc)
                        text = ""
                    if text:
                        segments[idx] = Segment(start=start, end=end, text=text)
                    done += 1
                    if on_progress:
                        on_progress(done / total, f"转写 {done}/{total} 段")

        final = [seg for seg in segments if seg is not None and seg.text.strip()]
        if not final:
            cause = failures[0] if failures else None
            raise VNError(
                ErrorCode.E_ASR,
                "没有识别出任何语音内容" if not failures else f"全部 {total} 段转写失败",
                "该视频可能没有配音（纯音乐/纯画面），可尝试手动确认；或稍后重试。",
                cause=cause if isinstance(cause, Exception) else None,
            )
        if failures and len(failures) * 2 >= total:
            raise VNError(
                ErrorCode.E_ASR,
                f"{len(failures)}/{total} 段转写失败，结果不可靠",
                "检查网络与限流后重试；或调低 VN_ASR_CONCURRENCY。",
                cause=failures[0],
            )
        return Transcript(duration=duration, segments=final, source=self.name, language="zh")
