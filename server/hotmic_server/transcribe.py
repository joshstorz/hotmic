"""Pluggable transcription backends.

Picked via the HOTMIC_TRANSCRIBE_BACKEND env var:
  local    — faster-whisper, runs on your GPU/CPU (default)
  openai   — POSTs to api.openai.com/v1/audio/transcriptions
  external — POSTs to any /transcribe-style endpoint you point at

Each backend exposes the same async interface: transcribe(audio_bytes) -> dict.
"""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx


_MODEL = None
_LOCK = threading.Lock()


def _preload_cuda_libs() -> None:
    """faster-whisper / CTranslate2 needs cuBLAS + cuDNN at load time.
    Pip-installed CUDA libs land inside the venv but aren't on the system
    loader path, so we ctypes-preload them. Silent no-op if absent.
    """
    venv_root = Path(sys.prefix)
    candidates = list(venv_root.rglob("nvidia/*/lib/*.so*"))
    priority = ("libcublas.so.12", "libcudnn.so.9", "libcudnn_ops.so.9",
                "libcudnn_cnn.so.9", "libcudnn_engines_precompiled.so.9",
                "libcudnn_engines_runtime_compiled.so.9",
                "libcudnn_heuristic.so.9", "libcudnn_adv.so.9",
                "libcudnn_graph.so.9", "libcublasLt.so.12",
                "libcudart.so.12", "libnvrtc.so.12")
    by_name = {p.name: p for p in candidates}
    for name in priority:
        p = by_name.get(name)
        if p:
            try:
                ctypes.CDLL(str(p), mode=ctypes.RTLD_GLOBAL)
            except OSError:
                pass


def _get_local_model():
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    with _LOCK:
        if _MODEL is not None:
            return _MODEL
        device = os.environ.get("HOTMIC_WHISPER_DEVICE", "cuda")
        compute_type = os.environ.get("HOTMIC_WHISPER_COMPUTE_TYPE", "float16")
        model_name = os.environ.get("HOTMIC_WHISPER_MODEL", "large-v3-turbo")
        if device == "cuda":
            _preload_cuda_libs()
        from faster_whisper import WhisperModel
        _MODEL = WhisperModel(model_name, device=device, compute_type=compute_type)
    return _MODEL


def is_loaded() -> bool:
    return _MODEL is not None


def _transcribe_local(audio_bytes: bytes) -> dict[str, Any]:
    model = _get_local_model()
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name
    try:
        segments, info = model.transcribe(
            tmp_path,
            language=os.environ.get("HOTMIC_LANGUAGE", "en"),
            beam_size=1,
            vad_filter=True,
        )
        segs = [{"start": s.start, "end": s.end, "text": s.text.strip()}
                for s in segments]
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    return {
        "text": " ".join(s["text"] for s in segs).strip(),
        "segments": segs,
        "language": info.language if info else "en",
        "duration_seconds": info.duration if info else None,
        "backend": "local",
    }


async def _transcribe_openai(audio_bytes: bytes) -> dict[str, Any]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")
    model = os.environ.get("HOTMIC_OPENAI_MODEL", "whisper-1")
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": ("audio.wav", audio_bytes, "audio/wav")},
            data={"model": model, "response_format": "verbose_json"},
        )
        r.raise_for_status()
        body = r.json()
    return {
        "text": body.get("text", "").strip(),
        "segments": [
            {"start": s.get("start", 0), "end": s.get("end", 0),
             "text": s.get("text", "").strip()}
            for s in body.get("segments", [])
        ],
        "language": body.get("language", "en"),
        "duration_seconds": body.get("duration"),
        "backend": "openai",
    }


async def _transcribe_external(audio_bytes: bytes) -> dict[str, Any]:
    url = os.environ.get("HOTMIC_EXTERNAL_TRANSCRIBE_URL")
    if not url:
        raise RuntimeError("HOTMIC_EXTERNAL_TRANSCRIBE_URL not set")
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(
            url,
            files={"file": ("audio.wav", audio_bytes, "audio/wav")},
        )
        r.raise_for_status()
        body = r.json()
    body.setdefault("backend", "external")
    return body


async def transcribe(audio_bytes: bytes) -> dict[str, Any]:
    backend = os.environ.get("HOTMIC_TRANSCRIBE_BACKEND", "local").lower()
    t0 = time.monotonic()
    if backend == "local":
        # Local Whisper is synchronous; run in default executor so we don't
        # block the FastAPI event loop.
        import asyncio
        result = await asyncio.to_thread(_transcribe_local, audio_bytes)
    elif backend == "openai":
        result = await _transcribe_openai(audio_bytes)
    elif backend == "external":
        result = await _transcribe_external(audio_bytes)
    else:
        raise RuntimeError(f"Unknown HOTMIC_TRANSCRIBE_BACKEND: {backend}")
    result["elapsed_seconds"] = time.monotonic() - t0
    return result
