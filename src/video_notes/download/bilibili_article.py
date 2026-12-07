"""B站专栏文章抓取（用于「文章链接 → 学习笔记/计划」场景）。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

import httpx
from lxml import html as lxml_html

from ..config import Settings
from ..errors import ErrorCode, VNError

ARTICLE_API = "https://api.bilibili.com/x/article/view"


@dataclass
class ArticleDoc:
    cv_id: str
    title: str
    author: str
    published_at: str
    summary: str
    content_text: str
    content_html: str


def fetch_article(cv_id: str, settings: Settings) -> ArticleDoc:
    """抓取 B站专栏文章，返回纯文本正文与元信息。cv_id 形如 cv123456 或纯数字。"""
    cv_id = str(cv_id).strip()
    numeric = cv_id[2:] if cv_id.lower().startswith("cv") else cv_id
    # 注意：带 Referer/Origin 会触发 B站风控 -352，只用 User-Agent 即可稳定通过
    headers = {"User-Agent": settings.user_agent}
    try:
        resp = httpx.get(
            ARTICLE_API,
            params={"id": numeric},
            headers=headers,
            timeout=settings.request_timeout,
        )
    except httpx.HTTPError as exc:
        raise VNError(ErrorCode.E_DOWNLOAD, f"抓取专栏失败：{exc}", cause=exc) from exc
    if resp.status_code != 200:
        raise VNError(ErrorCode.E_DOWNLOAD, f"专栏接口返回 HTTP {resp.status_code}")
    try:
        data = resp.json()
    except Exception as exc:
        raise VNError(ErrorCode.E_DOWNLOAD, "专栏接口返回非 JSON", cause=exc) from exc
    if data.get("code") != 0:
        raise VNError(ErrorCode.E_DOWNLOAD, f"专栏获取失败：{data.get('message') or data.get('code')}")
    info = data.get("data") or {}
    title = (info.get("title") or "").strip()
    content_html = info.get("content") or ""
    author = ((info.get("author") or {}).get("name") or "").strip()
    summary = (info.get("summary") or "").strip()
    published_at = ""
    ts = info.get("publish_time") or 0
    if ts:
        try:
            published_at = datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d")
        except (ValueError, OSError):
            published_at = ""
    content_text = _html_to_text(content_html)
    if not title:
        title = f"B站专栏 {cv_id}"
    return ArticleDoc(
        cv_id=cv_id,
        title=title,
        author=author,
        published_at=published_at,
        summary=summary,
        content_text=content_text,
        content_html=content_html,
    )


def _html_to_text(html: str) -> str:
    """把专栏正文 HTML 转成纯文本：按 <p> 段落提取，保留换行，丢弃图片/脚本。"""
    if not html:
        return ""
    try:
        doc = lxml_html.fromstring(html)
    except Exception:
        return re.sub(r"<[^>]+>", "", html)
    blocks: list[str] = []
    for p in doc.xpath("//p"):
        text = "".join(p.itertext()).strip()
        if text:
            blocks.append(text)
    if blocks:
        return "\n\n".join(blocks)
    return re.sub(r"<[^>]+>", "", html)
