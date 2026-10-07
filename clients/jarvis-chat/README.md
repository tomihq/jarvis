# jarvis-chat (Go)

Terminal TUI for the Jarvis **daemon**. Not a second brain — same Python core as the mic.

```
make start      # Python brain: agent + voice + WS :8765
make chat       # this Go TUI (alias: make chat-go)
```

- Sends `user_text` over the UI websocket
- Streams `transcript_*` events into the tty
- Sets mode `both` on connect so voice and text share `InputChannel` (one turn at a time)

```bash
./bin/jarvis-chat
./bin/jarvis-chat -ws ws://127.0.0.1:8765/ws
/mode text|voice|both
```
