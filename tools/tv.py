"""Google TV / Android TV Remote protocol v2 control."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Callable

from config import (
    TV_CERT,
    TV_CLIENT_NAME,
    TV_CONFIG,
    TV_KEY,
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
        TV_CONFIG.exists()
        and TV_CERT.exists()
        and TV_KEY.exists()
        and bool(_load_host())
    )


def _load_host() -> str:
    if not TV_CONFIG.exists():
        return ""
    try:
        data = json.loads(TV_CONFIG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(data.get("host", "")).strip()


def _load_name() -> str:
    if not TV_CONFIG.exists():
        return ""
    try:
        data = json.loads(TV_CONFIG.read_text(encoding="utf-8"))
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
    TV_CONFIG.write_text(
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
        str(TV_CERT),
        str(TV_KEY),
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
            print(f"✓ Generated certs at {TV_CERT} / {TV_KEY}")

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
        print(f"  Config: {TV_CONFIG}")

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
    print(f"  config: {TV_CONFIG}")
    try:
        snap = status()
        print(f"  is_on: {snap.get('is_on')}")
        print(f"  current_app: {snap.get('current_app')}")
    except Exception as exc:  # noqa: BLE001
        print(f"  (reachable? connect failed: {exc})")
