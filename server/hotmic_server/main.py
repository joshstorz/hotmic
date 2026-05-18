"""HotMic server.

Serves the live answer page at GET /, plus:
  POST /transcribe      — audio in, text out (pluggable backend)
  POST /answer          — hotmic script POSTs Claude's answer here
  GET  /latest          — page polls this for new answers
  GET  /history         — last N answers
  GET  /health          — health check
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
import uvicorn

from hotmic_server import transcribe as transcribe_mod
from hotmic_server.db import connect, default_db_path


PACKAGE_ROOT = Path(__file__).resolve().parent
STATIC_DIR = PACKAGE_ROOT / "static"

app = FastAPI(title="HotMic")


def _db() -> sqlite3.Connection:
    return connect()


# --- Static page ---

@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


# --- Health ---

@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "backend": os.environ.get("HOTMIC_TRANSCRIBE_BACKEND", "local"),
        "whisper_loaded": transcribe_mod.is_loaded(),
    }


# --- Transcription ---

@app.post("/transcribe")
async def transcribe_endpoint(file: UploadFile = File(...)) -> JSONResponse:
    audio = await file.read()
    result = await transcribe_mod.transcribe(audio)
    return JSONResponse(result)


# --- Answers ---

@app.post("/answer")
def post_answer(
    question: str = Form(...),
    answer: str = Form(...),
    model: str = Form(""),
    tools_used: str = Form("[]"),
    elapsed_seconds: float = Form(0.0),
) -> JSONResponse:
    conn = _db()
    cur = conn.execute(
        """INSERT INTO answers
           (ts, question, answer, model, tools_used, elapsed_seconds)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (time.time(), question, answer, model, tools_used, elapsed_seconds),
    )
    new_id = cur.lastrowid
    conn.close()
    return JSONResponse({"id": new_id, "ok": True})


def _serialize(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "ts": row["ts"],
        "question": row["question"],
        "answer": row["answer"],
        "model": row["model"],
        "tools_used": json.loads(row["tools_used"]) if row["tools_used"] else [],
        "elapsed_seconds": row["elapsed_seconds"],
    }


@app.get("/latest")
def latest(since_id: int = 0) -> JSONResponse:
    """Page polls this. Returns any answers with id > since_id (oldest first)."""
    conn = _db()
    rows = conn.execute(
        "SELECT * FROM answers WHERE id > ? ORDER BY id ASC", (since_id,)
    ).fetchall()
    conn.close()
    return JSONResponse({"answers": [_serialize(r) for r in rows]})


@app.get("/history")
def history(limit: int = 50) -> JSONResponse:
    """Most recent N answers, newest first."""
    conn = _db()
    rows = conn.execute(
        "SELECT * FROM answers ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return JSONResponse({"answers": [_serialize(r) for r in rows]})


# --- Entrypoint ---

def cli() -> None:
    host = os.environ.get("HOTMIC_HOST", "127.0.0.1")
    port = int(os.environ.get("HOTMIC_PORT", "8002"))
    print(f"[hotmic-server] listening on http://{host}:{port}")
    print(f"[hotmic-server] db: {default_db_path()}")
    print(f"[hotmic-server] transcribe backend: "
          f"{os.environ.get('HOTMIC_TRANSCRIBE_BACKEND', 'local')}")
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    cli()
