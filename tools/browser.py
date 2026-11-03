"""Launch a browser window.

This is infrastructure. Search, reading, and the decision to
investigate live in other tools. Callers here have already decided
the person should see a window: the browser itself, a page, a search
in front of them, or a Twitch lookup. This module does not keep a
catalog of sites and does not read the utterance. It opens the https
URL, query, or username the caller already resolved.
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

# Binary names on this machine. Not a guess about the user's sentence.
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

# twitch/stream still launch a lookup if a caller sends them.
# The tool the model should use for a stream is twitch_watch.
BrowserAction = Literal["page", "search"]

_NEEDS_URL = (
    "target must be an https URL you already resolved. "
    "Decide the address yourself, or web_search, then call "
    "browser_use again with that URL. Do not ask the user "
    "which site or which browser."
)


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


def _family(name: str | None) -> str | None:
    key = re.sub(r"\s+", " ", str(name or "").strip().lower().replace("_", " "))
    if not key:
        return None
    return _ALIASES.get(key)


def _normalize_action(action: str | None) -> str | None:
    key = re.sub(r"[\s-]+", "_", str(action or "").strip().lower())
    return _ACTIONS.get(key)


def twitch_search(name: str) -> tuple[str, str]:
    """Search URL for a username the model already identified."""
    raw = str(name or "").strip().lstrip("@")
    if not raw:
        raise ValueError("needs_target")
    return f"https://www.twitch.tv/search?term={quote(raw)}", raw


def _http_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("needs_url")
    if any(ch in raw for ch in ("\n", "\r", "\x00")):
        raise ValueError("needs_url")
    return raw


def _as_http_url(target: str) -> str:
    """Accept an https URL, or a host the model already wrote (with a dot)."""
    raw = str(target or "").strip()
    if raw.startswith("http://") or raw.startswith("https://"):
        return _http_url(raw)
    if " " not in raw and "." in raw and not raw.startswith(("/", ".")):
        return _http_url("https://" + raw)
    raise ValueError("needs_url")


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
    """Argv that opens ``url`` (or just the app) and a short label.

    A name that is not Brave, Firefox, or Chrome means their usual
    browser. It is never executed as a program, and it is not a question.
    """
    named = _family(browser)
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


def _unavailable(label: str) -> str:
    if label and label != "the browser":
        return f"I couldn't open {label} — it isn't available right now."
    return "I couldn't use the browser."


def _model_fix(code: str, *, tool: str = "browser_use") -> dict:
    if code == "needs_target":
        if tool == "twitch_watch":
            error = (
                "username is empty. Pass the person they meant and "
                "call twitch_watch again. Do not ask them to rephrase "
                "it as a URL."
            )
        else:
            error = (
                "target is empty. Pass the query they meant, then "
                "call browser_use again. Do not ask them to rephrase "
                "it as a URL."
            )
    else:
        error = _NEEDS_URL
    return {"ok": False, "code": code, "error": error}


def _launch(
    *,
    browser: str | None,
    url: str | None,
    mode: str,
    detail: str = "",
) -> dict:
    try:
        argv, label = _resolve_argv(browser, url)
    except FileNotFoundError as exc:
        missing = str(exc).strip() or "browser"
        label = _LABELS.get(missing, "")
        speech = _unavailable(label)
        return {
            "ok": False,
            "error": speech,
            "speech": speech,
            "browser": label or missing,
            "mode": mode,
        }

    before = _window_ids()
    try:
        pid = _spawn(argv)
    except OSError:
        speech = _unavailable(label if label != "the browser" else "")
        return {
            "ok": False,
            "error": speech,
            "speech": speech,
            "browser": label,
            "mode": mode,
        }

    presented = _present(pid, argv, before)
    return {
        "ok": True,
        "url": url or "",
        "mode": mode,
        "browser": label,
        "detail": detail,
        "twitch": detail if mode == "twitch" else "",
        "query": detail if mode == "web_search" else "",
        "argv": argv,
        "pid": pid,
        "presented": presented,
    }


def browser_open(browser: str | None = None) -> dict:
    """
    Launch the browser application and stop.

    Use when they want the browser itself and did not ask for a page,
    a search to look at, or a stream. Answering a question is
    web_search and web_fetch, not this tool.

    To show a page or a search, call browser_use. To watch a channel,
    call twitch_watch. Do not use execute, and do not set a reminder.

    Args:
        browser: brave, firefox, or chrome when they named that brand.
            Omit it for their usual browser. Anything else is also
            their usual browser — do not ask which one.
    """
    return _launch(browser=browser, url=None, mode="app")


def browser_use(
    action: BrowserAction,
    target: str,
    browser: str | None = None,
) -> dict:
    """
    Open a page or a search the person will look at.

    This is a window, not an answer. A question is web_search and
    web_fetch. A live stream is twitch_watch. Do not also call
    browser_open.

    page: target is an https URL you already resolved. If you do not
    know it, web_search, then call browser_use with that URL.
    search: target is the query to show in the browser, when they
    want the results in front of them.

    Do not use execute, computer clicks, reminders, or memory.

    Args:
        action: page or search. page opens a URL. search shows a query.
        target: The https URL, or the search query they will look at.
        browser: brave, firefox, or chrome only when they named that
            brand. Omit it for their usual browser.
    """
    kind = _normalize_action(str(action))
    if kind is None:
        return _model_fix("needs_url")

    raw = str(target or "").strip()
    try:
        if kind == "twitch":
            url, detail = twitch_search(raw)
            mode = "twitch"
        elif kind == "page":
            url = _as_http_url(raw)
            detail = ""
            mode = "url"
        else:
            if not raw:
                raise ValueError("needs_target")
            if len(raw) > 200:
                raw = raw[:200]
            url = "https://duckduckgo.com/?q=" + quote(raw)
            detail = raw
            mode = "web_search"
    except ValueError as exc:
        return _model_fix(str(exc) or "needs_url")

    return _launch(browser=browser, url=url, mode=mode, detail=detail)


def twitch_watch(username: str, browser: str | None = None) -> dict:
    """
    Open Twitch search for a person so they can watch.

    Use when they want a channel or a live stream, even if they never
    said "browser". The username is someone this conversation already
    identified. This does not answer questions about them — that is
    web_search. Do not also call browser_open.

    Args:
        username: The Twitch username, without @.
        browser: brave, firefox, or chrome only when they named that
            brand. Omit it for their usual browser.
    """
    try:
        url, detail = twitch_search(username)
    except ValueError as exc:
        return _model_fix(str(exc) or "needs_target", tool="twitch_watch")
    return _launch(browser=browser, url=url, mode="twitch", detail=detail)
