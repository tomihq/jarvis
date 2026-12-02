# Configure Jarvis

Start with the [quick start](../README.md#quick-start) before configuring a profile or integration.

## Model provider

New profiles start with Local Ollama. Run `make config` and choose **Model** to
change the model or provider. If Jarvis is running, apply the change with
`make restart`. Choose **Local Ollama** in the same menu to return to local inference.

- **Local Ollama** requires a running Ollama service. Download the model you chose
  with the `ollama pull` command shown by setup. The default is `llama3.1:8b`.
- **Cloud** requires the provider's HTTPS API base URL and a model that supports
  tool calling through the chat completions API. The provider can receive
  conversation history, profile and memory context, and tool results. Setup
  asks you to confirm and sends one synthetic message to verify the connection
  before saving. If verification fails, the previous configuration stays active.
  Jarvis stores an entered key in the Linux desktop keyring via `secret-tool`
  (`libsecret-tools` on Ubuntu). Alternatively, set `JARVIS_LLM_API_KEY` in the
  terminal that configures and starts Jarvis and press Enter at the key prompt.
  If the keyring locks during use, unlock it and retry the message.

## Profiles (`JARVIS_PROFILE`)

Jarvis keeps each owner’s data under
`~/.local/share/jarvis-assistant/profiles/<id>/` (voice, memory, tasks,
`config.json`, `personality.md`). OAuth credentials live under
`~/.config/jarvis-assistant/profiles/<id>/`. Shared caches (Piper voices,
SpeechBrain) stay at the assistant data root, not per profile.

Create a named profile with the setup wizard. Run the optional onboarding
command to set the owner's name, city, and timezone.

```bash
JARVIS_PROFILE=alice make setup
.venv/bin/python -m jarvis_cli onboard --profile alice --non-interactive \
  --name Alice --city "Buenos Aires" --timezone America/Argentina/Buenos_Aires

JARVIS_PROFILE=alice make chat   # If Chat was enabled
JARVIS_PROFILE=alice make start  # To start a voice-only setup
.venv/bin/python -m jarvis_cli print-config --profile alice
```

The default profile ID is `default`. Existing flat installs under
`~/.local/share/jarvis-assistant/voice` migrate to `profiles/default` on first use.
Run `make smoke-phase-0` to check profile isolation.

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

Certs and host are stored under `~/.config/jarvis-assistant/profiles/<id>/` (`tv.json`, `tv-cert.pem`, `tv-key.pem`). Restart Jarvis after pairing so TV tools load.

Known app aliases include `stremio`, `youtube`, `netflix`, `spotify`, `disney`, `prime` (deep links — package IDs alone are unreliable on Google TV). You can also pass a raw deep link or package name.
