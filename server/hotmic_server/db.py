from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              REAL    NOT NULL,
    question        TEXT    NOT NULL,
    answer          TEXT    NOT NULL,
    model           TEXT,
    tools_used      TEXT,
    elapsed_seconds REAL
);
CREATE INDEX IF NOT EXISTS idx_answers_ts ON answers(ts);
"""


def default_db_path() -> Path:
    return Path(os.path.expanduser(
        os.environ.get("HOTMIC_DB_PATH", "~/.hotmic/db.sqlite")
    ))


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = path or default_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), isolation_level=None)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
