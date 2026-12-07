"""画面文字识别（RapidOCR / onnxruntime，本地 CPU）。"""
from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class OcrEngine:
    def __init__(self) -> None:
        self._engine = None
        self._failed = False

    def available(self) -> bool:
        return not self._failed

    def _ensure(self):
        if self._engine is not None or self._failed:
            return self._engine
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
        except Exception as exc:  # pragma: no cover - 取决于本机依赖
            self._failed = True
            logger.warning("RapidOCR 不可用，跳过画面文字识别：%s", exc)
        return self._engine

    def _run(self, image_path: Path) -> list[str]:
        engine = self._ensure()
        if engine is None:
            return []
        try:
            result = engine(str(image_path))
        except Exception as exc:  # pragma: no cover
            logger.warning("OCR 失败 %s: %s", image_path.name, exc)
            return []
        items = result[0] if isinstance(result, tuple) else result
        lines: list[str] = []
        if not items:
            return lines
        for item in items:
            try:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    text = str(item[1]).strip()
                else:
                    text = str(getattr(item, "txt", "")).strip()
            except Exception:
                continue
            if text:
                lines.append(text)
        return _merge_lines(lines)

    def read(self, image_path: Path) -> str:
        """整帧 OCR；竖屏视频额外识别底部字幕带。"""
        lines = self._run(image_path)
        try:
            from PIL import Image

            with Image.open(image_path) as img:
                width, height = img.size
            if height > width * 1.2:
                band = _crop_bottom(image_path, ratio=0.22)
                if band is not None:
                    extra = self._run(band)
                    try:
                        band.unlink(missing_ok=True)
                    except OSError:
                        pass
                    for line in extra:
                        if line not in lines:
                            lines.append(line)
        except Exception:
            pass
        return "\n".join(lines)


def _crop_bottom(image_path: Path, ratio: float = 0.22) -> Path | None:
    try:
        from PIL import Image

        with Image.open(image_path) as img:
            width, height = img.size
            top = int(height * (1 - ratio))
            crop = img.crop((0, top, width, height))
            out = image_path.with_name(image_path.stem + "_band.jpg")
            crop.save(out, quality=85)
            return out
    except Exception:
        return None


def _merge_lines(lines: list[str]) -> list[str]:
    merged: list[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if merged and (line in merged[-1] or merged[-1] in line):
            if len(line) > len(merged[-1]):
                merged[-1] = line
            continue
        merged.append(line)
    return merged


_ENGINE: OcrEngine | None = None


def get_ocr() -> OcrEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = OcrEngine()
    return _ENGINE
