"""Two different browser intents.

Opening the browser launches the application and stops.
Using the browser does something in it (a page, a search, a Twitch
stream). Starting the app, when needed, is part of that action —
it is not the thing the user asked for.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import Literal
from urllib.parse import quote, urlparse

_CANDIDATES: dict[str, tuple[str, ...]] = {
    "brave": ("brave-browser", "brave", "brave-browser-stable"),
    "firefox": ("firefox", "firefox-esr"),
    "chrome": (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
    ),
}

_LABELS = {
    "brave": "Brave",
    "firefox": "Firefox",
    "chrome": "Chrome",
}

_ALIASES = {
    "brave": "brave",
    "brave browser": "brave",
    "brave-browser": "brave",
    "firefox": "firefox",
    "chrome": "chrome",
    "google chrome": "chrome",
    "google-chrome": "chrome",
    "chromium": "chrome",
}

_ACTIONS = {
    "page": "page",
    "url": "page",
    "open_page": "page",
    "search": "search",
    "web_search": "search",
    "twitch": "twitch",
    "stream": "twitch",
}

_SPANISH = re.compile(
    r"[áéíóúñ¿¡]|\b("
    r"pon[eé]|abr[ií]|abre|abrir|busca|busc[aá]|navegador|"
    r"en\s+twitch|el\s+stream"
    r")\b",
    re.IGNORECASE,
)

BrowserAction = Literal["page", "search", "twitch"]


def _which(name: str) -> str | None:
    return shutil.which(name)


def _spawn(argv: list[str]) -> int:
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        shell=False,
    )
    return proc.pid


def _window_ids() -> set[int]:
    try:
        from system.window_x11 import X11Presenter, session_is_x11

        if not session_is_x11():
            return set()
        return X11Presenter().client_window_ids()
    except Exception:
        return set()


def _present(pid: int, argv: list[str], before_ids: set[int]) -> dict:
    try:
        from system.window_x11 import present_launched_app

        return present_launched_app(pid, argv, before_ids=before_ids)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _spanish(text: str) -> bool:
    return bool(_SPANISH.search(text or ""))


def _normalize_browser(name: str | None) -> str | None:
    if name is None:
        return None
    key = re.sub(r"\s+", " ", str(name).strip().lower().replace("_", " "))
    if not key:
        return None
    return _ALIASES.get(key)


def _normalize_action(action: str | None) -> str | None:
    key = re.sub(r"[\s-]+", "_", str(action or "").strip().lower())
    return _ACTIONS.get(key)


def twitch_search(name: str) -> tuple[str, str]:
    """Twitch search URL for a username, plus the name as the user said it."""
    raw = str(name or "").strip().lstrip("@")
    if not raw:
        raise ValueError("empty")
    return f"https://www.twitch.tv/search?term={quote(raw)}", raw


def _http_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("not a web page")
    if any(ch in raw for ch in ("\n", "\r", "\x00")):
        raise ValueError("not a web page")
    return raw


def _first_binary(names: tuple[str, ...]) -> str | None:
    for name in names:
        found = _which(name)
        if found:
            return found
    return None


def _resolve_argv(
    browser: str | None,
    url: str | None,
) -> tuple[list[str], str]:
    """Argv that opens ``url`` (or just the app) and a short label."""
    named = _normalize_browser(browser)
    if browser and str(browser).strip() and named is None:
        raise ValueError("unknown browser")

    if named:
        binary = _first_binary(_CANDIDATES[named])
        if not binary:
            raise FileNotFoundError(named)
        argv = [binary] if not url else [binary, url]
        return argv, _LABELS[named]

    if url:
        xdg = _which("xdg-open")
        if xdg:
            return [xdg, url], "the browser"
        for key in ("brave", "firefox", "chrome"):
            binary = _first_binary(_CANDIDATES[key])
            if binary:
                return [binary, url], _LABELS[key]
        raise FileNotFoundError("browser")

    for key in ("brave", "firefox", "chrome"):
        binary = _first_binary(_CANDIDATES[key])
        if binary:
            return [binary], _LABELS[key]
    raise FileNotFoundError("browser")


def _speech(
    *,
    spanish: bool,
    ok: bool,
    label: str,
    mode: str,
    display: str,
    error: str = "",
) -> str:
    browser = label if label not in {"", "the browser"} else ""
    if not ok:
        if error == "unknown browser":
            if spanish:
                return "No sé cuál navegador."
            return "I couldn't tell which browser you meant."
        if error == "unknown action":
            if spanish:
                return "No sé qué hacer en el navegador."
            return "I don't know what to do in the browser."
        if error == "empty":
            if mode == "twitch":
                if spanish:
                    return "¿A quién busco en Twitch?"
                return "Who should I look up on Twitch?"
            if spanish:
                return "¿Qué busco?"
            return "What should I look up?"
        if error == "not a web page":
            if spanish:
                return "Esa no es una página que pueda abrir."
            return "That isn't a page I can open."
        if spanish:
            if browser:
                return f"No pude abrir {browser}. No está disponible ahora."
            return "No pude usar el navegador."
        if browser:
            return f"I couldn't open {browser} — it isn't available right now."
        return "I couldn't use the browser."

    if mode == "twitch":
        if spanish:
            return f"Busqué el stream en vivo de {display} en Twitch."
        return f"Searching Twitch for {display}'s live stream."
    if mode == "web_search":
        if spanish:
            return f'Busqué "{display}" en el navegador.'
        return f'Searching for "{display}" in the browser.'
    if mode == "url":
        return "Abrí esa página." if spanish else "Opened that page."
    if spanish:
        return f"Abrí {browser}." if browser else "Abrí el navegador."
    return f"Opened {browser}." if browser else "Opened the browser."


def _launch(
    *,
    browser: str | None,
    url: str | None,
    mode: str,
    display: str,
    spanish: bool,
) -> dict:
    try:
        argv, label = _resolve_argv(browser, url)
    except FileNotFoundError as exc:
        missing = str(exc).strip() or "browser"
        label = _LABELS.get(missing, "")
        speech = _speech(
            spanish=spanish,
            ok=False,
            label=label,
            mode=mode,
            display=display,
        )
        return {
            "ok": False,
            "error": speech,
            "speech": speech,
            "browser": label or missing,
            "mode": mode,
        }
    except ValueError as exc:
        code = str(exc) or "not a web page"
        speech = _speech(
            spanish=spanish,
            ok=False,
            label="",
            mode=mode,
            display=display,
            error=code,
        )
        return {"ok": False, "error": speech, "speech": speech, "mode": mode}

    before = _window_ids()
    try:
        pid = _spawn(argv)
    except OSError:
        speech = _speech(
            spanish=spanish,
            ok=False,
            label=label if label != "the browser" else "",
            mode=mode,
            display=display,
        )
        return {
            "ok": False,
            "error": speech,
            "speech": speech,
            "browser": label,
            "mode": mode,
        }

    presented = _present(pid, argv, before)
    speech = _speech(
        spanish=spanish,
        ok=True,
        label=label,
        mode=mode,
        display=display,
    )
    return {
        "ok": True,
        "speech": speech,
        "url": url or "",
        "mode": mode,
        "browser": label,
        "argv": argv,
        "pid": pid,
        "presented": presented,
    }


def browser_open(browser: str | None = None) -> dict:
    """
    Launch the browser application and stop.

    Use only when the user asked to open the browser itself
    ("open Brave", "abrí el navegador") and did not ask for a page,
    a search, or a stream. This does not navigate.

    To do something in the browser, call browser_use instead.
    Do not use execute for the browser, and do not set a reminder.

    Args:
        browser: brave, firefox, or chrome when they named one.
            Omit to open the usual browser.
    """
    from tools.turn_context import turn_user_text

    return _launch(
        browser=browser,
        url=None,
        mode="app",
        display="",
        spanish=_spanish(turn_user_text()),
    )


def browser_use(
    action: BrowserAction,
    target: str,
    browser: str | None = None,
) -> dict:
    """
    Do something in the browser. This is not "open the browser".

    The host starts the browser if it has to, then does the action.
    Do not also call browser_open. Do not use execute, computer
    clicks, reminders, or memory.

    Twitch means: go to Twitch and search that person's live stream.
    Pass the username they said (example: target="MattGael").

    Args:
        action: page, search, or twitch.
        target: The page URL, the search text, or the Twitch username.
        browser: brave, firefox, or chrome only when they named one.
    """
    from tools.turn_context import turn_user_text

    spanish = _spanish(turn_user_text())
    kind = _normalize_action(str(action))
    if kind is None:
        speech = _speech(
            spanish=spanish,
            ok=False,
            label="",
            mode="app",
            display="",
            error="unknown action",
        )
        return {"ok": False, "error": speech, "speech": speech}

    raw = str(target or "").strip()
    try:
        if kind == "twitch":
            url, display = twitch_search(raw)
            mode = "twitch"
        elif kind == "page":
            url = _http_url(raw)
            display = ""
            mode = "url"
        else:
            if not raw:
                raise ValueError("empty")
            if len(raw) > 200:
                raw = raw[:200]
            url = "https://duckduckgo.com/?q=" + quote(raw)
            display = raw
            mode = "web_search"
    except ValueError as exc:
        code = str(exc) or "not a web page"
        speech = _speech(
            spanish=spanish,
            ok=False,
            label="",
            mode="twitch" if kind == "twitch" else "web_search",
            display="",
            error=code,
        )
        return {"ok": False, "error": speech, "speech": speech, "mode": kind}

    result = _launch(
        browser=browser,
        url=url,
        mode=mode,
        display=display,
        spanish=spanish,
    )
    if kind == "twitch":
        result["twitch"] = display
    elif kind == "search":
        result["query"] = display
    return result
