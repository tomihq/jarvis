# jarvis-web

Local React interface for Jarvis. It shows the assistant's status and conversation and lets you type messages.

Finish the [Jarvis quick start](../../README.md#quick-start) first. With Node.js and npm installed, run these commands from the repository root.

```bash
make start
npm --prefix clients/jarvis-web ci
npm --prefix clients/jarvis-web run dev
```

Open `http://127.0.0.1:5173`. Vite forwards `/ws` and `/api` to Jarvis.

The orb follows `state` events (`idle`, `listening`, `thinking`, `speaking`, `cancelling`). Text goes out as `user_text`. Stop sends `stop`. Voice / Both / Text sends `set_mode`.

Weather, Spotify, and the hand scene stay on the current HUD (`make ui`) until a later pass.
