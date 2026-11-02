"""Replies may not cite a shared past the host did not supply."""

from agents.tool_grounding import ToolGrounding, default_grounding


def test_invented_past_is_retried_then_replaced():
    grounding = default_grounding(set())
    grounding.set_recall_support("")
    claim = (
        "We discussed the Live Engine a few weeks ago. "
        "You specifically wanted a centralized scheduler."
    )
    first = grounding.review(claim, set())
    assert first.retry is True
    assert first.nudge
    second = grounding.review(claim, set())
    assert second.retry is False
    assert "don't want to pretend" in second.answer.lower()


def test_past_claim_stands_when_the_note_was_provided():
    grounding = ToolGrounding([], set())
    grounding.set_recall_support(
        "Keep Twitch and Kick isolated from the Live Engine"
    )
    answer = (
        "We discussed the Live Engine a few weeks ago. "
        "You specifically wanted Twitch and Kick kept isolated."
    )
    verdict = grounding.review(answer, set())
    assert verdict.retry is False
    assert "Live Engine" in verdict.answer
