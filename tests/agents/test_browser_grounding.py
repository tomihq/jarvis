"""Opening the browser and using it are different, and neither is a reminder."""

from agents.prompt_builder import ContextBuilder
from agents.tool_grounding import (
    BROWSER_RULE,
    TASKS_RULE,
    ToolGrounding,
)


def test_twitch_utterance_exposes_use_not_just_open():
    bundle = ContextBuilder().build("poné a MattGael en twitch")
    assert "browser_open" in bundle.tool_names
    assert "browser_use" in bundle.tool_names
    assert 'action="twitch"' in bundle.system_prompt
    assert "Opening the browser and using the browser" in bundle.system_prompt
    assert "something to remember" in bundle.system_prompt


def test_ungrounded_twitch_claim_asks_to_use_the_browser():
    grounding = ToolGrounding(
        [BROWSER_RULE],
        {"browser_open", "browser_use"},
    )
    first = grounding.review(
        "Opened MattGael's live stream on Twitch.",
        tools_used=set(),
    )
    assert first.retry
    assert "browser_use" in (first.nudge or "")
    second = grounding.review(
        "Opened MattGael's live stream on Twitch.",
        tools_used=set(),
    )
    assert second.retry is False
    assert "didn't do that" in second.answer


def test_browser_use_replaces_a_reminder_shaped_reply():
    grounding = ToolGrounding(
        [BROWSER_RULE, TASKS_RULE],
        {"browser_open", "browser_use", "tasks_confirm_pending"},
    )
    grounding.observe(
        "browser_use",
        {
            "ok": True,
            "mode": "twitch",
            "speech": "Searching Twitch for MattGael's live stream.",
        },
    )
    verdict = grounding.review(
        "Couldn't set that reminder: Executable not found on PATH: brave",
        tools_used={"browser_use"},
    )
    assert verdict.answer == "Searching Twitch for MattGael's live stream."
    assert "reminder" not in verdict.answer.lower()
