# jarvis-web

Local React screen for the Jarvis daemon. Same brain as the microphone and the terminal: this app only renders presence, the conversation, and a place to type.

```bash
make start    # Python core, WebSocket on 127.0.0.1:8765
make web      # this screen at http://127.0.0.1:5173
```

Vite forwards `/ws` and `/api` to the daemon, so the browser stays on one local address.

The orb follows `state` events (`idle`, `listening`, `thinking`, `speaking`, `cancelling`). Text goes out as `user_text`. Stop sends `stop`. Voice / Both / Text sends `set_mode`.

Weather, Spotify, and the hand scene stay on the current HUD (`make ui`) until a later pass.
