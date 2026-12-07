"""全局配置：读取 .env、config.yaml 与内置默认值。

优先级：环境变量 > config.yaml > 内置默认值。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

# src/video_notes/config.py -> parents[2] == 项目根目录
ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    # 路径
    root: Path = ROOT
    cache_dir: Path = ROOT / "cache"
    output_dir: Path = ROOT / "output"
    data_dir: Path = ROOT / "data"
    logs_dir: Path = ROOT / "logs"
    cookies_dir: Path = ROOT / "cookies"
    input_dir: Path = ROOT / "input"
    tools_dir: Path = ROOT / "tools"

    # 二进制
    ffmpeg: str = ""
    ffprobe: str = ""

    # 笔记模型
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"

    # 语音转写
    siliconflow_api_key: str = ""
    siliconflow_base_url: str = "https://api.siliconflow.cn/v1"
    asr_model: str = "FunAudioLLM/SenseVoiceSmall"
    asr_concurrency: int = 3
    asr_window_sec: int = 45
    asr_timeout_sec: int = 180

    # 处理上限
    max_duration: int = 3 * 3600
    max_bytes: int = 1024 * 1024 * 1024
    max_frames: int = 40
    frame_interval_sec: int = 8
    scene_threshold: float = 0.3
    enable_ocr: bool = True
    cache_limit_gb: float = 5.0

    # 分块
    chunk_chars: int = 6000
    chunk_overlap: int = 500
    max_input_tokens: int = 120_000

    # 服务
    host: str = "127.0.0.1"
    port: int = 8765

    # 杂项
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    request_timeout: float = 60.0

    # 运行时派生字段
    browser_profiles: dict[str, Path] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # 允许直接 Settings() 使用默认值（测试/脚本），路径与二进制会就地解析
        self._finalize()

    # ------------------------------------------------------------------
    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        env_file = env_file or ROOT / ".env"
        if env_file.exists():
            try:
                from dotenv import load_dotenv

                load_dotenv(env_file, override=False)
            except Exception:  # python-dotenv 缺失时静默降级
                pass

        s = cls()
        s._apply_env()
        s._apply_yaml(ROOT / "config.yaml")
        s._finalize()
        return s

    def _apply_env(self) -> None:
        self.deepseek_api_key = _env("DEEPSEEK_API_KEY", self.deepseek_api_key)
        self.deepseek_base_url = _env("DEEPSEEK_BASE_URL", self.deepseek_base_url)
        self.deepseek_model = _env("DEEPSEEK_MODEL", self.deepseek_model)
        self.siliconflow_api_key = _env("SILICONFLOW_API_KEY", self.siliconflow_api_key)
        self.siliconflow_base_url = _env("SILICONFLOW_BASE_URL", self.siliconflow_base_url)
        self.asr_model = _env("ASR_MODEL", self.asr_model)
        self.ffmpeg = _env("FFMPEG_PATH", self.ffmpeg)
        self.ffprobe = _env("FFPROBE_PATH", self.ffprobe)
        self.host = _env("VN_HOST", self.host)
        self.port = _env_int("VN_PORT", self.port)
        self.max_duration = _env_int("VN_MAX_DURATION", self.max_duration)
        self.max_frames = _env_int("VN_MAX_FRAMES", self.max_frames)
        self.enable_ocr = _env_bool("VN_ENABLE_OCR", self.enable_ocr)
        self.asr_concurrency = _env_int("VN_ASR_CONCURRENCY", self.asr_concurrency)

    def _apply_yaml(self, path: Path) -> None:
        if not path.exists():
            return
        try:
            import yaml
        except Exception:
            return
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception:
            return
        known = {f.name for f in fields(self)}
        for key, value in raw.items():
            attr = str(key).lower()
            if attr not in known or value is None:
                continue
            current = getattr(self, attr)
            if isinstance(current, bool):
                setattr(self, attr, bool(value))
            elif isinstance(current, int) and not isinstance(value, bool):
                try:
                    setattr(self, attr, int(value))
                except (TypeError, ValueError):
                    pass
            elif isinstance(current, float):
                try:
                    setattr(self, attr, float(value))
                except (TypeError, ValueError):
                    pass
            elif isinstance(current, Path):
                setattr(self, attr, Path(str(value)))
            else:
                setattr(self, attr, value)

    def _finalize(self) -> None:
        for attr in ("cache_dir", "output_dir", "data_dir", "logs_dir", "cookies_dir", "input_dir", "tools_dir"):
            path = Path(getattr(self, attr))
            if not path.is_absolute():
                path = ROOT / path
            setattr(self, attr, path)

        if not self.ffmpeg:
            self.ffmpeg = self._find_binary("ffmpeg")
        if not self.ffprobe:
            self.ffprobe = self._find_binary("ffprobe")
        for platform in ("bilibili", "xhs", "douyin"):
            self.browser_profiles[platform] = self.data_dir / f"browser_{platform}"

    def _find_binary(self, name: str) -> str:
        direct = self.tools_dir / "ffmpeg" / "bin" / f"{name}.exe"
        if direct.exists():
            return str(direct)
        for candidate in self.tools_dir.glob(f"**/{name}.exe"):
            return str(candidate)
        for candidate in self.tools_dir.glob(f"**/bin/{name}.exe"):
            return str(candidate)
        # 交给系统 PATH
        import shutil

        found = shutil.which(name)
        return found or name

    # ------------------------------------------------------------------
    def ensure_dirs(self) -> None:
        for path in (
            self.cache_dir,
            self.output_dir,
            self.data_dir,
            self.logs_dir,
            self.cookies_dir,
            self.input_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def cookie_file(self, platform: str) -> Path:
        return self.cookies_dir / f"{platform}.txt"

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if "key" in f.name or "token" in f.name:
                value = "***" if value else ""
            data[f.name] = str(value) if isinstance(value, Path) else value
        return data


_SETTINGS: Settings | None = None


def get_settings(reload: bool = False) -> Settings:
    global _SETTINGS
    if _SETTINGS is None or reload:
        _SETTINGS = Settings.load()
    return _SETTINGS
