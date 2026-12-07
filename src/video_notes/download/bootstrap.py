"""游客 Cookie 引导：访问平台首页，拿一份"新鲜 cookies"给 yt-dlp 用。

抖音/小红书风控要求请求方带上首页下发的 Cookie（ttwid / s_v_web_id / a1 等），
但这类 Cookie 不需要登录。这里每次下载前自动刷新一份，不覆盖用户手动导出的登录态。
"""
from __future__ import annotations

import logging
from pathlib import Path

import httpx

from ..config import Settings
from ..models import Platform
from . import cookies as cookie_utils

logger = logging.getLogger(__name__)

HOME = {
    Platform.DOUYIN: "https://www.douyin.com/",
    Platform.XHS: "https://www.xiaohongshu.com/explore",
    Platform.BILIBILI: "https://www.bilibili.com/",
}


def bootstrap(settings: Settings, platform: Platform) -> Path | None:
    url = HOME.get(platform)
    if not url:
        return None
    target = settings.data_dir / "bootstrap" / f"{platform.value}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    headers = {
        "User-Agent": settings.user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    try:
        with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
            response = client.get(url)
            response.raise_for_status()
            jar = list(client.cookies.jar)
    except httpx.HTTPError as exc:
        logger.warning("获取游客 Cookie 失败（%s）：%s", platform.value, exc)
        return None
    if not jar:
        logger.warning("首页没有下发任何 Cookie（%s）", platform.value)
        return None
    payload = []
    for cookie in jar:
        if not cookie.value:
            continue
        payload.append(
            {
                "domain": cookie.domain or f".{platform.value}.com",
                "path": cookie.path or "/",
                "secure": bool(cookie.secure),
                "expires": int(cookie.expires) if cookie.expires else 0,
                "name": cookie.name,
                "value": cookie.value,
            }
        )
    if platform is Platform.DOUYIN:
        # 抖音 web 详情接口要求存在 s_v_web_id；首页未下发时补一个占位值
        names = {item["name"] for item in payload}
        if "s_v_web_id" not in names:
            payload.append(
                {
                    "domain": ".douyin.com",
                    "path": "/",
                    "secure": True,
                    "expires": 0,
                    "name": "s_v_web_id",
                    "value": "verify_lkq0z1l0_6x9p2h7c_8Y7m6T5k_9m2J",
                }
            )
    cookie_utils.write_netscape(target, payload)
    logger.info("已刷新游客 Cookie：%s（%s 条）", target, len(payload))
    return target
