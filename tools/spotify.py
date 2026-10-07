"""Spotify Web API playback control + HUD publish helpers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from typing import Any

import config
from config import (
    SPOTIFY_POLL_INTERVAL_SEC,
    SPOTIFY_REDIRECT_URI,
    SPOTIFY_SCOPES,
    ensure_dirs,
)
from features.ui.events import bus

NOT_CONFIGURED_MSG = (
    "Spotify isn't connected yet.\n"
    "  1. Create an app at https://developer.spotify.com/dashboard\n"
    f"  2. Save credentials to {config.SPOTIFY_CREDENTIALS}\n"
    "  3. Redirect URI must be http://127.0.0.1:8080/callback\n"
    "  4. Run: make spotify-auth"
)

_NO_DEVICE_MSG = (
    "No Spotify device on this PC. Open the Spotify desktop app "
    "(or start it once), then try again."
)

_RESTRICTION_MSG = (
    "Spotify blocked skip/previous here (no adjacent track in this "
    "context, or Free-account limits)."
)

_PROGRESS_DRIFT_MS = 2500
_POST_MUTATION_SLEEP_SEC = 0.4
_DEVICE_WAIT_SEC = 10.0
_DEVICE_POLL_SEC = 0.75
_SEARCH_LIMIT = 10
_MATCH_MIN_SCORE = 0.28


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
    config.SPOTIFY_CREDENTIALS.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"✓ Saved {config.SPOTIFY_CREDENTIALS}")


def _load_client_secrets() -> tuple[str, str, str]:
    client_id = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
    redirect = (
        os.environ.get("SPOTIFY_REDIRECT_URI", "").strip()
        or SPOTIFY_REDIRECT_URI
    )

    if config.SPOTIFY_CREDENTIALS.exists():
        data = json.loads(config.SPOTIFY_CREDENTIALS.read_text(encoding="utf-8"))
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
    if not config.SPOTIFY_CREDENTIALS.exists():
        return False
    try:
        data = json.loads(config.SPOTIFY_CREDENTIALS.read_text(encoding="utf-8"))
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
        cache_path=str(config.SPOTIFY_TOKEN_CACHE),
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
    print(f"  Token cache: {config.SPOTIFY_TOKEN_CACHE}")


def _client():
    spotipy, SpotifyOAuth = _require_spotipy()
    client_id, client_secret, redirect = _load_client_secrets()
    auth = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect,
        scope=SPOTIFY_SCOPES,
        cache_path=str(config.SPOTIFY_TOKEN_CACHE),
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


def _list_devices(sp) -> list[dict[str, Any]]:
    try:
        raw = sp.devices() or {}
    except Exception:
        return []
    return [d for d in (raw.get("devices") or []) if isinstance(d, dict)]


def _pick_preferred_device(devices: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Prefer an active Computer, then any Computer, then any active/available device."""
    if not devices:
        return None

    def _usable(d: dict[str, Any]) -> bool:
        return bool(d.get("id"))

    computers = [
        d
        for d in devices
        if _usable(d) and str(d.get("type") or "").lower() == "computer"
    ]
    others = [d for d in devices if _usable(d) and d not in computers]

    for pool in (computers, others):
        for d in pool:
            if d.get("is_active"):
                return d
        if pool:
            return pool[0]
    return None


def _launch_spotify_desktop() -> bool:
    """Best-effort launch of the local Spotify client so it appears as a device."""
    candidates = (
        ["spotify"],
        ["flatpak", "run", "com.spotify.Client"],
        ["snap", "run", "spotify"],
        ["xdg-open", "spotify:"],
    )
    for cmd in candidates:
        if not shutil.which(cmd[0]):
            continue
        try:
            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except OSError:
            continue
    return False


def _is_no_active_device_error(exc: BaseException) -> bool:
    message = str(exc).lower()
    return (
        "no active device" in message
        or "no_active_device" in message
        or "device not found" in message
    )


def _is_restriction_error(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "restriction violated" in message or (
        "403" in message and "restriction" in message
    )


def _playback_target_for_track(track: dict[str, Any]) -> dict[str, Any]:
    """
    Prefer album context + offset so next/previous have a real queue.

    Playing a lone track URI works, but Spotify then often 403s skip/prev
    with "Restriction violated" because there is no adjacent track.
    """
    uri = track.get("uri")
    if not uri:
        raise ValueError("Search result missing track URI")
    album_uri = (track.get("album") or {}).get("uri")
    if album_uri:
        return {"context_uri": str(album_uri), "offset": {"uri": str(uri)}}
    return {"uris": [str(uri)]}


def ensure_device(sp=None, *, launch_if_missing: bool = True) -> str | None:
    """
    Resolve a playback device_id, defaulting to this PC's Computer device.

    If Spotify isn't registered yet, optionally launch the desktop app and wait
    briefly for it to show up in /me/player/devices.
    """
    client = sp or _client()
    picked = _pick_preferred_device(_list_devices(client))
    if picked:
        return str(picked["id"])

    if not launch_if_missing:
        return None
    if not _launch_spotify_desktop():
        return None

    deadline = time.time() + _DEVICE_WAIT_SEC
    while time.time() < deadline:
        time.sleep(_DEVICE_POLL_SEC)
        picked = _pick_preferred_device(_list_devices(client))
        if picked:
            return str(picked["id"])
    return None


def _start_on_device(
    sp,
    *,
    uris: list[str] | None = None,
    context_uri: str | None = None,
    offset: dict[str, Any] | None = None,
) -> None:
    """Start/resume playback on the preferred PC device when possible."""
    device_id = ensure_device(sp)
    if not device_id:
        raise RuntimeError(_NO_DEVICE_MSG)

    kwargs: dict[str, Any] = {"device_id": device_id}
    if context_uri is not None:
        kwargs["context_uri"] = context_uri
    if uris is not None:
        kwargs["uris"] = uris
    if offset is not None:
        kwargs["offset"] = offset

    try:
        sp.start_playback(**kwargs)
        return
    except Exception as exc:
        if not _is_no_active_device_error(exc):
            raise

    # Inactive Computer often needs an explicit transfer first.
    try:
        sp.transfer_playback(device_id, force_play=False)
    except Exception:
        pass
    try:
        sp.start_playback(**kwargs)
    except Exception as exc:
        if _is_no_active_device_error(exc):
            raise RuntimeError(_NO_DEVICE_MSG) from exc
        raise


def next_track() -> dict[str, Any]:
    """Skip to the next Spotify track."""
    sp = _client()
    device_id = ensure_device(sp)
    try:
        sp.next_track(device_id=device_id) if device_id else sp.next_track()
    except Exception as exc:
        if _is_no_active_device_error(exc):
            return {**_empty_playback(), "error": _NO_DEVICE_MSG}
        if _is_restriction_error(exc):
            print(f"[spotify] next blocked: {_RESTRICTION_MSG}")
            return publish_playback(get_now_playing())
        raise
    return _after_mutation()


def previous_track() -> dict[str, Any]:
    """Skip to the previous Spotify track."""
    sp = _client()
    device_id = ensure_device(sp)
    try:
        (
            sp.previous_track(device_id=device_id)
            if device_id
            else sp.previous_track()
        )
    except Exception as exc:
        if _is_no_active_device_error(exc):
            return {**_empty_playback(), "error": _NO_DEVICE_MSG}
        if _is_restriction_error(exc):
            print(f"[spotify] previous blocked: {_RESTRICTION_MSG}")
            return publish_playback(get_now_playing())
        raise
    return _after_mutation()


def pause() -> dict[str, Any]:
    """Pause Spotify playback."""
    sp = _client()
    device_id = ensure_device(sp, launch_if_missing=False)
    try:
        sp.pause_playback(device_id=device_id) if device_id else sp.pause_playback()
    except Exception as exc:
        if _is_no_active_device_error(exc):
            return {**_empty_playback(), "error": _NO_DEVICE_MSG}
        raise
    return _after_mutation()


def resume() -> dict[str, Any]:
    """Resume Spotify playback."""
    sp = _client()
    try:
        _start_on_device(sp)
    except RuntimeError as exc:
        return {**_empty_playback(), "error": str(exc)}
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


def _track_artists(track: dict[str, Any]) -> str:
    return ", ".join(
        a.get("name", "") for a in (track.get("artists") or []) if a.get("name")
    )


def _track_label(track: dict[str, Any]) -> str:
    title = (track.get("name") or "").strip() or "Unknown"
    artists = _track_artists(track)
    return f"{title} by {artists}" if artists else title


def _rank_tracks_by_query(
    query: str, tracks: list[dict[str, Any]]
) -> tuple[dict[str, Any], float] | None:
    """Pick the Spotify candidate closest to the user query (cosine on MiniLM)."""
    if not tracks:
        return None
    if len(tracks) == 1:
        return tracks[0], 1.0

    from agents.intent_router import get_embedding_model
    import numpy as np

    labels = [_track_label(t) for t in tracks]
    model = get_embedding_model()
    query_vec = model.encode(
        query,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    cand_vecs = model.encode(
        labels,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    scores = cand_vecs @ query_vec
    best_i = int(np.argmax(scores))
    best_score = float(scores[best_i])
    ranked = sorted(
        (
            (float(scores[i]), labels[i])
            for i in range(len(labels))
        ),
        reverse=True,
    )
    top = ", ".join(f"{s:.2f}:{lab}" for s, lab in ranked[:3])
    print(f"[spotify] rank query={query!r} top=[{top}]")
    return tracks[best_i], best_score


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
    results = sp.search(q=q, type="track", limit=_SEARCH_LIMIT)
    tracks = ((results or {}).get("tracks") or {}).get("items") or []
    if not tracks:
        return {
            **_empty_playback(),
            "error": f"No Spotify tracks found for: {q}",
            "query": q,
        }

    ranked = _rank_tracks_by_query(q, tracks)
    assert ranked is not None
    track, match_score = ranked
    if match_score < _MATCH_MIN_SCORE:
        return {
            **_empty_playback(),
            "error": (
                f"No close Spotify match for: {q} "
                f"(best was {_track_label(track)} @ {match_score:.2f})"
            ),
            "query": q,
            "matched_title": track.get("name"),
            "matched_artists": _track_artists(track) or None,
            "match_score": match_score,
        }

    try:
        target = _playback_target_for_track(track)
    except ValueError as exc:
        return {**_empty_playback(), "error": str(exc)}

    try:
        _start_on_device(sp, **target)
    except RuntimeError as exc:
        return {
            **_empty_playback(),
            "error": str(exc),
            "query": q,
            "matched_title": track.get("name"),
            "match_score": match_score,
        }

    snapshot = _after_mutation()
    snapshot["query"] = q
    snapshot["matched_title"] = track.get("name")
    snapshot["match_score"] = match_score
    artists = _track_artists(track)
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
                if not config.SPOTIFY_TOKEN_CACHE.exists():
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
