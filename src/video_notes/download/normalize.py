"""URL 归一化：从分享文案里提取链接、解析短链、识别平台与视频 ID。"""
from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

from ..config import Settings
from ..errors import ErrorCode, VNError
from ..models import Platform

URL_RE = re.compile(r"https?://[^\s\u4e00-\u9fff\"'<>，。！？、]+")

SHORT_HOSTS = {"v.douyin.com", "xhslink.com", "b23.tv", "bili2233.cn"}

BILI_BV_RE = re.compile(r"(BV[0-9A-Za-z]{10})")
BILI_AV_RE = re.compile(r"av(\d+)", re.IGNORECASE)
BILI_CV_RE = re.compile(r"cv(\d+)", re.IGNORECASE)
XHS_ID_RE = re.compile(r"/(?:explore|discovery/item)/([0-9a-f]{24})")
DOUYIN_ID_RE = re.compile(r"/(?:video|note)/(\d{15,25})")
DOUYIN_MODAL_RE = re.compile(r"[?&]modal_id=(\d{15,25})")


@dataclass
class ResolvedURL:
    platform: Platform
    video_id: str
    url: str
    page: int = 1
    kind: str = "video"  # video | article


def extract_first_url(text: str) -> str:
    text = (text or "").strip()
    match = URL_RE.search(text)
    if match:
        return match.group(0).rstrip(".,;)")
    if text.startswith("http"):
        return text.split()[0]
    raise VNError(ErrorCode.E_UNSUPPORTED_URL, f"没有在文本中找到链接：{text[:120]}")


def detect_platform(url: str) -> Platform:
    host = _host(url)
    if "bilibili.com" in host or "b23.tv" in host or "bili2233" in host:
        return Platform.BILIBILI
    if "xiaohongshu.com" in host or "xhslink.com" in host:
        return Platform.XHS
    if "douyin.com" in host or "iesdouyin.com" in host:
        return Platform.DOUYIN
    raise VNError(
        ErrorCode.E_UNSUPPORTED_URL,
        f"暂不支持该站点：{host or url}",
        "目前支持 B站 / 小红书 / 抖音。",
    )


def _host(url: str) -> str:
    match = re.match(r"https?://([^/]+)", url)
    return (match.group(1) if match else "").lower()


def resolve_short_url(url: str, settings: Settings) -> str:
    host = _host(url)
    if host not in SHORT_HOSTS and not any(h in host for h in SHORT_HOSTS):
        return url
    headers = {"User-Agent": settings.user_agent}
    try:
        with httpx.Client(follow_redirects=True, timeout=20, headers=headers) as client:
            resp = client.get(url)
            final = str(resp.url)
            if final and final != url:
                return final
    except httpx.HTTPError:
        pass
    return url


def normalize(raw: str, settings: Settings) -> ResolvedURL:
    url = extract_first_url(raw)
    platform = detect_platform(url)
    url = resolve_short_url(url, settings)
    platform = detect_platform(url)
    page = 1
    if platform is Platform.BILIBILI:
        match = re.search(r"[?&]p=(\d+)", url)
        if match:
            page = int(match.group(1))
        if _is_bili_article(url):
            video_id = _bili_article_id(url)
            if not video_id:
                raise VNError(ErrorCode.E_RESOLVE, f"无法从链接中解析专栏 ID：{url}")
            return ResolvedURL(platform=platform, video_id=video_id, url=url, page=page, kind="article")
        video_id = _bili_id(url)
        if not video_id:
            raise VNError(ErrorCode.E_RESOLVE, f"无法从链接中解析 BV 号：{url}")
    elif platform is Platform.XHS:
        match = XHS_ID_RE.search(url)
        if not match:
            raise VNError(ErrorCode.E_RESOLVE, f"无法解析小红书笔记 ID：{url}")
        video_id = match.group(1)
    else:
        match = DOUYIN_ID_RE.search(url) or DOUYIN_MODAL_RE.search(url)
        if not match:
            raise VNError(ErrorCode.E_RESOLVE, f"无法解析抖音视频 ID：{url}", "请从 App 重新复制分享链接。")
        video_id = match.group(1)
    return ResolvedURL(platform=platform, video_id=video_id, url=url, page=page)


def _bili_id(url: str) -> str:
    match = BILI_BV_RE.search(url)
    if match:
        return match.group(1)
    match = BILI_AV_RE.search(url)
    if match:
        return f"av{match.group(1)}"
    return ""


def _is_bili_article(url: str) -> bool:
    return "/read/" in url or BILI_CV_RE.search(url) is not None


def _bili_article_id(url: str) -> str:
    match = BILI_CV_RE.search(url)
    return f"cv{match.group(1)}" if match else ""
