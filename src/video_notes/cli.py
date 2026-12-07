"""命令行入口：note / login / serve / doctor / list。"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .config import ROOT, Settings, get_settings
from .errors import ErrorCode, VNError
from .models import Platform, Stage
from .storage.cache import CacheManager
from .storage.db import Database

STAGE_LABEL = {
    Stage.QUEUED: "排队",
    Stage.RESOLVING: "解析",
    Stage.DOWNLOADING: "下载",
    Stage.TRANSCRIBING: "转写",
    Stage.KEYFRAMES: "抽帧",
    Stage.OCR: "OCR",
    Stage.SUMMARIZING: "提炼",
    Stage.RENDERING: "成文",
    Stage.DONE: "完成",
    Stage.FAILED: "失败",
}


def _ensure_utf8() -> None:
    """Windows 控制台默认 GBK，强制 UTF-8 输出，避免中文/emoji 编码报错。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def _setup_logging(settings: Settings, verbose: bool = False) -> None:
    settings.logs_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(settings.logs_dir / "app.log", encoding="utf-8")]
    if verbose:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def _services(settings: Settings) -> tuple[Database, CacheManager]:
    settings.ensure_dirs()
    db = Database(settings.data_dir / "video_notes.db")
    cache = CacheManager(settings)
    return db, cache


# ----------------------------------------------------------------------
def cmd_note(args: argparse.Namespace) -> int:
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    db, cache = _services(settings)

    from .notes.pipeline import Pipeline

    pipeline = Pipeline(settings, db, cache)
    state = {"stage": None, "pct": -100}

    def emit(stage: Stage, progress: float, message: str) -> None:
        if args.quiet:
            return
        pct = int(progress * 100)
        if stage != state["stage"] or pct - state["pct"] >= 10:
            state["stage"] = stage
            state["pct"] = pct
            print(f"[{pct:3d}%] {STAGE_LABEL.get(stage, stage.value)} · {message}", flush=True)

    outcome = pipeline.run(
        args.url,
        force=args.force,
        ocr=False if args.no_ocr else None,
        emit=emit,
    )
    cache.evict()
    if args.quiet:
        print(outcome.md_path)
        return 0
    print()
    print(f"✅ 笔记已生成：{outcome.md_path}")
    print(f"   标题：{outcome.doc.title}")
    print(f"   小节：{len(outcome.doc.outline)} 个 · 截图：{sum(len(s.figures) for s in outcome.doc.outline)} 张 · 自测题：{len(outcome.doc.quiz)} 道")
    print(f"   转写来源：{outcome.doc.meta.asr_source} · 成本约 ¥{outcome.doc.meta.cost}")
    if outcome.reused:
        print("   （命中已有笔记，加 --force 可重新生成）")
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    settings.ensure_dirs()
    platform = Platform(args.platform)
    from .download.playwright_fallback import BrowserSession

    path = BrowserSession(settings).login(platform)
    print(f"✅ 已导出 Cookie：{path}（{path.stat().st_size} 字节）")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    settings.ensure_dirs()
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover
        raise VNError(ErrorCode.E_CONFIG, "缺少 uvicorn，请重新安装依赖", cause=exc) from exc
    host = args.host or settings.host
    port = args.port or settings.port
    print(f"🌐 打开浏览器访问：http://{host}:{port}")
    if getattr(args, "open", False):
        import threading
        import webbrowser

        url = f"http://{host}:{port}"
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run("video_notes.web.app:app", host=host, port=port, log_level="info")
    return 0


def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def _write_env_file(path: Path, values: dict[str, str]) -> None:
    template = ROOT / ".env.example"
    lines = (
        template.read_text(encoding="utf-8").splitlines()
        if template.exists()
        else ["DEEPSEEK_API_KEY=", "SILICONFLOW_API_KEY="]
    )
    seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.partition("=")[0].strip()
            if key in values:
                out.append(f"{key}={values[key]}")
                seen.add(key)
                continue
        out.append(line)
    for key, value in values.items():
        if key not in seen:
            out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def _prompt_secret(label: str, has_value: bool) -> str:
    import getpass

    prompt = f"{label}{'（回车保留当前值）' if has_value else ''}："
    try:
        return getpass.getpass(prompt).strip()
    except (EOFError, OSError):
        try:
            return input(prompt).strip()
        except EOFError:
            return ""


def _validate_key(label: str, base_url: str, key: str) -> tuple[bool, str]:
    import httpx

    try:
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            resp = client.get(
                f"{base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {key}"},
            )
    except httpx.HTTPError as exc:
        return False, f"网络错误：{exc}"
    if resp.status_code == 200:
        return True, "有效"
    if resp.status_code in (401, 403):
        return False, f"鉴权失败（HTTP {resp.status_code}），Key 可能填错"
    return True, f"接口返回 HTTP {resp.status_code}（未能确认，但请求已送达）"


def cmd_setup(args: argparse.Namespace) -> int:
    """交互式写入 .env 并校验 Key。"""
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    env_path = ROOT / ".env"
    values = _load_env_file(env_path)
    values.setdefault("DEEPSEEK_API_KEY", "")
    values.setdefault("SILICONFLOW_API_KEY", "")

    print("配置 API Key（直接回车可跳过/保留当前值）")
    print("-" * 60)
    print("① DeepSeek：https://platform.deepseek.com/ → API keys → 创建")
    print("② 硅基流动：https://siliconflow.cn/ → 注册 → 实名认证 → API 密钥")
    print("   （SenseVoiceSmall 当前免费，但未实名会调用失败）")
    print("-" * 60)

    for env_key, label in (
        ("DEEPSEEK_API_KEY", "DeepSeek API Key"),
        ("SILICONFLOW_API_KEY", "硅基流动 API Key"),
    ):
        current = values.get(env_key, "")
        entered = _prompt_secret(label, bool(current))
        if entered:
            values[env_key] = entered
        elif not current:
            print(f"  ⚠️  {label} 未填写，对应功能不可用")

    _write_env_file(env_path, values)
    print(f"\n已写入：{env_path}")

    checks = []
    if values.get("DEEPSEEK_API_KEY"):
        checks.append(("DeepSeek", *_validate_key("DeepSeek", settings.deepseek_base_url, values["DEEPSEEK_API_KEY"])))
    if values.get("SILICONFLOW_API_KEY"):
        checks.append(
            ("硅基流动", *_validate_key("硅基流动", settings.siliconflow_base_url, values["SILICONFLOW_API_KEY"]))
        )
    if checks:
        print("\n校验结果：")
        for name, ok, detail in checks:
            print(f"  {'✅' if ok else '❌'} {name}：{detail}")
    print("\n下一步：vn doctor 体检，然后 vn note <视频链接> 生成第一条笔记。")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    db, _ = _services(settings)
    notes = db.list_notes(limit=args.limit)
    if not notes:
        print("还没有任何笔记。用法：vn note <视频链接>")
        return 0
    print(f"{'ID':<13}{'平台':<10}{'标题':<40}{'时长':<10}{'路径'}")
    for note in notes:
        title = (note.get("title") or "")[:36]
        duration = int(note.get("duration") or 0)
        print(
            f"{note['id']:<13}{note.get('platform', ''):<10}{title:<40}"
            f"{duration // 60:>3}分{duration % 60:02d}秒  {note.get('md_path', '')}"
        )
    return 0


def _find_note_record(db: Database, token: str) -> dict[str, Any] | None:
    record = db.get_note(token)
    if record:
        return record
    path = Path(token)
    if path.suffix.lower() in (".md", ".json") and path.exists():
        key = str(path.resolve()).lower()
        for note in db.list_notes(limit=500):
            md = note.get("md_path") or ""
            if md and str(Path(md).resolve()).lower() == key:
                return note
    return None


def cmd_export(args: argparse.Namespace) -> int:
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    db, _ = _services(settings)
    record = _find_note_record(db, args.note)
    if not record:
        raise VNError(
            ErrorCode.E_RENDER,
            f"找不到笔记：{args.note}",
            "先用 vn list 查看笔记 ID，或传入已生成笔记的 .md 路径。",
        )
    from .export import export_note

    out = Path(args.out) if args.out else None
    paths = export_note(record, settings, fmt=args.format, out=out, force=args.force)
    for path in paths:
        size_kb = path.stat().st_size / 1024
        print(f"✅ {path}  ({size_kb:.0f} KB)")
    return 0


def cmd_probe(args: argparse.Namespace) -> int:
    """下载探针：只做解析+下载，不转写不生成笔记。"""
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    db, cache = _services(settings)
    from .download.router import DownloaderRouter
    from .media.ffmpeg import FFmpeg

    router = DownloaderRouter(settings, FFmpeg(settings), cache)
    failures = 0
    for url in args.urls:
        started = time.time()
        try:
            result = router.fetch(url, force=args.force)
            elapsed = time.time() - started
            size_mb = result.video_path.stat().st_size / 1024**2
            print(f"✅ {result.meta.platform.value:<9} {result.meta.video_id:<16} "
                  f"{size_mb:8.1f}MB  {result.meta.duration:7.0f}s  {elapsed:5.1f}s  "
                  f"字幕={'有' if result.subtitle else '无'}  {result.meta.title[:36]}")
        except VNError as exc:
            failures += 1
            print(f"❌ {url[:60]} → {exc.code.value}: {exc.message[:120]}")
            if exc.hint:
                print(f"   💡 {exc.hint}")
    return 1 if failures else 0


# ----------------------------------------------------------------------
def _check_ffmpeg(settings: Settings) -> tuple[bool, str]:
    exe = settings.ffmpeg
    if not exe:
        return False, "未找到 ffmpeg"
    try:
        proc = subprocess.run([exe, "-version"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"无法执行：{exc}"
    if proc.returncode != 0:
        return False, "ffmpeg 返回非 0"
    first = (proc.stdout or b"").decode("utf-8", "ignore").splitlines()
    return True, first[0] if first else exe


def _check_network(url: str, headers: dict[str, str] | None = None, expect_auth: bool = False) -> tuple[bool, str]:
    import httpx

    try:
        with httpx.Client(timeout=10, follow_redirects=True) as client:
            resp = client.get(url, headers=headers or {})
    except httpx.HTTPError as exc:
        return False, str(exc)[:80]
    if expect_auth:
        if resp.status_code == 200:
            return True, "鉴权通过（HTTP 200）"
        if resp.status_code in (401, 403):
            return False, f"Key 无效或已过期（HTTP {resp.status_code}）"
    return True, f"HTTP {resp.status_code}"


def _check_edge() -> tuple[bool, str]:
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in candidates:
        if path.exists():
            return True, str(path)
    return False, "未找到 Edge（Playwright 兜底不可用）"


def cmd_doctor(args: argparse.Namespace) -> int:
    settings = get_settings()
    _setup_logging(settings, args.verbose)
    settings.ensure_dirs()
    checks: list[tuple[str, bool, str]] = []

    py_ok = sys.version_info >= (3, 10)
    checks.append(("Python", py_ok, sys.version.split()[0]))

    ok, detail = _check_ffmpeg(settings)
    checks.append(("ffmpeg", ok, detail))
    checks.append(("ffprobe", Path(settings.ffprobe).exists() if settings.ffprobe else False, settings.ffprobe or "未找到"))

    ok, detail = _check_edge()
    checks.append(("Edge 浏览器", ok, detail))

    checks.append(("DEEPSEEK_API_KEY", bool(settings.deepseek_api_key), "已配置" if settings.deepseek_api_key else "缺失，笔记无法生成"))
    checks.append(
        ("SILICONFLOW_API_KEY", bool(settings.siliconflow_api_key), "已配置" if settings.siliconflow_api_key else "缺失，转写不可用")
    )

    import httpx  # noqa: F401  (确认依赖存在)

    checks.append(
        (
            "B站 API",
            *_check_network("https://api.bilibili.com/x/web-interface/view?bvid=BV1GJ411x7h7"),
        )
    )
    if settings.deepseek_api_key:
        checks.append(
            (
                "DeepSeek",
                *_check_network(
                    f"{settings.deepseek_base_url.rstrip('/')}/models",
                    headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                    expect_auth=True,
                ),
            )
        )
    if settings.siliconflow_api_key:
        checks.append(
            (
                "硅基流动",
                *_check_network(
                    f"{settings.siliconflow_base_url.rstrip('/')}/models",
                    headers={"Authorization": f"Bearer {settings.siliconflow_api_key}"},
                    expect_auth=True,
                ),
            )
        )

    try:
        usage = __import__("shutil").disk_usage(settings.output_dir)
        free_gb = usage.free / 1024**3
        checks.append(("磁盘空间", free_gb >= 2, f"D 盘剩余 {free_gb:.1f}GB"))
    except OSError as exc:
        checks.append(("磁盘空间", False, str(exc)))

    try:
        Database(settings.data_dir / "video_notes.db")
        checks.append(("数据库", True, "可写"))
    except Exception as exc:
        checks.append(("数据库", False, str(exc)[:80]))

    print("环境体检")
    print("-" * 60)
    for name, ok, detail in checks:
        mark = "✅" if ok else "❌"
        print(f"{mark} {name:<18} {detail}")
    failed = [name for name, ok, _ in checks if not ok]
    print("-" * 60)
    if failed:
        print(f"有 {len(failed)} 项需要处理：{', '.join(failed)}")
        return 1
    print("全部通过，可以开始使用：vn note <视频链接>")
    return 0


# ----------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vn",
        description="视频学习笔记自动生成工具（抖音 / 小红书 / B站）",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    sub = parser.add_subparsers(dest="command", required=True)

    p_note = sub.add_parser("note", help="从视频链接生成学习笔记")
    p_note.add_argument("url", help="视频链接，或本地视频文件路径")
    p_note.add_argument("--force", action="store_true", help="忽略缓存，重新下载并生成")
    p_note.add_argument("--no-ocr", action="store_true", help="跳过画面文字识别")
    p_note.add_argument("--quiet", action="store_true", help="只输出笔记路径")
    p_note.set_defaults(func=cmd_note)

    p_login = sub.add_parser("login", help="打开浏览器登录并导出 Cookie")
    p_login.add_argument("platform", choices=["bilibili", "xhs", "douyin"])
    p_login.set_defaults(func=cmd_login)

    p_serve = sub.add_parser("serve", help="启动本地网页界面")
    p_serve.add_argument("--host", default="")
    p_serve.add_argument("--port", type=int, default=0)
    p_serve.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    p_serve.set_defaults(func=cmd_serve)

    p_list = sub.add_parser("list", help="列出已生成的笔记")
    p_list.add_argument("--limit", type=int, default=20)
    p_list.set_defaults(func=cmd_list)

    p_export = sub.add_parser("export", help="把笔记导出为 Word / PDF")
    p_export.add_argument("note", help="笔记 ID（vn list 可见）或 .md 路径")
    p_export.add_argument("--format", choices=["docx", "pdf", "both"], default="both")
    p_export.add_argument("--out", default="", help="输出文件或目录（默认 output/<平台>/exports/）")
    p_export.add_argument("--force", action="store_true", help="覆盖已存在的导出文件")
    p_export.set_defaults(func=cmd_export)

    p_probe = sub.add_parser("probe", help="下载探针：只验证链接能否解析/下载")
    p_probe.add_argument("urls", nargs="+", help="一个或多个视频链接")
    p_probe.add_argument("--force", action="store_true", help="忽略缓存")
    p_probe.set_defaults(func=cmd_probe)

    p_doctor = sub.add_parser("doctor", help="检查运行环境")
    p_doctor.set_defaults(func=cmd_doctor)

    p_setup = sub.add_parser("setup", help="交互式配置 API Key")
    p_setup.set_defaults(func=cmd_setup)
    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except VNError as exc:
        print(f"\n❌ {exc.code.value}: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"   💡 {exc.hint}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已取消", file=sys.stderr)
        return 130
    except Exception as exc:  # pragma: no cover
        logging.getLogger(__name__).exception("未捕获异常")
        print(f"\n❌ 内部错误：{exc}（详见 logs/app.log）", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
