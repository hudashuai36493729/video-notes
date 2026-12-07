"""SQLite 持久化：任务与笔记。"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    platform    TEXT DEFAULT '',
    video_id    TEXT DEFAULT '',
    status      TEXT DEFAULT 'queued',
    stage       TEXT DEFAULT 'queued',
    progress    REAL DEFAULT 0,
    message     TEXT DEFAULT '',
    error_code  TEXT DEFAULT '',
    hint        TEXT DEFAULT '',
    note_id     TEXT,
    opts_json   TEXT DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    id              TEXT PRIMARY KEY,
    job_id          TEXT DEFAULT '',
    platform        TEXT DEFAULT '',
    video_id        TEXT DEFAULT '',
    title           TEXT DEFAULT '',
    md_path         TEXT DEFAULT '',
    transcript_path TEXT DEFAULT '',
    duration        REAL DEFAULT 0,
    model           TEXT DEFAULT '',
    cost            REAL DEFAULT 0,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notes_created ON notes(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notes_video ON notes(platform, video_id);
"""


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---------------- jobs ----------------
    def create_job(self, url: str, opts: dict[str, Any] | None = None) -> str:
        job_id = uuid.uuid4().hex[:12]
        ts = now()
        with self._lock, self.connect() as conn:
            conn.execute(
                "INSERT INTO jobs (id,url,status,stage,progress,created_at,updated_at,opts_json) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (job_id, url, "queued", "queued", 0.0, ts, ts, json.dumps(opts or {}, ensure_ascii=False)),
            )
        return job_id

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now()
        cols = ", ".join(f"{k}=?" for k in fields)
        values = [fields[k] for k in fields]
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*values, job_id))

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---------------- notes ----------------
    def add_note(self, **fields: Any) -> str:
        note_id = fields.pop("id", None) or uuid.uuid4().hex[:12]
        fields["id"] = note_id
        fields.setdefault("created_at", now())
        cols = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        with self._lock, self.connect() as conn:
            conn.execute(f"INSERT OR REPLACE INTO notes ({cols}) VALUES ({marks})", tuple(fields.values()))
        return note_id

    def get_note(self, note_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
        return dict(row) if row else None

    def find_note_by_video(self, platform: str, video_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM notes WHERE platform=? AND video_id=? ORDER BY created_at DESC LIMIT 1",
                (platform, video_id),
            ).fetchone()
        return dict(row) if row else None

    def list_notes(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM notes ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def delete_note(self, note_id: str) -> bool:
        with self._lock, self.connect() as conn:
            cur = conn.execute("DELETE FROM notes WHERE id=?", (note_id,))
        return cur.rowcount > 0
