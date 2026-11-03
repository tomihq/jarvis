"""Opening the browser and using it are different actions."""

from state.confirmation import is_dangerous_tool
from tools.browser import browser_open, browser_use, twitch_search, twitch_watch
from tools.turn_context import clear_turn_user_text


def _patch_launch(monkeypatch, which):
    launched: dict = {}

    monkeypatch.setattr("tools.browser._which", which)
    monkeypatch.setattr("tools.browser._window_ids", lambda: set())
    monkeypatch.setattr(
        "tools.browser._present",
        lambda pid, argv, before: {"ok": True, "skipped": True},
    )

    def _spawn(argv):
        launched["argv"] = list(argv)
        return 42

    monkeypatch.setattr("tools.browser._spawn", _spawn)
    return launched


def test_twitch_username_is_a_search_not_the_channel():
    url, display = twitch_search("MattGael")
    assert url == "https://www.twitch.tv/search?term=MattGael"
    assert "/mattgael" not in url.split("?", 1)[0]
    assert display == "MattGael"


def test_resolved_url_opens_in_the_usual_browser(monkeypatch):
    """The model passes the address. A vague browser name is not a question."""
    launched = _patch_launch(
        monkeypatch,
        lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else (
            "/usr/bin/brave-browser" if name == "brave-browser" else None
        ),
    )
    result = browser_use(
        action="page",
        target="https://www.youtube.com/",
        browser="my browser",
    )
    assert result["ok"] is True
    assert result["url"] == "https://www.youtube.com/"
    assert launched["argv"] == [
        "/usr/bin/xdg-open",
        "https://www.youtube.com/",
    ]
    assert "which browser" not in str(result.get("speech") or "").lower()
    assert "which browser" not in str(result.get("error") or "").lower()


def test_bare_site_name_is_left_for_the_model(monkeypatch):
    launched = _patch_launch(
        monkeypatch,
        lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else None,
    )
    result = browser_use(action="page", target="youtube")
    assert result["ok"] is False
    assert result["code"] == "needs_url"
    assert "argv" not in launched
    assert "speech" not in result


def test_open_brave_launches_the_app_and_stops(monkeypatch):
    def which(name):
        if name == "brave-browser":
            return "/usr/bin/brave-browser"
        return None

    launched = _patch_launch(monkeypatch, which)
    clear_turn_user_text()
    result = browser_open(browser="brave")
    assert result["ok"] is True
    assert result["mode"] == "app"
    assert result["url"] == ""
    assert launched["argv"] == ["/usr/bin/brave-browser"]
    assert result["browser"] == "Brave"
    assert "twitch" not in result["url"]


def test_put_mattgael_on_twitch_uses_the_browser(monkeypatch):
    launched = _patch_launch(
        monkeypatch,
        lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else None,
    )
    result = twitch_watch("MattGael")

    assert result["ok"] is True
    assert result["mode"] == "twitch"
    assert result["url"] == "https://www.twitch.tv/search?term=MattGael"
    assert launched["argv"] == [
        "/usr/bin/xdg-open",
        "https://www.twitch.tv/search?term=MattGael",
    ]
    blob = str(result).lower()
    assert "reminder" not in blob
    assert "recordatorio" not in blob


def test_twitch_in_brave_uses_brave_browser_not_brave(monkeypatch):
    def which(name):
        if name == "brave-browser":
            return "/usr/bin/brave-browser"
        return None

    launched = _patch_launch(monkeypatch, which)
    result = twitch_watch("MattGael", browser="brave")
    assert result["ok"] is True
    assert launched["argv"][0] == "/usr/bin/brave-browser"
    assert launched["argv"][1].startswith("https://www.twitch.tv/search?term=")
    assert "PATH" not in str(result)


def test_missing_brave_is_not_a_reminder(monkeypatch):
    launched = _patch_launch(monkeypatch, lambda _name: None)
    result = browser_open(browser="Brave")
    assert result["ok"] is False
    assert "argv" not in launched
    speech = result["speech"].lower()
    assert "brave" in speech
    assert "reminder" not in speech
    assert "recordatorio" not in speech
    assert "path" not in speech


def test_use_rejects_non_web_url_without_launching(monkeypatch):
    launched = _patch_launch(monkeypatch, lambda name: "/usr/bin/xdg-open")
    result = browser_use(action="page", target="javascript:alert(1)")
    assert result["ok"] is False
    assert result["code"] == "needs_url"
    assert "argv" not in launched


def test_unknown_browser_name_is_not_executed(monkeypatch):
    launched = _patch_launch(
        monkeypatch,
        lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else "/bin/" + name,
    )
    result = browser_use(
        action="page",
        target="https://example.com",
        browser="rm",
    )
    assert result["ok"] is True
    assert launched["argv"][0] == "/usr/bin/xdg-open"
    assert "rm" not in launched["argv"][0]


def test_twitch_without_a_name_asks_instead_of_launching(monkeypatch):
    launched = _patch_launch(monkeypatch, lambda name: "/usr/bin/xdg-open")
    result = twitch_watch("  ")
    assert result["ok"] is False
    assert result["code"] == "needs_target"
    assert "twitch_watch" in result["error"]
    assert "argv" not in launched
    assert "speech" not in result


def test_browser_actions_do_not_ask_for_confirmation():
    assert is_dangerous_tool("execute")
    assert not is_dangerous_tool("browser_open")
    assert not is_dangerous_tool("browser_use")
    assert not is_dangerous_tool("twitch_watch")
