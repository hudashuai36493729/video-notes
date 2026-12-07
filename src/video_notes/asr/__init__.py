from ..config import Settings
from ..media.ffmpeg import FFmpeg
from .base import AsrBackend
from .siliconflow import SiliconFlowASR


def build_asr(settings: Settings, ffmpeg: FFmpeg) -> AsrBackend:
    """当前只实现云端 SenseVoice；保留工厂以便日后接本地 whisper。"""
    return SiliconFlowASR(settings, ffmpeg)


__all__ = ["AsrBackend", "build_asr", "SiliconFlowASR"]
