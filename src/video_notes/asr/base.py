"""ASR 后端接口与公共类型。"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Protocol

from ..models import Transcript

ProgressFn = Callable[[float, str], None]


class AsrBackend(Protocol):
    name: str

    def transcribe(
        self,
        audio_path: Path,
        duration: float,
        on_progress: ProgressFn | None = None,
    ) -> Transcript:
        ...
