"""B站官方 API 下载器：免登录可拿 480P，带 Cookie 可取 1080P 与字幕。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from ..errors import ErrorCode, VNError
from ..media.ffmpeg import FFmpeg
from ..models import DownloadResult, Platform, Transcript, VideoMeta
from . import cookies as cookie_utils
from .normalize import ResolvedURL

API = "https://api.bilibili.com"


class BilibiliDownloader:
    def __init__(self, settings: Settings, ffmpeg: FFmpeg):
        self.settings = settings
        self.ffmpeg = ffmpeg

    # ------------------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.settings.user_agent,
            "Referer": "https://www.bilibili.com/",
            "Origin": "https://www.bilibili.com",
        }

    def _cookie_jar(self) -> dict[str, str]:
        path = self.settings.cookies_dir / "bilibili.txt"
        return cookie_utils.load_netscape(path)

    def _api(self, client: httpx.Client, path: str, params: dict[str, Any]) -> dict[str, Any]:
        resp = client.get(f"{API}{path}", params=params)
        if resp.status_code != 200:
            raise VNError(ErrorCode.E_RESOLVE, f"B站接口 {path} 返回 HTTP {resp.status_code}")
        payload = resp.json()
        code = payload.get("code")
        if code != 0:
            message = payload.get("message") or ""
            if code == -101:
                raise VNError(ErrorCode.E_AUTH_EXPIRED, f"B站需要登录或登录态已失效：{message}（code={code}）")
            if code in (-403, -10403):
                raise VNError(ErrorCode.E_AUTH_REQUIRED, f"B站拒绝访问：{message}（code={code}）")
            if code in (-404, -400):
                raise VNError(ErrorCode.E_RESOLVE, f"B站接口错误：{message}（code={code}）")
            raise VNError(ErrorCode.E_RESOLVE, f"B站接口错误：{message}（code={code}）")
        return payload.get("data") or {}

    # ------------------------------------------------------------------
    def fetch(self, resolved: ResolvedURL, workdir: Path, timeout: int = 900) -> DownloadResult:
        workdir.mkdir(parents=True, exist_ok=True)
        with httpx.Client(
            headers=self._headers(),
            cookies=self._cookie_jar(),
            timeout=httpx.Timeout(60.0, connect=20.0),
            follow_redirects=True,
        ) as client:
            view = self._view(client, resolved)
            meta = self._meta(view, resolved)
            cid = self._pick_cid(view, resolved.page)
            play = self._playurl(client, view, cid)
            video_path = self._download_streams(client, play, workdir)
            subtitle = self._subtitle(client, view, cid, meta.duration)
        return DownloadResult(meta=meta, video_path=video_path, subtitle=subtitle)

    # ------------------------------------------------------------------
    def _view(self, client: httpx.Client, resolved: ResolvedURL) -> dict[str, Any]:
        if resolved.video_id.lower().startswith("av"):
            params = {"aid": resolved.video_id[2:]}
        else:
            params = {"bvid": resolved.video_id}
        return self._api(client, "/x/web-interface/view", params)

    def _meta(self, view: dict[str, Any], resolved: ResolvedURL) -> VideoMeta:
        return VideoMeta(
            platform=Platform.BILIBILI,
            video_id=str(view.get("bvid") or resolved.video_id),
            url=f"https://www.bilibili.com/video/{view.get('bvid') or resolved.video_id}",
            title=str(view.get("title") or "")[:200],
            author=str((view.get("owner") or {}).get("name") or "")[:100],
            duration=float(view.get("duration") or 0),
            published_at=_ts(view.get("pubdate")),
            description=str(view.get("desc") or "")[:2000],
        )

    def _pick_cid(self, view: dict[str, Any], page: int) -> int:
        pages = view.get("pages") or []
        if pages:
            index = min(max(page, 1), len(pages)) - 1
            return int(pages[index].get("cid"))
        return int(view.get("cid") or 0)

    # ------------------------------------------------------------------
    def _playurl(self, client: httpx.Client, view: dict[str, Any], cid: int) -> dict[str, Any]:
        params = {
            "bvid": view.get("bvid"),
            "cid": cid,
            "fnval": 16,
            "fnver": 0,
            "fourk": 1,
            "qn": 80,
        }
        return self._api(client, "/x/player/playurl", params)

    def _download_streams(self, client: httpx.Client, play: dict[str, Any], workdir: Path) -> Path:
        dash = play.get("dash") or {}
        videos = dash.get("video") or []
        audios = dash.get("audio") or []
        out = workdir / "video.mp4"
        if videos:
            chosen = _pick_video(videos)
            video_file = workdir / "video.m4s"
            self._download(client, _url_of(chosen), video_file)
            audio_path: Path | None = None
            if audios:
                audio_file = workdir / "audio.m4s"
                self._download(client, _url_of(max(audios, key=lambda a: a.get("bandwidth") or 0)), audio_file)
                audio_path = audio_file
            self.ffmpeg.mux(video_file, audio_path, out)
            return out
        durl = play.get("durl") or []
        if durl:
            first = workdir / "video.m4s"
            self._download(client, _url_of(durl[0]), first)
            self.ffmpeg.mux(first, None, out)
            return out
        raise VNError(ErrorCode.E_DOWNLOAD, "B站 playurl 未返回可用的视频流（可能需要登录）", "运行 vn login bilibili 后重试。")

    def _download(self, client: httpx.Client, url: str, target: Path) -> Path:
        if not url:
            raise VNError(ErrorCode.E_DOWNLOAD, "B站返回了空的视频地址")
        try:
            with client.stream("GET", url, headers={"Referer": "https://www.bilibili.com/"}) as resp:
                if resp.status_code != 200:
                    raise VNError(ErrorCode.E_DOWNLOAD, f"下载视频流失败：HTTP {resp.status_code}")
                with target.open("wb") as fh:
                    for chunk in resp.iter_bytes(1024 * 256):
                        fh.write(chunk)
        except httpx.HTTPError as exc:
            raise VNError(ErrorCode.E_DOWNLOAD, f"下载视频流失败：{exc}", cause=exc) from exc
        if target.stat().st_size == 0:
            raise VNError(ErrorCode.E_DOWNLOAD, "下载到的视频流为空")
        return target

    # ------------------------------------------------------------------
    def _subtitle(self, client: httpx.Client, view: dict[str, Any], cid: int, duration: float) -> Transcript | None:
        try:
            data = self._api(client, "/x/player/v2", {"aid": view.get("aid"), "cid": cid})
        except VNError:
            return None
        subtitles = ((data.get("subtitle") or {}).get("subtitles")) or []
        if not subtitles:
            return None
        preferred = sorted(
            subtitles,
            key=lambda s: 0 if str(s.get("lan", "")).startswith(("zh", "ai-zh")) else 1,
        )[0]
        url = str(preferred.get("subtitle_url") or "")
        if not url:
            return None
        if url.startswith("//"):
            url = "https:" + url
        try:
            resp = client.get(url, headers=self._headers())
            resp.raise_for_status()
            from ..asr.subtitle import parse_bilibili_subtitle

            return parse_bilibili_subtitle(resp.text, duration)
        except Exception:
            return None


def _pick_video(videos: list[dict[str, Any]]) -> dict[str, Any]:
    """优先 720P，其次不超过 1080P 的最高清晰度，最后退回最低清晰度。"""
    with_id = [(int(v.get("id") or 0), v) for v in videos]
    for wanted in (64, 74, 32, 16):
        for vid, item in with_id:
            if vid == wanted:
                return item
    below = [(vid, item) for vid, item in with_id if vid <= 80]
    if below:
        return max(below, key=lambda pair: pair[0])[1]
    return min(with_id, key=lambda pair: pair[0])[1]


def _url_of(item: dict[str, Any]) -> str:
    for key in ("baseUrl", "base_url", "url"):
        value = item.get(key)
        if value:
            return str(value)
    backups = item.get("backupUrl") or item.get("backup_url") or []
    return str(backups[0]) if backups else ""


def _ts(value: Any) -> str:
    try:
        from datetime import datetime

        return datetime.fromtimestamp(int(value)).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""
