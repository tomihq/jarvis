"""Spotify Web API playback control + HUD publish helpers."""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

from config import (
    SPOTIFY_CREDENTIALS,
    SPOTIFY_POLL_INTERVAL_SEC,
    SPOTIFY_REDIRECT_URI,
    SPOTIFY_SCOPES,
    SPOTIFY_TOKEN_CACHE,
    ensure_dirs,
)
from features.ui.events import bus

NOT_CONFIGURED_MSG = (
    "Spotify isn't connected yet.\n"
    "  1. Create an app at https://developer.spotify.com/dashboard\n"
    f"  2. Save credentials to {SPOTIFY_CREDENTIALS}\n"
    "  3. Redirect URI must be http://127.0.0.1:8080/callback\n"
    "  4. Run: make spotify-auth"
)

_PROGRESS_DRIFT_MS = 2500
_POST_MUTATION_SLEEP_SEC = 0.4


def _require_spotipy():
    try:
        import spotipy
        from spotipy.oauth2 import SpotifyOAuth
    except ImportError as exc:
        raise RuntimeError(
            "Spotify dependency missing. Run: make install"
        ) from exc
    return spotipy, SpotifyOAuth


def _prompt_and_save_credentials() -> None:
    ensure_dirs()
    print("Spotify Developer credentials are missing.")
    print("Create an app at: https://developer.spotify.com/dashboard")
    print("Add redirect URI: http://127.0.0.1:8080/callback")
    print()
    client_id = input("Client ID: ").strip()
    client_secret = input("Client Secret: ").strip()
    if not client_id or not client_secret:
        raise SystemExit("Client ID and Client Secret are required.")

    payload = {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": SPOTIFY_REDIRECT_URI,
    }
    SPOTIFY_CREDENTIALS.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"✓ Saved {SPOTIFY_CREDENTIALS}")


def _load_client_secrets() -> tuple[str, str, str]:
    client_id = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
    redirect = (
        os.environ.get("SPOTIFY_REDIRECT_URI", "").strip()
        or SPOTIFY_REDIRECT_URI
    )

    if SPOTIFY_CREDENTIALS.exists():
        data = json.loads(SPOTIFY_CREDENTIALS.read_text(encoding="utf-8"))
        client_id = client_id or str(data.get("client_id", "")).strip()
        client_secret = (
            client_secret or str(data.get("client_secret", "")).strip()
        )
        redirect = str(data.get("redirect_uri", redirect)).strip() or redirect

    if not client_id or not client_secret:
        raise FileNotFoundError(NOT_CONFIGURED_MSG)

    return client_id, client_secret, redirect


def is_configured() -> bool:
    if os.environ.get("SPOTIFY_CLIENT_ID") and os.environ.get(
        "SPOTIFY_CLIENT_SECRET"
    ):
        return True
    if not SPOTIFY_CREDENTIALS.exists():
        return False
    try:
        data = json.loads(SPOTIFY_CREDENTIALS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return bool(data.get("client_id") and data.get("client_secret"))


def authenticate() -> None:
    """Open the Spotify login page in the browser and wait for approval."""
    ensure_dirs()
    if not is_configured():
        _prompt_and_save_credentials()

    spotipy, SpotifyOAuth = _require_spotipy()
    client_id, client_secret, redirect = _load_client_secrets()

    # Local HTTP callback only works with an explicit loopback port
    # (spotipy opens the browser and catches the redirect).
    if "127.0.0.1" not in redirect and "localhost" not in redirect:
        redirect = SPOTIFY_REDIRECT_URI
    if ":8080" not in redirect and redirect.rstrip("/").endswith(
        ("127.0.0.1", "localhost")
    ):
        redirect = SPOTIFY_REDIRECT_URI

    auth = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect,
        scope=SPOTIFY_SCOPES,
        cache_path=str(SPOTIFY_TOKEN_CACHE),
        open_browser=True,
    )

    print("Opening Spotify authorization in your browser...")
    print("Approve access in the popup/tab, then return here.")
    # Force interactive auth even if a stale cache exists.
    token = auth.get_access_token(as_dict=False, check_cache=False)
    if not token:
        raise RuntimeError("Spotify authorization failed.")

    user = spotipy.Spotify(auth_manager=auth).current_user()
    display = (user or {}).get("display_name") or (user or {}).get("id") or "ok"
    print(f"✓ Spotify connected as {display}")
    print(f"  Token cache: {SPOTIFY_TOKEN_CACHE}")


def _client():
    spotipy, SpotifyOAuth = _require_spotipy()
    client_id, client_secret, redirect = _load_client_secrets()
    auth = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect,
        scope=SPOTIFY_SCOPES,
        cache_path=str(SPOTIFY_TOKEN_CACHE),
        open_browser=False,
    )
    if not auth.get_cached_token():
        raise RuntimeError(NOT_CONFIGURED_MSG)
    return spotipy.Spotify(auth_manager=auth)


def _empty_playback() -> dict[str, Any]:
    return {
        "active": False,
        "track_id": None,
        "title": None,
        "artists": None,
        "album": None,
        "album_art_url": None,
        "progress_ms": 0,
        "duration_ms": 0,
        "is_playing": False,
    }


def _normalize_playback(raw: dict | None) -> dict[str, Any]:
    if not raw or not raw.get("item"):
        return _empty_playback()

    item = raw["item"]
    artists = ", ".join(
        a.get("name", "") for a in (item.get("artists") or []) if a.get("name")
    )
    images = (item.get("album") or {}).get("images") or []
    art = images[0].get("url") if images else None

    return {
        "active": True,
        "track_id": item.get("id"),
        "title": item.get("name"),
        "artists": artists or None,
        "album": (item.get("album") or {}).get("name"),
        "album_art_url": art,
        "progress_ms": int(raw.get("progress_ms") or 0),
        "duration_ms": int(item.get("duration_ms") or 0),
        "is_playing": bool(raw.get("is_playing")),
    }


def publish_playback(snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(snapshot if snapshot is not None else get_now_playing())
    bus.set_spotify(payload)
    return payload


def get_now_playing() -> dict[str, Any]:
    """Return the current Spotify playback snapshot."""
    try:
        raw = _client().current_playback()
    except Exception as exc:
        return {**_empty_playback(), "error": str(exc)}
    return _normalize_playback(raw)


def _after_mutation() -> dict[str, Any]:
    time.sleep(_POST_MUTATION_SLEEP_SEC)
    return publish_playback(get_now_playing())


def next_track() -> dict[str, Any]:
    """Skip to the next Spotify track."""
    _client().next_track()
    return _after_mutation()


def previous_track() -> dict[str, Any]:
    """Skip to the previous Spotify track."""
    _client().previous_track()
    return _after_mutation()


def pause() -> dict[str, Any]:
    """Pause Spotify playback."""
    _client().pause_playback()
    return _after_mutation()


def resume() -> dict[str, Any]:
    """Resume Spotify playback."""
    _client().start_playback()
    return _after_mutation()

_VAGUE_PLAY_QUERIES = frozenset(
    {
        "music",
        "the music",
        "song",
        "the song",
        "a song",
        "something",
        "playback",
        "spotify",
    }
)


def play_search(query: str) -> dict[str, Any]:
    """Search Spotify for a track and start playing the best match."""
    q = (query or "").strip()
    if not q:
        return {**_empty_playback(), "error": "Empty search query"}

    if q.lower() in _VAGUE_PLAY_QUERIES:
        # "play the music" means resume, not search for "music".
        resume()
        return {"ok": True, "action": "resumed", "note": "Treated as resume"}

    sp = _client()
    results = sp.search(q=q, type="track", limit=1)
    tracks = ((results or {}).get("tracks") or {}).get("items") or []
    if not tracks:
        return {
            **_empty_playback(),
            "error": f"No Spotify tracks found for: {q}",
            "query": q,
        }

    track = tracks[0]
    uri = track.get("uri")
    if not uri:
        return {**_empty_playback(), "error": "Search result missing track URI"}

    try:
        sp.start_playback(uris=[uri])
    except Exception as exc:
        message = str(exc)
        if "NO_ACTIVE_DEVICE" in message or "Not found" in message:
            return {
                **_empty_playback(),
                "error": (
                    "No active Spotify device. Open Spotify on a phone/PC "
                    "and start playing something once, then try again."
                ),
                "query": q,
                "matched_title": track.get("name"),
            }
        raise

    snapshot = _after_mutation()
    snapshot["query"] = q
    snapshot["matched_title"] = track.get("name")
    artists = ", ".join(
        a.get("name", "") for a in (track.get("artists") or []) if a.get("name")
    )
    if artists:
        snapshot["matched_artists"] = artists
    return snapshot


def _meaningful_diff(prev: dict | None, cur: dict) -> bool:
    if prev is None:
        return True
    if bool(prev.get("active")) != bool(cur.get("active")):
        return True
    if prev.get("track_id") != cur.get("track_id"):
        return True
    if bool(prev.get("is_playing")) != bool(cur.get("is_playing")):
        return True

    published_at = prev.get("_published_at")
    cur_progress = int(cur.get("progress_ms") or 0)
    if published_at is not None and prev.get("is_playing"):
        expected = int(prev.get("progress_ms") or 0) + int(
            (time.time() - float(published_at)) * 1000
        )
        if abs(cur_progress - expected) >= _PROGRESS_DRIFT_MS:
            return True
    elif abs(cur_progress - int(prev.get("progress_ms") or 0)) >= _PROGRESS_DRIFT_MS:
        return True
    return False


class PlaybackPoller:
    """Poll Spotify now-playing and publish bus events on real changes."""

    def __init__(self, interval_sec: float = SPOTIFY_POLL_INTERVAL_SEC) -> None:
        self.interval_sec = interval_sec
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: dict[str, Any] | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        if not is_configured():
            print("[spotify] Poller skipped (not configured).")
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="jarvis-spotify-poller",
            daemon=True,
        )
        self._thread.start()
        print(f"[spotify] Poller started ({self.interval_sec:.1f}s).")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self.interval_sec):
            try:
                if not is_configured():
                    continue
                if not SPOTIFY_TOKEN_CACHE.exists():
                    continue
                cur = get_now_playing()
                if cur.get("error"):
                    continue
                if not _meaningful_diff(self._last, cur):
                    if self._last is not None and cur.get("is_playing"):
                        self._last = {
                            **self._last,
                            "progress_ms": cur.get("progress_ms"),
                            "_published_at": time.time(),
                        }
                    continue
                published = dict(cur)
                published["_published_at"] = time.time()
                ui_payload = {
                    k: v for k, v in published.items() if not k.startswith("_")
                }
                publish_playback(ui_payload)
                self._last = published
            except Exception as exc:
                print(f"[spotify] Poller error: {exc}")
