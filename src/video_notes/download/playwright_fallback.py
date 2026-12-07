"""Playwright 兜底：登录态导出与页面内视频流抓取。

用于 yt-dlp 失败的场景（抖音风控 / 小红书强登录）。
登录态保存在 data/browser_<platform> 持久化 profile，
导出为 cookies/<platform>.txt 供 yt-dlp 复用。
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import ErrorCode, VNError
from ..models import DownloadResult, Platform, VideoMeta
from . import cookies as cookie_utils

LOGIN_URLS = {
    Platform.DOUYIN: "https://www.douyin.com/",
    Platform.XHS: "https://www.xiaohongshu.com/",
    Platform.BILIBILI: "https://passport.bilibili.com/login",
}

PLATFORM_HINTS = {
    Platform.DOUYIN: ("douyin", "bytecdn", "douyinvod"),
    Platform.XHS: ("xhscdn", "sns-video", "xiaohongshu"),
    Platform.BILIBILI: ("bilivideo", "bilibili"),
}


class BrowserSession:
    def __init__(self, settings: Settings):
        self.settings = settings

    # ------------------------------------------------------------------
    def _launch(self, playwright: Any, platform: Platform, headless: bool = False):
        profile = self.settings.browser_profiles[platform]
        profile.mkdir(parents=True, exist_ok=True)
        kwargs = dict(
            user_data_dir=str(profile),
            headless=headless,
            no_viewport=True,
            args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
        )
        try:
            return playwright.chromium.launch_persistent_context(channel="msedge", **kwargs)
        except Exception as exc:
            raise VNError(
                ErrorCode.E_DOWNLOAD,
                f"无法启动 Edge 浏览器：{exc}",
                "确认已安装 Edge；或执行 python -m playwright install chromium 后重试。",
                cause=exc,
            ) from exc

    # ------------------------------------------------------------------
    def login(self, platform: Platform, wait_seconds: int = 300) -> Path:
        from playwright.sync_api import sync_playwright

        url = LOGIN_URLS.get(platform)
        if not url:
            raise VNError(ErrorCode.E_UNSUPPORTED_URL, f"不支持的平台：{platform}")
        with sync_playwright() as p:
            context = self._launch(p, platform, headless=False)
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            print(f"\n已打开 {url}")
            print("请在弹出的浏览器里完成登录（扫码 / 账号密码），登录成功后再回到这里按回车。")
            try:
                input("登录完成后按回车导出 Cookie…")
            except EOFError:
                time.sleep(min(wait_seconds, 10))
            cookies = context.cookies()
            path = cookie_utils.write_netscape(self.settings.cookie_file(platform.value), cookies)
            context.close()
        if not path.exists() or path.stat().st_size < 50:
            raise VNError(ErrorCode.E_AUTH_REQUIRED, "未导出到任何 Cookie，登录可能未完成")
        return path

    # ------------------------------------------------------------------
    def fetch_video(self, url: str, workdir: Path, platform: Platform, timeout: int = 45) -> DownloadResult:
        from playwright.sync_api import sync_playwright

        workdir.mkdir(parents=True, exist_ok=True)
        captured: list[str] = []
        hints = PLATFORM_HINTS.get(platform, ())

        with sync_playwright() as p:
            context = self._launch(p, platform, headless=False)
            page = context.pages[0] if context.pages else context.new_page()

            def on_response(response: Any) -> None:
                try:
                    content_type = (response.headers or {}).get("content-type", "")
                except Exception:
                    content_type = ""
                target = response.url or ""
                if target in captured:
                    return
                if "video/" in content_type or ".mp4" in target:
                    captured.append(target)

            page.on("response", on_response)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            except Exception as exc:
                context.close()
                raise VNError(ErrorCode.E_DOWNLOAD, f"页面打开失败：{exc}", cause=exc) from exc

            page.wait_for_timeout(2500)
            try:
                page.evaluate("() => { const v = document.querySelector('video'); if (v) { v.muted = true; v.play(); } }")
            except Exception:
                pass

            deadline = time.time() + timeout
            chosen = ""
            while time.time() < deadline and not chosen:
                page.wait_for_timeout(1000)
                for candidate in captured:
                    if any(hint in candidate for hint in hints) or candidate.endswith(".mp4"):
                        chosen = candidate
                        break
                if chosen:
                    break
                try:
                    current = page.evaluate(
                        "() => { const v = document.querySelector('video'); return v ? (v.currentSrc || v.src || '') : ''; }"
                    )
                except Exception:
                    current = ""
                if isinstance(current, str) and current.startswith("http"):
                    chosen = current

            if not chosen:
                chosen = self._scan_page_source(page, hints)

            title = ""
            try:
                title = page.title().split(" - ")[0][:120]
            except Exception:
                title = ""

            if not chosen:
                context.close()
                raise VNError(
                    ErrorCode.E_DOWNLOAD,
                    f"{platform.value} 页面未捕获到视频流（可能触发了风控）",
                    "尝试：vn login " + platform.value + " 后重试；或把视频下载后放进 input\\ 目录（vn note <文件路径>）。",
                )

            try:
                response = context.request.get(chosen, headers={"Referer": page.url}, timeout=180_000)
                body = response.body()
            except Exception as exc:
                context.close()
                raise VNError(ErrorCode.E_DOWNLOAD, f"下载视频流失败：{exc}", cause=exc) from exc

            target = workdir / "source.mp4"
            target.write_bytes(body)
            if target.stat().st_size < 100 * 1024:
                target.unlink(missing_ok=True)
                context.close()
                raise VNError(ErrorCode.E_DOWNLOAD, "捕获到的视频流过小，可能不是正片")

            # 顺手刷新一次 cookie，延长登录态寿命
            try:
                cookie_utils.write_netscape(self.settings.cookie_file(platform.value), context.cookies())
            except Exception:
                pass
            context.close()

        meta = VideoMeta(
            platform=platform,
            video_id=_id_from_url(url),
            url=url,
            title=title,
            author="",
            duration=0.0,
        )
        return DownloadResult(meta=meta, video_path=target)

    # ------------------------------------------------------------------
    def _scan_page_source(self, page: Any, hints: tuple[str, ...]) -> str:
        try:
            content = page.content()
        except Exception:
            return ""
        content = content.replace("\\u002F", "/").replace("\\/", "/")
        candidates = re.findall(r"https?://[^\"'\s\\]+?\.mp4[^\"'\s\\]*", content)
        for candidate in candidates:
            if any(hint in candidate for hint in hints) or True:
                return candidate
        return ""


def _id_from_url(url: str) -> str:
    match = re.search(r"/(?:video|note|explore|discovery/item)/([0-9A-Za-z]+)", url)
    return match.group(1) if match else url[-12:]
