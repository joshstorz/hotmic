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

# Directories the /file endpoint is allowed to serve from. Comma-separated
# env var of absolute paths. Default empty (no file serving) for safety.
def _allowed_dirs() -> list[Path]:
    raw = os.environ.get("HOTMIC_ALLOWED_IMAGE_DIRS", "")
    return [Path(os.path.expanduser(p.strip())).resolve()
            for p in raw.split(",") if p.strip()]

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
        "allowed_image_dirs": [str(p) for p in _allowed_dirs()],
    }


@app.get("/file")
def serve_file(path: str):
    """Serve a local file as an image/etc. Only paths inside a directory
    in HOTMIC_ALLOWED_IMAGE_DIRS are allowed; everything else returns 403.

    Use from Claude answers like:
      ![frame](/file?path=/path/to/an/allowed/dir/screenshot.jpg)
    """
    from fastapi.responses import Response
    try:
        target = Path(os.path.expanduser(path)).resolve()
    except (OSError, RuntimeError):
        return Response(status_code=400)
    allowed = _allowed_dirs()
    if not allowed:
        return Response(status_code=403,
                        content=b"file serving disabled (set HOTMIC_ALLOWED_IMAGE_DIRS)")
    if not any(str(target).startswith(str(d) + os.sep) or target == d
               for d in allowed):
        return Response(status_code=403,
                        content=b"path not in HOTMIC_ALLOWED_IMAGE_DIRS")
    if not target.exists() or not target.is_file():
        return Response(status_code=404)
    return FileResponse(target)


# --- Transcription ---

@app.post("/transcribe")
async def transcribe_endpoint(file: UploadFile = File(...)) -> JSONResponse:
    audio = await file.read()
    result = await transcribe_mod.transcribe(audio)
    return JSONResponse(result)


# --- Answers ---

def _log_paths() -> dict:
    base = Path(os.path.expanduser(os.environ.get("HOTMIC_LOG_DIR", "~/.hotmic/log")))
    return {
        "hotmic":    base / "hotmic.log",
        "server":    base / "server.log",
    }


@app.get("/logs-viewer")
def logs_viewer():
    return FileResponse(STATIC_DIR / "logs.html")


@app.get("/logs")
def logs(file: str = "hotmic", lines: int = 300) -> JSONResponse:
    paths = _log_paths()
    if file not in paths:
        return JSONResponse({"error": f"unknown log: {file}",
                             "available": list(paths.keys())}, status_code=404)
    p = paths[file]
    if not p.exists():
        return JSONResponse({"file": file, "path": str(p),
                             "exists": False, "content": ""})
    try:
        with p.open("rb") as f:
            f.seek(0, 2)
            end = f.tell()
            f.seek(max(0, end - 1_000_000))
            raw = f.read()
        text = raw.decode("utf-8", errors="replace")
        tail = "\n".join(text.splitlines()[-lines:])
    except OSError as e:
        return JSONResponse({"file": file, "error": str(e)}, status_code=500)
    return JSONResponse({
        "file": file, "path": str(p), "exists": True,
        "content": tail, "lines_returned": len(tail.splitlines()),
    })


@app.post("/cancel")
def cancel() -> JSONResponse:
    """Abort any in-progress hotmic recording — kill pw-record + the
    bash wrapper, remove lock + audio file. No transcription, no Claude
    call. Safe to call any time."""
    import subprocess as _sp
    killed, cleaned = [], []
    for pattern in (r"pw-record.*/tmp/hotmic/", r"pw-record.*/tmp/voice-ask/",
                    r"bin/hotmic ", r"bin/voice-ask "):
        try:
            _sp.run(["pkill", "-9", "-f", pattern], check=False)
            killed.append(pattern)
        except (OSError, _sp.SubprocessError):
            pass
    from pathlib import Path as _P
    for d in ("hotmic", "voice-ask"):
        for f in ("recording.lock", "recording.wav", "pid"):
            p = _P(f"/tmp/{d}/{f}")
            if p.exists():
                try:
                    p.unlink()
                    cleaned.append(str(p))
                except OSError:
                    pass
    return JSONResponse({"ok": True, "killed_patterns": killed, "cleaned_files": cleaned})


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
