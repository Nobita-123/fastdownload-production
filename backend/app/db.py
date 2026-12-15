import sqlite3
import threading
from datetime import datetime, timezone
from . import config

_lock = threading.Lock()

def now() -> str:
    return datetime.now(timezone.utc).isoformat()

def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db() -> None:
    with _lock, connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, url TEXT NOT NULL, filename TEXT, mode TEXT NOT NULL,
            audio_format TEXT, connections INTEGER NOT NULL DEFAULT 4,
            status TEXT NOT NULL, bytes_downloaded INTEGER NOT NULL DEFAULT 0,
            total_bytes INTEGER, speed REAL NOT NULL DEFAULT 0, eta REAL,
            error TEXT, file_name TEXT, content_type TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT)""")
        # Jobs interrupted by a restart can never resume their threads.
        c.execute("UPDATE jobs SET status='failed', error='Interrupted by server restart. Retry to download again.', updated_at=? WHERE status IN ('queued','downloading','converting')", (now(),))

def insert_job(job: dict) -> None:
    cols = list(job.keys())
    with _lock, connect() as c:
        c.execute(f"INSERT INTO jobs ({','.join(cols)}) VALUES ({','.join('?'*len(cols))})", [job[k] for k in cols])

def update_job(job_id: str, **fields) -> None:
    if not fields:
        return
    fields["updated_at"] = now()
    sets = ", ".join(f"{k}=?" for k in fields)
    with _lock, connect() as c:
        c.execute(f"UPDATE jobs SET {sets} WHERE id=?", [*fields.values(), job_id])

def get_job(job_id: str):
    with connect() as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else None

def list_jobs(limit: int = 200):
    with connect() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]

def find_active_duplicate(url: str, mode: str, audio_format):
    with connect() as c:
        row = c.execute(
            "SELECT * FROM jobs WHERE url=? AND mode=? AND IFNULL(audio_format,'')=IFNULL(?,'') AND status IN ('queued','downloading','converting') ORDER BY created_at DESC LIMIT 1",
            (url, mode, audio_format)).fetchone()
    return dict(row) if row else None

def delete_job(job_id: str) -> None:
    with _lock, connect() as c:
        c.execute("DELETE FROM jobs WHERE id=?", (job_id,))
