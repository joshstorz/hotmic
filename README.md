# HotMic

**Push a button. Talk. Get answers in your browser.**

A tiny hotkey-driven voice assistant for the Claude command-line tool
(part of Claude Code). Press a key, speak a question, and within a few
seconds an answer appears live on a localhost web page you keep open
on a second monitor.

Three things make it different from every other voice-AI tool:

1. **No per-question API cost.** HotMic shells out to your existing
   `claude` command-line tool, so it uses your Claude subscription
   instead of paid API calls. Heavy users save 50-100x vs. comparable
   tools.
2. **Inherits every MCP tool you've already wired up.** Whatever's in
   your Claude Code MCP config — GitHub, Linear, Slack, Notion, custom
   internal servers, whatever — voice-driven queries can use them with
   zero extra setup.
3. **Privacy by default.** Transcription runs locally (faster-whisper).
   Nothing leaves your machine unless you explicitly point it at a
   cloud transcription service.

---

## How it feels to use

You pin a Firefox/Chrome tab to a corner of your second monitor
(`http://127.0.0.1:8002/`). Then during your day:

- *Press hotkey* → a notification: "🎙 Recording question..."
- *Speak*: "What's the SLA breach count for ACME this week?"
- *Press hotkey again* → "Transcribing..." → "Asking (sonnet)..." → "Answer ready"
- A card slides in at the top of the page with the answer, the question,
  the model used, and which tools Claude called

For follow-ups, just keep talking — sessions continue by default. Say
"new session" / "start over" in any question to reset context.

---

## Requirements

- **Linux** (Ubuntu 24.04 tested). macOS/Windows planned, contributions welcome.
- **Claude Code CLI** installed and authenticated (`claude` in your PATH)
- **Python 3.10+**
- **xbindkeys** + **pw-record** (PipeWire) + **ffmpeg** + **xdotool** + **xclip** + **curl** + **notify-send**
- **An NVIDIA GPU** if using local Whisper (8 GB+ recommended). CPU fallback works for small models. Or skip the GPU and use OpenAI's Whisper API.

---

## Install

### 1. Install system packages

```bash
sudo apt install -y xbindkeys pipewire-utils ffmpeg xdotool xclip \
                    libnotify-bin python3-pip
```

### 2. Clone HotMic and install the server

```bash
git clone https://github.com/joshstorz/hotmic ~/projects/hotmic
cd ~/projects/hotmic/server
uv sync
```

(`uv` from <https://docs.astral.sh/uv/> recommended; plain `pip install -e .` also works.)

### 3. Install the hotkey script

```bash
cp ~/projects/hotmic/hotmic ~/.local/bin/hotmic
chmod +x ~/.local/bin/hotmic
```

### 4. Bind a hotkey

Add to your `~/.xbindkeysrc`:

```
"hotmic toggle"
  Control+Alt + a
```

Then reload xbindkeys:

```bash
pkill xbindkeys; nohup xbindkeys > /tmp/xbindkeys.log 2>&1 & disown
```

### 5. Start the server

```bash
cd ~/projects/hotmic/server
uv run python -m hotmic_server.main
```

Or install the systemd user service for auto-start at login:

```bash
mkdir -p ~/.config/systemd/user
cp ~/projects/hotmic/setup/hotmic-server.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable hotmic-server.service
systemctl --user start hotmic-server.service
```

### 6. Open the page

```
http://127.0.0.1:8002/
```

Pin the tab. You're done.

---

## Transcription backends

HotMic ships with three transcription options. The server picks based
on env vars (set in `~/.config/hotmic/env` or however you launch it).

| Backend | When to use | How to enable |
|---|---|---|
| **Local Whisper** (default) | You have a GPU, want full privacy | `HOTMIC_TRANSCRIBE_BACKEND=local` (default). Model: `HOTMIC_WHISPER_MODEL=large-v3-turbo` |
| **OpenAI Whisper API** | No GPU, fine with cloud | `HOTMIC_TRANSCRIBE_BACKEND=openai` + `OPENAI_API_KEY=sk-...`. Costs ~$0.006/min |
| **External endpoint** | You already run a Whisper service | `HOTMIC_TRANSCRIBE_BACKEND=external` + `HOTMIC_EXTERNAL_TRANSCRIBE_URL=http://...` |

Switch any time without restarting hotmic itself — just restart the server.

---

## Configuration

| Env var | Default | What it does |
|---|---|---|
| `HOTMIC_HOST` | `127.0.0.1` | Bind address for the server |
| `HOTMIC_PORT` | `8002` | Bind port |
| `HOTMIC_DB_PATH` | `~/.hotmic/db.sqlite` | Where Q&A history lives |
| `HOTMIC_TRANSCRIBE_BACKEND` | `local` | `local` / `openai` / `external` |
| `HOTMIC_WHISPER_MODEL` | `large-v3-turbo` | faster-whisper model name |
| `HOTMIC_WHISPER_DEVICE` | `cuda` | `cuda` / `cpu` |
| `HOTMIC_WHISPER_COMPUTE_TYPE` | `float16` | `float16` / `int8` (CPU often wants `int8`) |
| `OPENAI_API_KEY` | (unset) | Required for `openai` backend |
| `HOTMIC_EXTERNAL_TRANSCRIBE_URL` | (unset) | Required for `external` backend |
| `HOTMIC_ALLOWED_TOOLS` | `mcp__*,Bash` | Claude `--allowedTools` patterns, comma-separated |
| `HOTMIC_MODEL` | `sonnet` | Claude model: `haiku` / `sonnet` / `opus` |
| `HOTMIC_MAX_TURNS` | `8` | Claude `--max-turns` |
| `HOTMIC_SYSTEM_PROMPT_FILE` | `examples/system-prompts/default.md` | System-prompt template |

---

## Session continuation

By default, every press **continues** your previous Claude session, so
follow-ups like *"tell me more about the third one"* work naturally.

To start fresh, include any of these phrases in your question:
- "new session"
- "start over"
- "fresh start"
- "clear context"
- "start fresh"
- "reset session"

The notification text changes between "Continuing" and "Starting fresh
session" so you always know which mode you're in.

---

## What it can do (depends on which MCPs you have)

Pretty much anything Claude Code can do. For example, if you have these
MCPs configured, HotMic can use them out of the box:

- *"Open the GitHub PR for branch X in a new tab"* → GitHub MCP + browser MCP
- *"What's on my calendar tomorrow?"* → `gws calendar` via Bash (or Google MCP)
- *"Move the top Asana task to next week"* → Asana MCP
- *"What did we say in Slack about the deploy?"* → Slack MCP

Add or remove tools the assistant has access to with `HOTMIC_ALLOWED_TOOLS`.
Default is `mcp__*,Bash` — every MCP plus shell. **Tighten that** if you
don't trust voice-driven shell commands.

---

## Architecture

```
[hotkey] → [hotmic bash script] ──┬──→ [POST /transcribe] ──→ Whisper backend
                                  │     (returns text)
                                  │
                                  ├──→ [claude -p ...] ─→ MCP tools, model
                                  │     (returns answer + session_id)
                                  │
                                  └──→ [POST /answer] ────→ stored in SQLite,
                                                            pushed to /index.html
                                                            via 1.5s polling

[browser tab @ /] ←─────────────── live updates ───────────── (page polls /latest)
```

Two processes:
1. **`hotmic` bash script** — the hotkey handler. Records, posts to backends, ends.
2. **`hotmic-server` Python service** — always running. Owns Whisper, the SQLite
   answer log, the HTML page, and all the HTTP endpoints.

---

## License

MIT. See [LICENSE](LICENSE).

---

## Contributing

PRs welcome, especially:

- macOS support (Karabiner-Elements + sox)
- Windows support (AutoHotkey + PowerShell audio)
- Markdown rendering on the answer page
- A "speak the answer back" mode (TTS)
- A Docker compose file for the server
