"""SQLite persistence for papers (Chroma хранит только векторы) и состояние обхода по годам."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date
from pathlib import Path

from .models import Paper

START_YEAR = 2010
DEFAULT_SOURCES = ["arxiv", "openalex"]
_DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "store.sqlite3"


def db_path() -> Path:
    override = os.environ.get("OA_DB_PATH")
    if override:
        return Path(override)
    return _DEFAULT_DB


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS papers (
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS crawl_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS crawl_progress (
                year INTEGER NOT NULL,
                source TEXT NOT NULL,
                cursor TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'running',
                new_count INTEGER NOT NULL DEFAULT 0,
                skipped_count INTEGER NOT NULL DEFAULT 0,
                total INTEGER,
                note TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT '',
                last_scan_at TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (year, source)
            )
            """
        )
        conn.commit()


def save_paper(paper: Paper) -> None:
    init_db()
    payload = paper.model_dump_json()
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO papers (id, payload) VALUES (?, ?)",
            (paper.id, payload),
        )
        conn.commit()


def load_all_papers() -> list[Paper]:
    init_db()
    with _connect() as conn:
        rows = conn.execute("SELECT payload FROM papers").fetchall()
    out: list[Paper] = []
    for row in rows:
        try:
            out.append(Paper.model_validate_json(row["payload"]))
        except Exception:
            data = json.loads(row["payload"])
            out.append(Paper(**data))
    return out


def count_papers() -> int:
    init_db()
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM papers").fetchone()
    return int(row["c"] if row else 0)


def _meta_get(key: str) -> str | None:
    init_db()
    with _connect() as conn:
        row = conn.execute("SELECT value FROM crawl_meta WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else None


def _meta_set(key: str, value: str) -> None:
    init_db()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO crawl_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        conn.commit()


def get_crawl_year() -> int:
    raw = _meta_get("year")
    if raw is None:
        _meta_set("year", str(START_YEAR))
        return START_YEAR
    try:
        return int(raw)
    except ValueError:
        return START_YEAR


def set_crawl_year(year: int) -> None:
    _meta_set("year", str(int(year)))


def get_sources() -> list[str]:
    raw = _meta_get("sources")
    if raw is None:
        _meta_set("sources", json.dumps(DEFAULT_SOURCES))
        return list(DEFAULT_SOURCES)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return list(DEFAULT_SOURCES)
    if not isinstance(data, list):
        return list(DEFAULT_SOURCES)
    return [str(s) for s in data]


def set_sources(sources: list[str]) -> None:
    _meta_set("sources", json.dumps(list(sources)))


def get_run_status() -> str:
    return _meta_get("run_status") or "waiting"


def set_run_status(status: str) -> None:
    _meta_set("run_status", status)


def get_last_run_date() -> date | None:
    raw = _meta_get("last_run_completed_on")
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def set_last_run_date(day: date) -> None:
    _meta_set("last_run_completed_on", day.isoformat())


def ensure_progress(year: int, source: str) -> dict:
    init_db()
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO crawl_progress (year, source, cursor, status)
            VALUES (?, ?, '', 'running')
            """,
            (int(year), source),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM crawl_progress WHERE year = ? AND source = ?",
            (int(year), source),
        ).fetchone()
    return dict(row) if row else {}


def get_progress(year: int, source: str) -> dict | None:
    init_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM crawl_progress WHERE year = ? AND source = ?",
            (int(year), source),
        ).fetchone()
    return dict(row) if row else None


def progress_for_year(year: int) -> list[dict]:
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM crawl_progress WHERE year = ? ORDER BY source",
            (int(year),),
        ).fetchall()
    return [dict(row) for row in rows]


def update_progress(year: int, source: str, **fields: object) -> None:
    ensure_progress(year, source)
    allowed = {
        "cursor",
        "status",
        "new_count",
        "skipped_count",
        "total",
        "note",
        "error",
        "updated_at",
        "last_scan_at",
    }
    sets: list[str] = []
    values: list[object] = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key} = ?")
        values.append(value)
    if not sets:
        return
    values.extend([int(year), source])
    with _connect() as conn:
        conn.execute(
            f"UPDATE crawl_progress SET {', '.join(sets)} WHERE year = ? AND source = ?",
            values,
        )
        conn.commit()
