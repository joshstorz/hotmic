# hotmic-server

The always-on Python service behind HotMic. Owns the answer page, the
SQLite history, and the transcription backend.

```bash
cd server
uv sync
uv run python -m hotmic_server.main
```

That starts the server on `http://127.0.0.1:8002/`.

See the project root README for env vars and integration.
