"""Cookie 读写：Netscape cookies.txt 与 Playwright cookie 的互转。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

HEADER = "# Netscape HTTP Cookie File\n# 由 video-notes 生成，请勿分享\n"


def load_netscape(path: Path) -> dict[str, str]:
    """读取 cookies.txt，返回 name->value（忽略 domain 差异，够 yt-dlp 之外的简单请求用）。"""
    cookies: dict[str, str] = {}
    if not path.exists():
        return cookies
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_") :]
        parts = line.split("\t")
        if len(parts) >= 7:
            cookies[parts[5]] = parts[6]
    return cookies


def cookie_header(path: Path) -> str:
    return "; ".join(f"{k}={v}" for k, v in load_netscape(path).items())


def write_netscape(path: Path, cookies: Iterable[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [HEADER]
    for cookie in cookies:
        raw_domain = str(cookie.get("domain") or "")
        if not raw_domain:
            continue
        include_sub = raw_domain.startswith(".")
        domain = raw_domain.lstrip(".")
        line_domain = f".{domain}" if include_sub else domain
        http_only = bool(cookie.get("httpOnly"))
        prefix = "#HttpOnly_" if http_only else ""
        expires = cookie.get("expires")
        if isinstance(expires, (int, float)) and expires > 0:
            expiry = str(int(expires))
        else:
            expiry = "0"
        lines.append(
            "\t".join(
                [
                    f"{prefix}{line_domain}",
                    "TRUE" if include_sub else "FALSE",
                    str(cookie.get("path") or "/"),
                    "TRUE" if cookie.get("secure") else "FALSE",
                    expiry,
                    str(cookie.get("name") or ""),
                    str(cookie.get("value") or ""),
                ]
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def has_cookie(path: Path, name: str) -> bool:
    return name in load_netscape(path)
