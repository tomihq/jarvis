# Jarvis

Local-first personal AI for your desktop — voice in, actions out, intelligence on-device.

```text
Hey Jarvis → speech → speaker check → route → allowlisted action or local agent
```

## Why Jarvis?

Personal AI agents are everywhere, but most still ship every utterance to someone else's API. Your "personal" assistant stays tethered to a remote stack. Meanwhile, small local models are already good enough for a large share of single-turn chat and tool use — what has been missing is a **practical on-device stack**: wake word, STT, identity, routing, tools, and a security model that does not treat the LLM as root.

Jarvis is that stack for a Linux desktop. It is built around three ideas:

1. **Layered primitives** — wake word, VAD, Whisper, speaker verification, semantic intent routing, Ollama agent, and desktop tools, each with a clear job.
2. **Intelligence only when needed** — known commands hit a fast path (router → allowlist). The LLM is the slow path for open language and tools, not the default for every turn.
3. **Precision without a frontier model** — allowlists, bounded prompts, and explicit tool contracts beat "smarter model, looser pipe." A local 4B is enough when the system decides *when* to call it.

Idle listening is not LLM inference. If you are not talking to Jarvis — or the request matches a known action — Ollama does not run. See [INFERENCE_STRATEGY.md](INFERENCE_STRATEGY.md).

Full architecture: [TECHNICAL.md](TECHNICAL.md). Known gaps: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Requirements

| | |
|---|---|
| OS | Ubuntu (developed on Plucky) |
| Python | 3.13 |
| Local LLM | [Ollama](https://ollama.com) + `qwen3:4b-instruct` (vision optional: `qwen3-vl`) |
| GPU | Recommended (Whisper + Ollama); CPU works, slower |

## Installation

Clone the repo and run the setup wizard:

```bash
make setup
```

This builds `bin/jarvis` and opens an interactive wizard to choose **Voice + Chat**, **Voice**, or **Chat**. Chat-only installs a light base environment (no PortAudio / Whisper / wake-word stack). Voice can be added later with:

```bash
./bin/jarvis config voice
# or: make voice
```

You do not need to activate the venv manually — the Makefile always uses `.venv/bin/python`.

Pull the chat model (once):

```bash
ollama pull qwen3:4b-instruct
```

### Profiles (`JARVIS_PROFILE`)

Jarvis keeps each owner’s data under
`~/.local/share/jarvis-assistant/profiles/<id>/` (voice, memory, tasks,
`config.json`, `personality.md`). OAuth credentials live under
`~/.config/jarvis-assistant/profiles/<id>/`. Shared caches (Piper voices,
SpeechBrain) stay at the assistant data root, not per profile.

```bash
# First-run for a named profile (non-interactive)
JARVIS_PROFILE=alice python -m jarvis_cli onboard --non-interactive \
  --name Alice --city "Buenos Aires" --timezone America/Argentina/Buenos_Aires

JARVIS_PROFILE=alice make voice   # enroll Alice
JARVIS_PROFILE=alice make start   # or: python jarvis.py --profile alice --loop

python -m jarvis_cli print-config --profile alice
```

Default profile id is `default`. Existing flat installs under
`~/.local/share/jarvis-assistant/voice` are migrated into `profiles/default`
on first use. See [docs/SMOKE.md](docs/SMOKE.md) (`make smoke-phase-0`).

## Quick Start

```bash
make start          # daemon in background
make ui             # local orb UI at http://127.0.0.1:8765
```

Say:

> **Hey Jarvis**

Then, for example:

> Open Visual Studio Code  
> Mute  
> What's on my calendar today?  
> Play Instant Crush

| Command | What it does |
|---|---|
| `make start` | Start Jarvis in the background |
| `make stop` | Stop the running instance |
| `make restart` | Restart |
| `make status` | PID / running state |
| `make logs` | Tail `jarvis.log` |
| `make run` | Foreground (dev / debug) |
| `make install` | Reinstall base deps |
| `make install-voice` | Install voice Python + PortAudio deps |
| `make config` | Open capability configuration (`bin/jarvis config`) |
| `make test` / `make test-changed` | Pytest for domains touched by the current git diff |
| `make test-<domain>` | One domain (`memory`, `tasks`, `computer`, `agents`, …) |
| `make test-all` | Full pytest suite (including stress) |
| `make clean && make setup` | Recreate the venv via wizard |

Everyday loop:

```bash
make setup   # once (wizard)
make start   # daemon in background; waits until GET /api/ready
make chat    # starts the core if needed, waits until ready, then opens the TUI
make stop | make restart | make status | make logs
```

## Pipeline (short)

```text
Microphone
   ↓
openWakeWord ("Hey Jarvis")
   ↓
Whisper (local STT)
   ↓
Speaker verification (session-gated)
   ↓
Semantic Intent Router
   ├─ MATCH → allowlist → subprocess / API
   └─ NO MATCH → Ollama agent → tools → reply → TTS
```

Whisper output is **never** executed as a shell string. Actions are explicit argv / API calls from an allowlist or typed tools.

## Local UI

With Jarvis running:

```bash
make start
make ui
```

Orb states: **Waiting / Listening / Thinking / Speaking**. Click the orb for transcript history. The UI visualizes only — the daemon owns the mic.

The **MEDIA // SPOTIFY** panel shows track, progress, and previous / pause / next. Those buttons hit the Spotify Web API directly (no LLM). The same controls work by voice.

## Spotify

Playback control via Spotify Web API (**Premium** required). Voice can: now playing, pause / resume, next / previous, and **search + play** (`spotify_play`, e.g. “play Instant Crush”).

1. Create an app in the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
2. Redirect URI: `http://127.0.0.1:8080/callback`
3. Save credentials:

```bash
# Path is profile-scoped (default profile shown). Override with JARVIS_PROFILE.
mkdir -p ~/.config/jarvis-assistant/profiles/default
cat > ~/.config/jarvis-assistant/profiles/default/spotify-credentials.json <<'EOF'
{
  "client_id": "YOUR_CLIENT_ID",
  "client_secret": "YOUR_CLIENT_SECRET",
  "redirect_uri": "http://127.0.0.1:8080/callback"
}
EOF
```

4. Authorize once:

```bash
make spotify-auth
make spotify-status
```

Playback defaults to this PC's Spotify desktop app (launched automatically if needed). A registered device is still required for the Web API.

## Google TV

Control a Google TV / Android TV on the same LAN (Ethernet or Wi‑Fi — both fine) via the Android TV Remote protocol. No ADB or developer mode. Voice can: open apps (`tv_launch_app`), open a movie/series search in Stremio by title (`tv_stremio_play` — Stremio matches; IMDb ids open detail), Home, Back, power toggle, and status.

1. Note the TV IP (Settings → Network) while this PC is on the **same network**.
2. Install deps if needed: `make install`
3. Pair once (PIN appears on the TV):

```bash
make tv-pair
# or: make tv-pair HOST=192.168.1.50
make tv-status
```

Certs and host are stored under `~/.config/jarvis-assistant/` (`tv.json`, `tv-cert.pem`, `tv-key.pem`). Restart Jarvis after pairing so TV tools load.

Known app aliases include `stremio`, `youtube`, `netflix`, `spotify`, `disney`, `prime` (deep links — package IDs alone are unreliable on Google TV). You can also pass a raw deep link or package name.

## Speech stack

| Stage | Stack |
|---|---|
| Wake word | **openWakeWord 0.4.0** — “Hey Jarvis”; pretrained models ship in-package |
| STT | **faster-whisper** locally (`medium`, auto English/Spanish) |
| Identity | ECAPA speaker embedding + cosine threshold + auth session |
| Fast path | MiniLM semantic router → allowlisted actions |
| Slow path | Ollama `qwen3:4b-instruct` + tools |
| TTS | Piper |

List allowlisted actions:

```bash
.venv/bin/python jarvis.py --list-actions
```

Examples: unlock / lock session, open apps (fast-path for a few known ones; otherwise agent discovery via system tools), volume / mute, Spotify controls, plus agent tools (weather, calendar, web search, OS control, computer control).

## Process model

| File | Role |
|---|---|
| `jarvis.log` | Runtime log (`make logs`) |
| `.jarvis.pid` | Background PID for `status` / `stop` / `restart` |

## Security model

- Wake word, STT, and speaker verification run **locally**.
- Transcription never becomes arbitrary shell.
- Dangerous actions can require a fresh voice check even inside an open session.
- OS control opens apps via discovered launch commands behind argv allowlists (`shell=False`) — not a free shell agent.
- Computer control prefers accessibility / UI trees; vision (`qwen3-vl`) is used for visual clicks and screen explanation (`computer_inspect`), not as the default for every UI action.

```text
Mic → Hey Jarvis → Whisper → speaker gate → router
        → allowlist action
        → or agent + tools (never free-form shell)
```

## Docs

| Doc | Contents |
|---|---|
| [TECHNICAL.md](TECHNICAL.md) | Full architecture |
| [INFERENCE_STRATEGY.md](INFERENCE_STRATEGY.md) | Few-inference design and energy scale |
| [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) | Accepted MVP tradeoffs |
