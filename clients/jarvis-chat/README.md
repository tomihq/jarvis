# jarvis-chat (Go)

Terminal TUI for the Jarvis **daemon**. Not a second brain — same Python core as the mic.

```
make chat       # starts the core if needed, then opens this TUI
make start      # Python brain alone: agent + voice + WS :8765
make chat       # this Go TUI (alias: make chat-go)
```

- Sends `user_text` over the UI websocket
- Streams `transcript_*` events into the tty
- Sets mode `both` on connect so voice and text share `InputChannel` (one turn at a time)
- Slash **addons** (`/` autocomplete menu): local shell commands that do not go through the LLM

```bash
./bin/jarvis-chat
./bin/jarvis-chat -ws ws://127.0.0.1:8765/ws
```

### Slash addons

Type `/` for the autocomplete menu (↑↓, tab complete, enter run).

| Command | What it does |
|---------|----------------|
| `/help` | List addons |
| `/clear` | Clear the local transcript feed |
| `/weather` | Home-city temp via daemon `GET /api/weather` |
| `/mode <voice\|text\|both>` | Switch input mode |
| `/status` | Session / mode / busy snapshot |
| `/quit` | Leave the shell |

New client-only commands register in `addons/` (`Default()` / `Register`).

