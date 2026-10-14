"""Google TV / Android TV Remote protocol v2 control."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Callable

import config
from config import (
    TV_CLIENT_NAME,
    ensure_dirs,
)

NOT_CONFIGURED_MSG = (
    "Google TV isn't paired yet.\n"
    "  1. Put this PC and the TV on the same LAN (Wi‑Fi or Ethernet).\n"
    "  2. Note the TV IP (Settings → Network).\n"
    "  3. Run: make tv-pair"
)

# Alias → launch target. Prefer deep links: package IDs become
# market://launch?id=… which many Google TVs reject after a Play change.
APP_ALIASES: dict[str, str] = {
    "stremio": "stremio://",
    "streamio": "stremio://",  # common STT misspelling
    "youtube": "https://www.youtube.com",
    "netflix": "netflix://",
    "spotify": "https://open.spotify.com",
    "disney": "https://www.disneyplus.com",
    "disney+": "https://www.disneyplus.com",
    "prime": "https://app.primevideo.com",
    "prime video": "https://app.primevideo.com",
}

_PACKAGE_RE = re.compile(r"^[a-zA-Z][\w]*(\.[a-zA-Z][\w]*)+$")
_IMDB_RE = re.compile(r"^tt\d+$", re.IGNORECASE)


def _require_lib():
    try:
        from androidtvremote2 import (
            AndroidTVRemote,
            CannotConnect,
            ConnectionClosed,
            InvalidAuth,
        )
    except ImportError as exc:
        raise RuntimeError(
            "Google TV dependency missing. Run: make install"
        ) from exc
    return AndroidTVRemote, CannotConnect, ConnectionClosed, InvalidAuth


def is_configured() -> bool:
    return (
        config.TV_CONFIG.exists()
        and config.TV_CERT.exists()
        and config.TV_KEY.exists()
        and bool(_load_host())
    )


def _load_host() -> str:
    if not config.TV_CONFIG.exists():
        return ""
    try:
        data = json.loads(config.TV_CONFIG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(data.get("host", "")).strip()


def _load_name() -> str:
    if not config.TV_CONFIG.exists():
        return ""
    try:
        data = json.loads(config.TV_CONFIG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(data.get("name", "")).strip()


def _save_config(host: str, name: str = "", mac: str = "") -> None:
    ensure_dirs()
    payload = {"host": host.strip()}
    if name:
        payload["name"] = name
    if mac:
        payload["mac"] = mac
    config.TV_CONFIG.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
    )


def resolve_app(app: str) -> str:
    """Map a friendly name or package/URL to a launch target."""
    raw = (app or "").strip()
    if not raw:
        raise ValueError("App name is empty.")
    key = raw.lower()
    if key in APP_ALIASES:
        return APP_ALIASES[key]
    # Already a deep link / URL / scheme
    if "://" in raw or raw.startswith("market:"):
        return raw
    if _PACKAGE_RE.match(raw):
        return raw
    raise ValueError(
        f"Unknown TV app {raw!r}. Use an alias "
        f"({', '.join(sorted(APP_ALIASES))}) or a package name "
        f"like com.stremio.one."
    )


def _run(coro):
    return asyncio.run(coro)


def _make_remote(host: str):
    AndroidTVRemote, *_ = _require_lib()
    return AndroidTVRemote(
        TV_CLIENT_NAME,
        str(config.TV_CERT),
        str(config.TV_KEY),
        host,
    )


async def _connect(remote) -> None:
    _, CannotConnect, ConnectionClosed, InvalidAuth = _require_lib()
    try:
        await remote.async_connect()
    except InvalidAuth as exc:
        raise RuntimeError(
            "TV rejected the certificate. Re-pair with: make tv-pair"
        ) from exc
    except (CannotConnect, ConnectionClosed) as exc:
        raise RuntimeError(
            f"Cannot reach Google TV at {remote.host}. "
            "Check that the TV is on and this PC is on the same LAN."
        ) from exc


async def _with_remote(action: Callable[[Any], Any]) -> Any:
    if not is_configured():
        raise RuntimeError(NOT_CONFIGURED_MSG)
    host = _load_host()
    remote = _make_remote(host)
    await remote.async_generate_cert_if_missing()
    await _connect(remote)
    try:
        result = action(remote)
        if asyncio.iscoroutine(result):
            result = await result
        # Brief pause so the buffered command flushes before disconnect.
        await asyncio.sleep(0.4)
        return result
    finally:
        remote.disconnect()


def pair(host: str | None = None) -> None:
    """Interactive pairing: PIN on the TV, then save host + certs."""
    ensure_dirs()
    host = (host or "").strip() or input(
        "Google TV IP address (same LAN as this PC): "
    ).strip()
    if not host:
        raise SystemExit("IP address is required.")

    async def _pair() -> None:
        _, CannotConnect, ConnectionClosed, InvalidAuth = _require_lib()
        remote = _make_remote(host)
        created = await remote.async_generate_cert_if_missing()
        if created:
            print(f"✓ Generated certs at {config.TV_CERT} / {config.TV_KEY}")

        name, mac = "", ""
        try:
            name, mac = await remote.async_get_name_and_mac()
            print(f"Found: {name} ({mac})")
        except Exception as exc:  # noqa: BLE001 — best-effort probe
            print(f"(Could not read TV name yet: {exc})")

        print("Starting pairing — check the TV for a 6-digit code.")
        try:
            await remote.async_start_pairing()
        except (CannotConnect, ConnectionClosed) as exc:
            raise SystemExit(
                f"Cannot reach {host} for pairing. "
                "Same LAN? TV awake? Ports 6466/6467 open?"
            ) from exc

        while True:
            code = input("Enter pairing code from TV: ").strip()
            if not code:
                continue
            try:
                await remote.async_finish_pairing(code)
                break
            except InvalidAuth:
                print("Invalid code — try again.")
            except ConnectionClosed:
                print("Connection closed — restarting pairing…")
                await remote.async_start_pairing()

        await _connect(remote)
        name = name or (remote.device_info or {}).get("name", "") or ""
        remote.disconnect()
        _save_config(host, name=str(name), mac=str(mac or ""))
        print(f"✓ Paired with {host}" + (f" ({name})" if name else ""))
        print(f"  Config: {config.TV_CONFIG}")

    _run(_pair())


def status() -> dict:
    """Return power / current-app snapshot from the TV."""

    def _read(remote) -> dict:
        info = remote.device_info or {}
        return {
            "ok": True,
            "host": remote.host,
            "name": _load_name() or info.get("name") or info.get("model"),
            "is_on": bool(remote.is_on),
            "current_app": remote.current_app or None,
            "device_info": dict(info) if info else {},
        }

    return _run(_with_remote(_read))


def launch_app(app: str) -> dict:
    """Open an app on the paired Google TV by alias, package, or URL."""
    target = resolve_app(app)

    def _launch(remote) -> dict:
        remote.send_launch_app_command(target)
        return {
            "ok": True,
            "action": "launch",
            "app": app.strip(),
            "target": target,
        }

    return _run(_with_remote(_launch))


def build_stremio_search_link(query: str) -> str:
    """Build a stremio:// search deep link — Stremio does the matching."""
    import urllib.parse

    q = (query or "").strip()
    if not q:
        raise ValueError("Search query is empty.")
    encoded = urllib.parse.quote(q, safe="")
    return f"stremio:///search?search={encoded}"


def build_stremio_deep_link(
    meta_id: str,
    media_type: str,
    *,
    season: int | None = None,
    episode: int | None = None,
    autoplay: bool = True,
) -> str:
    """Build a stremio:// detail deep link for Android TV (known IMDb ids)."""
    mid = (meta_id or "").strip()
    if not mid:
        raise ValueError("Missing IMDb / meta id.")
    kind = (media_type or "").strip().lower()
    if kind not in ("movie", "series"):
        raise ValueError(f"Unsupported media type: {media_type!r}")

    if kind == "series" and season is not None and episode is not None:
        video_id = f"{mid}:{int(season)}:{int(episode)}"
    else:
        video_id = mid

    link = f"stremio:///detail/{kind}/{mid}/{video_id}"
    if autoplay:
        link += "?autoPlay=true"
    return link


def _stremio_search_query(
    query: str,
    *,
    media_type: str | None = None,
    season: int | None = None,
    episode: int | None = None,
) -> str:
    """
    Pass the user's wording through; fold known type / episode into the
    search string. Stremio's /search deep link has no type filter — hints
    in the query text are the only way to bias movie vs series.
    """
    q = (query or "").strip()
    kind = (media_type or "").strip().lower()
    if kind in ("movie", "series"):
        # Avoid duplicating if the model already put it in query.
        tokens = set(re.findall(r"[a-z0-9]+", q.lower()))
        aliases = {"movie": {"movie", "movies", "film", "films"}}
        aliases["series"] = {"series", "show", "shows", "tv", "serie"}
        if not (tokens & aliases[kind]):
            q = f"{q} {kind}".strip()
    if season is not None and episode is not None:
        q = f"{q} S{int(season):02d}E{int(episode):02d}".strip()
    return q


def stremio_play(
    query: str,
    media_type: str | None = None,
    season: int | None = None,
    episode: int | None = None,
) -> dict:
    """
    Open a movie/series in Stremio on the TV.

    Free-text titles open Stremio's search UI with the full query (year,
    type hint, episode cues) so Stremio matches — Jarvis does not pick a
    catalog hit. Raw IMDb ids still open the detail page with autoplay.
    Choosing a stream still happens inside Stremio.
    """
    q = (query or "").strip()
    if not q:
        raise ValueError("Title query is empty.")

    # Known id → detail (only non-ambiguous path we resolve ourselves).
    if _IMDB_RE.match(q):
        kind = media_type if media_type in ("movie", "series") else "movie"
        target = build_stremio_deep_link(
            q, kind, season=season, episode=episode, autoplay=True
        )
        result = launch_app(target)
        result.update(
            {
                "action": "stremio_play",
                "mode": "detail",
                "query": q,
                "matched_id": q,
                "matched_type": kind,
                "matched_title": q,
                "target": target,
            }
        )
        return result

    search_q = _stremio_search_query(
        q, media_type=media_type, season=season, episode=episode
    )
    target = build_stremio_search_link(search_q)
    launched = launch_app(target)
    return {
        "ok": True,
        "action": "stremio_play",
        "mode": "search",
        "query": q,
        "search_query": search_q,
        "media_type": media_type,
        "season": season,
        "episode": episode,
        "target": target,
        "app": launched.get("app"),
    }


def home() -> dict:
    def _cmd(remote) -> dict:
        remote.send_key_command("HOME")
        return {"ok": True, "action": "home"}

    return _run(_with_remote(_cmd))


def back() -> dict:
    def _cmd(remote) -> dict:
        remote.send_key_command("BACK")
        return {"ok": True, "action": "back"}

    return _run(_with_remote(_cmd))


def power() -> dict:
    """Toggle TV power (same as the remote power key)."""

    def _cmd(remote) -> dict:
        was_on = bool(remote.is_on)
        remote.send_key_command("POWER")
        return {"ok": True, "action": "power", "was_on": was_on}

    return _run(_with_remote(_cmd))


def print_status() -> None:
    """CLI helper for `make tv-status`."""
    if not is_configured():
        print("○ Google TV no emparejado")
        print(f"  {NOT_CONFIGURED_MSG}")
        return
    print(f"✓ Google TV configurado ({_load_host()})")
    if _load_name():
        print(f"  name: {_load_name()}")
    print(f"  config: {config.TV_CONFIG}")
    try:
        snap = status()
        print(f"  is_on: {snap.get('is_on')}")
        print(f"  current_app: {snap.get('current_app')}")
    except Exception as exc:  # noqa: BLE001
        print(f"  (reachable? connect failed: {exc})")
