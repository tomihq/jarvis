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

CINEMETA_BASE = "https://v3-cinemeta.strem.io/catalog"
# Cinemeta is intermittently slow; retries beat a single short timeout.
_CINEMETA_TIMEOUT_SEC = 12.0
_CINEMETA_ATTEMPTS = 3
_MATCH_MIN_SCORE = 0.35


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


def _normalize_title(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _title_score(query: str, name: str) -> float:
    q = _normalize_title(query)
    n = _normalize_title(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    if n.startswith(q) or q.startswith(n):
        return 0.85
    if q in n or n in q:
        return 0.7
    q_tokens = set(q.split())
    n_tokens = set(n.split())
    if not q_tokens:
        return 0.0
    overlap = len(q_tokens & n_tokens) / len(q_tokens)
    return overlap * 0.65


def _is_transient_http_error(exc: BaseException) -> bool:
    import socket
    import urllib.error

    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return True
        msg = str(reason or exc).lower()
        return "timed out" in msg or "temporary failure" in msg
    return "timed out" in str(exc).lower()


def _parse_cinemeta_metas(data: dict, media_type: str) -> list[dict]:
    metas = data.get("metas") or []
    out: list[dict] = []
    for meta in metas:
        if not isinstance(meta, dict):
            continue
        mid = str(meta.get("imdb_id") or meta.get("id") or "").strip()
        if not mid:
            continue
        out.append(
            {
                "id": mid,
                "type": str(meta.get("type") or media_type),
                "name": str(meta.get("name") or ""),
                "releaseInfo": str(meta.get("releaseInfo") or ""),
                "poster": meta.get("poster"),
            }
        )
    return out


def _fetch_cinemeta(media_type: str, query: str) -> list[dict]:
    import time
    import urllib.error
    import urllib.parse
    import urllib.request

    encoded = urllib.parse.quote(query.strip())
    url = f"{CINEMETA_BASE}/{media_type}/top/search={encoded}.json"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "jarvis-assistant/1.0"},
    )
    last_exc: BaseException | None = None
    for attempt in range(_CINEMETA_ATTEMPTS):
        try:
            with urllib.request.urlopen(
                req, timeout=_CINEMETA_TIMEOUT_SEC
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return _parse_cinemeta_metas(data, media_type)
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            last_exc = exc
            if attempt + 1 >= _CINEMETA_ATTEMPTS or not _is_transient_http_error(
                exc
            ):
                raise
            time.sleep(0.4 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def _catalog_failure_message(errors: list[str]) -> str:
    joined = "; ".join(errors)
    if any("timed out" in e.lower() for e in errors):
        return (
            "title lookup timed out — Stremio's catalog was slow. "
            "Try again in a moment."
        )
    return f"Stremio catalog search failed: {joined}"


def search_stremio_catalog(
    query: str,
    media_type: str | None = None,
) -> list[dict]:
    """Search Cinemeta (Stremio catalog) for movies/series by title."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    q = (query or "").strip()
    if not q:
        raise ValueError("Search query is empty.")

    types: list[str]
    if media_type in ("movie", "series"):
        types = [media_type]
    else:
        types = ["movie", "series"]

    results: list[dict] = []
    errors: list[str] = []

    if len(types) == 1:
        try:
            results.extend(_fetch_cinemeta(types[0], q))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{types[0]}: {exc}")
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {
                pool.submit(_fetch_cinemeta, t, q): t for t in types
            }
            for fut in as_completed(futures):
                t = futures[fut]
                try:
                    results.extend(fut.result())
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{t}: {exc}")

    if not results and errors:
        raise RuntimeError(_catalog_failure_message(errors))

    ranked = sorted(
        results,
        key=lambda m: _title_score(q, m.get("name", "")),
        reverse=True,
    )
    # Dedupe by id keeping best score order
    seen: set[str] = set()
    unique: list[dict] = []
    for meta in ranked:
        mid = meta["id"]
        if mid in seen:
            continue
        seen.add(mid)
        unique.append(meta)
    return unique


def build_stremio_deep_link(
    meta_id: str,
    media_type: str,
    *,
    season: int | None = None,
    episode: int | None = None,
    autoplay: bool = True,
) -> str:
    """Build a stremio:// detail deep link for Android TV."""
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


def stremio_play(
    query: str,
    media_type: str | None = None,
    season: int | None = None,
    episode: int | None = None,
) -> dict:
    """
    Resolve a movie/series title via Cinemeta and open it in Stremio on the TV.

    Opens the Stremio detail page (and requests autoplay when supported).
    Choosing a stream / torrent still happens inside Stremio.
    """
    q = (query or "").strip()
    if not q:
        raise ValueError("Title query is empty.")

    # Allow raw IMDb ids.
    if _IMDB_RE.match(q):
        kind = media_type if media_type in ("movie", "series") else "movie"
        target = build_stremio_deep_link(
            q, kind, season=season, episode=episode, autoplay=True
        )
        result = launch_app(target)
        result.update(
            {
                "action": "stremio_play",
                "query": q,
                "matched_id": q,
                "matched_type": kind,
                "matched_title": q,
                "target": target,
            }
        )
        return result

    try:
        matches = search_stremio_catalog(q, media_type=media_type)
    except RuntimeError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "query": q,
        }
    if not matches:
        return {
            "ok": False,
            "error": f"No Stremio catalog match for {q!r}.",
            "query": q,
        }

    best = matches[0]
    score = _title_score(q, best.get("name", ""))
    if score < _MATCH_MIN_SCORE:
        return {
            "ok": False,
            "error": (
                f"Best match {best.get('name')!r} looks too weak "
                f"for {q!r} (score={score:.2f})."
            ),
            "query": q,
            "candidates": matches[:5],
        }

    kind = best.get("type") or "movie"
    if kind not in ("movie", "series"):
        kind = "movie"
    target = build_stremio_deep_link(
        best["id"],
        kind,
        season=season,
        episode=episode,
        autoplay=True,
    )
    launched = launch_app(target)
    return {
        "ok": True,
        "action": "stremio_play",
        "query": q,
        "matched_title": best.get("name"),
        "matched_id": best["id"],
        "matched_type": kind,
        "matched_year": best.get("releaseInfo") or None,
        "match_score": round(score, 3),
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
