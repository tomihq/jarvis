"""A question is research. A window or a stream is a separate means."""

from agents.prompt_builder import ContextBuilder
from agents.tool_grounding import (
    BROWSER_RULE,
    TASKS_RULE,
    ToolGrounding,
)


def test_research_question_does_not_load_a_browser():
    bundle = ContextBuilder().build("investigá quién inventó el ajedrez")
    assert "web_search" in bundle.tool_names
    assert "web_fetch" in bundle.tool_names
    assert "browser_open" not in bundle.tool_names
    assert "browser_use" not in bundle.tool_names
    assert "twitch_watch" not in bundle.tool_names
    assert "The visible browser is not how you answer." in bundle.system_prompt
    assert "When sources disagree" in bundle.system_prompt
    assert "session_search" in bundle.system_prompt


def test_open_a_site_loads_the_browser_without_naming_it():
    bundle = ContextBuilder().build("abrí youtube")
    assert "browser" in bundle.pack_ids
    assert "browser_use" in bundle.tool_names
    assert "browser_open" in bundle.tool_names
    assert "twitch_watch" not in bundle.tool_names
    assert "even if they never said" in bundle.system_prompt


def test_twitch_utterance_exposes_watch_not_the_app_launcher():
    bundle = ContextBuilder().build("poné a MattGael en twitch")
    assert "twitch" in bundle.pack_ids
    assert "twitch_watch" in bundle.tool_names
    assert "browser_open" not in bundle.tool_names
    assert "browser_use" not in bundle.tool_names
    assert "They do not need to say" in bundle.system_prompt
    assert "something to remember" in bundle.system_prompt


def test_stream_followup_keeps_twitch():
    messages = [
        {"role": "user", "content": "poné a MattGael en twitch"},
        {"role": "assistant", "content": "Searching Twitch for MattGael."},
    ]
    bundle = ContextBuilder().build("el otro", session_messages=messages)
    assert "twitch_watch" in bundle.tool_names


def test_ungrounded_twitch_claim_asks_to_watch():
    grounding = ToolGrounding(
        [BROWSER_RULE],
        {"browser_open", "browser_use", "twitch_watch"},
    )
    first = grounding.review(
        "Opened MattGael's live stream on Twitch.",
        tools_used=set(),
    )
    assert first.retry
    assert "twitch_watch" in (first.nudge or "")
    second = grounding.review(
        "Opened MattGael's live stream on Twitch.",
        tools_used=set(),
    )
    assert second.retry is False
    assert "didn't do that" in second.answer


def test_twitch_watch_replaces_a_reminder_shaped_reply():
    grounding = ToolGrounding(
        [BROWSER_RULE, TASKS_RULE],
        {"twitch_watch", "tasks_confirm_pending"},
    )
    grounding.observe(
        "twitch_watch",
        {
            "ok": True,
            "mode": "twitch",
            "twitch": "MattGael",
            "url": "https://www.twitch.tv/search?term=MattGael",
        },
    )
    verdict = grounding.review(
        "Couldn't set that reminder: Executable not found on PATH: brave",
        tools_used={"twitch_watch"},
    )
    assert verdict.answer == "Searching Twitch for MattGael."
    assert "reminder" not in verdict.answer.lower()


def test_bare_name_is_sent_back_to_the_model():
    grounding = ToolGrounding(
        [BROWSER_RULE],
        {"browser_open", "browser_use"},
    )
    grounding.observe(
        "browser_use",
        {"ok": False, "code": "needs_url", "error": "target must be an https URL"},
    )
    verdict = grounding.review(
        "I couldn't tell which browser you meant.",
        tools_used={"browser_use"},
    )
    assert verdict.retry
    assert "https" in (verdict.nudge or "").lower()


def test_empty_twitch_username_names_twitch_watch():
    grounding = ToolGrounding([BROWSER_RULE], {"twitch_watch"})
    grounding.observe(
        "twitch_watch",
        {"ok": False, "code": "needs_target", "error": "username is empty"},
    )
    verdict = grounding.review(
        "Who should I put on?",
        tools_used={"twitch_watch"},
    )
    assert verdict.retry
    assert "twitch_watch" in (verdict.nudge or "")
