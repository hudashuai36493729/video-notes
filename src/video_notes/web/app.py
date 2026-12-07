"""本地 Web 界面（FastAPI + 服务端渲染，无 CDN 依赖）。"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse as _JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ..config import ROOT, Settings, get_settings
from ..errors import ErrorCode, VNError
from ..models import JobStatus, Stage
from ..storage.cache import CacheManager
from ..storage.db import Database

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
TEMPLATES_DIR = HERE / "templates"
STATIC_DIR = HERE / "static"

STATE: dict[str, object] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(settings.logs_dir / "app.log", encoding="utf-8")],
        force=True,
    )
    db = Database(settings.data_dir / "video_notes.db")
    cache = CacheManager(settings)
    _recover_stale_jobs(db)
    queue: asyncio.Queue[str] = asyncio.Queue()
    STATE.update(settings=settings, db=db, cache=cache, queue=queue)
    worker = asyncio.create_task(_worker(queue))
    logger.info("video-notes web 启动：http://%s:%s", settings.host, settings.port)
    try:
        yield
    finally:
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass


class JSONResponse(_JSONResponse):
    """显式声明 UTF-8，避免 curl / PowerShell 等客户端按 Latin-1 解码中文。"""

    media_type = "application/json; charset=utf-8"


app = FastAPI(title="视频学习笔记", lifespan=lifespan, default_response_class=JSONResponse)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _recover_stale_jobs(db: Database) -> int:
    """服务重启后，上次没跑完的任务不会自动恢复，标记为失败避免一直转圈。"""
    recovered = 0
    for job in db.list_jobs(limit=200):
        if job.get("status") in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
            db.update_job(
                job["id"],
                status=JobStatus.FAILED.value,
                stage=Stage.FAILED.value,
                error_code=ErrorCode.E_INTERNAL.value,
                message="服务重启导致任务中断，请重新提交",
                hint="重新提交同一链接即可，已下载的视频缓存会被复用。",
            )
            recovered += 1
    if recovered:
        logger.info("已回收 %s 个中断任务", recovered)
    return recovered


def _db() -> Database:
    return STATE["db"]  # type: ignore[return-value]


def _settings() -> Settings:
    return get_settings()


# ----------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    db = _db()
    notes = db.list_notes(limit=30)
    jobs = db.list_jobs(limit=20)
    return templates.TemplateResponse(
        request,
        "index.html",
        {"notes": notes, "jobs": jobs},
    )


@app.get("/plan", response_class=HTMLResponse)
async def plan_page(request: Request):
    """学习计划网页版：粘贴 B 站链接 → 结构化笔记 → 学习计划。"""
    return templates.TemplateResponse(request, "plan.html", {})


@app.post("/api/jobs")
async def create_job(payload: dict):
    url = str(payload.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="缺少 url")
    force = bool(payload.get("force"))
    no_ocr = bool(payload.get("no_ocr"))
    db = _db()
    for job in db.list_jobs(limit=20):
        if job.get("url") == url and job.get("status") in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
            return JSONResponse({"job_id": job["id"], "deduped": True})
    job_id = db.create_job(url, {"force": force, "no_ocr": no_ocr})
    queue = STATE["queue"]
    await queue.put(job_id)  # type: ignore[union-attr]
    return JSONResponse({"job_id": job_id})


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = _db().get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    job.pop("opts_json", None)
    return job


@app.get("/api/notes")
async def list_notes(limit: int = 50):
    return {"notes": _db().list_notes(limit=limit)}


@app.get("/api/notes/{note_id}/json")
async def note_json(note_id: str):
    """返回笔记的结构化数据（doc + meta），供学习助手等外部程序取用。"""
    record = _db().get_note(note_id)
    if not record:
        raise HTTPException(status_code=404, detail="笔记不存在")
    md_path = Path(record.get("md_path") or "")
    sidecar = md_path.parent / f"{record.get('video_id')}.json"
    if sidecar.exists():
        try:
            import json

            payload = json.loads(sidecar.read_text(encoding="utf-8"))
            return {"note": record, "doc": payload.get("doc"), "meta": payload.get("meta")}
        except Exception:
            pass
    raise HTTPException(status_code=410, detail="笔记结构化数据不存在")


@app.post("/api/notes/{note_id}/plan")
async def note_plan(note_id: str, payload: dict | None = None):
    """从笔记生成学习计划（LLM，同步，可能耗时几十秒）。"""
    record = _db().get_note(note_id)
    if not record:
        raise HTTPException(status_code=404, detail="笔记不存在")
    payload = payload or {}
    goal = str(payload.get("goal") or "").strip()
    md_path = Path(record.get("md_path") or "")
    sidecar = md_path.parent / f"{record.get('video_id')}.json"
    if not sidecar.exists():
        raise HTTPException(status_code=410, detail="笔记结构化数据不存在")
    import json

    try:
        note_payload = json.loads(sidecar.read_text(encoding="utf-8"))
    except Exception:
        raise HTTPException(status_code=410, detail="笔记结构化数据不可读")
    doc = note_payload.get("doc") or {}
    meta = note_payload.get("meta") or {}
    from ..plan.planner import Planner

    settings = get_settings(reload=True)
    planner = Planner(settings)
    try:
        plan = await asyncio.to_thread(planner.generate, doc, meta, str(md_path), goal)
    except VNError as exc:
        raise HTTPException(status_code=502, detail=f"{exc.code.value}: {exc.message} {exc.hint}".strip())
    return {"note_id": note_id, "plan": plan}


@app.delete("/api/notes/{note_id}")
async def delete_note(note_id: str):
    if not _db().delete_note(note_id):
        raise HTTPException(status_code=404, detail="笔记不存在")
    return {"ok": True}


@app.get("/notes/{note_id}", response_class=HTMLResponse)
async def note_page(request: Request, note_id: str):
    record = _db().get_note(note_id)
    if not record:
        raise HTTPException(status_code=404, detail="笔记不存在")
    md_path = Path(record.get("md_path") or "")
    if not md_path.exists():
        raise HTTPException(status_code=410, detail="笔记文件已被移动或删除")
    text = md_path.read_text(encoding="utf-8", errors="ignore")
    body = _markdown_to_html(text)
    return templates.TemplateResponse(
        request,
        "note.html",
        {"note": record, "body": body, "note_id": note_id},
    )


@app.get("/notes/{note_id}/export/{fmt}")
async def export_note_file(note_id: str, fmt: str):
    if fmt not in ("docx", "pdf"):
        raise HTTPException(status_code=400, detail="只支持 docx / pdf")
    record = _db().get_note(note_id)
    if not record:
        raise HTTPException(status_code=404, detail="笔记不存在")
    from ..export import export_note

    settings = get_settings(reload=True)
    try:
        paths = await asyncio.to_thread(export_note, record, settings, fmt, None, False)
    except VNError as exc:
        raise HTTPException(status_code=500, detail=f"{exc.code.value}: {exc.message} {exc.hint}".strip())
    target = paths[0]
    media = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if fmt == "docx"
        else "application/pdf"
    )
    return FileResponse(target, media_type=media, filename=target.name)


@app.get("/media/{note_id}/{path:path}")
async def media(note_id: str, path: str):
    record = _db().get_note(note_id)
    if not record:
        raise HTTPException(status_code=404, detail="笔记不存在")
    base = Path(record.get("md_path") or "").parent
    target = (base / path).resolve()
    try:
        target.relative_to(base.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="非法路径")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(target)


@app.get("/health")
async def health():
    return {"ok": True}


# ----------------------------------------------------------------------
def _markdown_to_html(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            text = parts[2]
    try:
        import markdown

        html = markdown.markdown(
            text,
            extensions=["fenced_code", "tables", "sane_lists", "nl2br"],
        )
    except Exception:
        html = "<pre>" + text.replace("<", "&lt;") + "</pre>"
    return html


def _run_job(job_id: str, url: str, force: bool, no_ocr: bool) -> None:
    # 每次任务重新读 .env：用户刚配好 Key 时无需重启服务
    settings = get_settings(reload=True)
    db = STATE["db"]  # type: ignore[assignment]
    cache = STATE["cache"]  # type: ignore[assignment]
    from ..notes.pipeline import Pipeline

    pipeline = Pipeline(settings, db, cache)

    def emit(stage: Stage, progress: float, message: str) -> None:
        db.update_job(
            job_id,
            status=JobStatus.RUNNING.value,
            stage=stage.value,
            progress=round(max(0.0, min(1.0, progress)), 3),
            message=message,
        )

    db.update_job(job_id, status=JobStatus.RUNNING.value, stage=Stage.RESOLVING.value, message="开始")
    try:
        outcome = pipeline.run(url, force=force, ocr=False if no_ocr else None, emit=emit)
        db.update_job(
            job_id,
            status=JobStatus.DONE.value,
            stage=Stage.DONE.value,
            progress=1.0,
            message="完成",
            note_id=outcome.note_id,
            platform=outcome.meta.platform.value,
            video_id=outcome.meta.video_id,
        )
        cache.evict()
    except VNError as exc:
        db.update_job(
            job_id,
            status=JobStatus.FAILED.value,
            stage=Stage.FAILED.value,
            error_code=exc.code.value,
            message=exc.message,
            hint=exc.hint,
        )
    except Exception as exc:  # pragma: no cover
        logger.exception("任务失败 %s", job_id)
        db.update_job(
            job_id,
            status=JobStatus.FAILED.value,
            stage=Stage.FAILED.value,
            error_code=ErrorCode.E_INTERNAL.value,
            message=str(exc)[:300],
            hint="详见 logs/app.log",
        )


async def _worker(queue: asyncio.Queue[str]) -> None:
    while True:
        job_id = await queue.get()
        db = STATE["db"]  # type: ignore[assignment]
        job = db.get_job(job_id)
        if not job:
            queue.task_done()
            continue
        import json

        opts = {}
        try:
            opts = json.loads(job.get("opts_json") or "{}")
        except Exception:
            opts = {}
        try:
            await asyncio.to_thread(_run_job, job_id, job["url"], bool(opts.get("force")), bool(opts.get("no_ocr")))
        except Exception:
            logger.exception("worker 异常 %s", job_id)
        finally:
            queue.task_done()
