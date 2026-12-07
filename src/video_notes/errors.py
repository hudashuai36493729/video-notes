"""统一错误码与异常。"""
from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    E_CONFIG = "E_CONFIG"
    E_UNSUPPORTED_URL = "E_UNSUPPORTED_URL"
    E_UNSUPPORTED_NOTE_TYPE = "E_UNSUPPORTED_NOTE_TYPE"
    E_RESOLVE = "E_RESOLVE"
    E_AUTH_REQUIRED = "E_AUTH_REQUIRED"
    E_AUTH_EXPIRED = "E_AUTH_EXPIRED"
    E_GEO_BLOCK = "E_GEO_BLOCK"
    E_RATE_LIMIT = "E_RATE_LIMIT"
    E_DOWNLOAD = "E_DOWNLOAD"
    E_FFMPEG = "E_FFMPEG"
    E_ASR = "E_ASR"
    E_LLM = "E_LLM"
    E_RENDER = "E_RENDER"
    E_DISK = "E_DISK"
    E_TOO_LONG = "E_TOO_LONG"
    E_CANCELLED = "E_CANCELLED"
    E_INTERNAL = "E_INTERNAL"


HINTS: dict[ErrorCode, str] = {
    ErrorCode.E_CONFIG: "检查 .env 中的 DEEPSEEK_API_KEY / SILICONFLOW_API_KEY 是否填写。",
    ErrorCode.E_UNSUPPORTED_URL: "只支持 bilibili.com / b23.tv、xiaohongshu.com / xhslink.com、douyin.com / v.douyin.com 链接。",
    ErrorCode.E_UNSUPPORTED_NOTE_TYPE: "小红书图文笔记暂不支持，请使用视频笔记链接。",
    ErrorCode.E_RESOLVE: "链接解析失败，请确认视频公开可见，或重新从 App 复制新鲜分享链接。",
    ErrorCode.E_AUTH_REQUIRED: "该内容需要登录，请先运行：vn login <platform>",
    ErrorCode.E_AUTH_EXPIRED: "登录态已过期，请重新运行：vn login <platform>",
    ErrorCode.E_GEO_BLOCK: "该视频存在地区或版权限制，无法解析。",
    ErrorCode.E_RATE_LIMIT: "触发平台/接口限流，稍后重试或降低并发。",
    ErrorCode.E_DOWNLOAD: "下载失败，可重跑（支持断点续传），或手动把视频放进 input\\ 目录。",
    ErrorCode.E_FFMPEG: "ffmpeg 处理失败，运行 vn doctor 检查二进制是否可用。",
    ErrorCode.E_ASR: "语音转写失败，检查 SILICONFLOW_API_KEY 与网络。",
    ErrorCode.E_LLM: "笔记生成失败，检查 DEEPSEEK_API_KEY / 余额 / 网络。",
    ErrorCode.E_RENDER: "笔记渲染失败，查看 logs/app.log。",
    ErrorCode.E_DISK: "磁盘空间不足，请清理 cache\\ 目录后重试。",
    ErrorCode.E_TOO_LONG: "视频超出处理上限（默认 3 小时 / 1GB）。",
    ErrorCode.E_CANCELLED: "任务已取消。",
    ErrorCode.E_INTERNAL: "内部错误，详见 logs/app.log。",
}


class VNError(Exception):
    """带错误码的业务异常。"""

    def __init__(self, code: ErrorCode, message: str = "", hint: str | None = None, *, cause: Exception | None = None):
        self.code = code
        self.message = message or code.value
        self.hint = hint if hint is not None else HINTS.get(code, "")
        self.cause = cause
        super().__init__(f"[{code.value}] {self.message}")

    def to_dict(self) -> dict[str, str]:
        return {"error_code": self.code.value, "message": self.message, "hint": self.hint}


def classify_error(exc: Exception) -> VNError:
    """把第三方异常映射成带错误码的 VNError。"""
    if isinstance(exc, VNError):
        return exc
    text = f"{type(exc).__name__}: {exc}".lower()
    if "login required" in text or "sign in" in text or "fresh cookies" in text or "cookies are needed" in text:
        return VNError(ErrorCode.E_AUTH_EXPIRED, str(exc), cause=exc)
    if "429" in text or "too many requests" in text or "rate limit" in text:
        return VNError(ErrorCode.E_RATE_LIMIT, str(exc), cause=exc)
    if "403" in text or "forbidden" in text:
        return VNError(ErrorCode.E_AUTH_REQUIRED, str(exc), cause=exc)
    if "timeout" in text or "timed out" in text:
        return VNError(ErrorCode.E_DOWNLOAD, str(exc), cause=exc)
    return VNError(ErrorCode.E_INTERNAL, str(exc), cause=exc)
