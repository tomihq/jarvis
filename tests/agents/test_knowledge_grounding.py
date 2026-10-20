"""Knowledge honesty soft-nudge in tool_grounding."""

from agents.tool_grounding import default_grounding


def test_confident_fact_without_search_retries():
    g = default_grounding({"web_search", "weather"})
    v = g.review(
        "According to the official documentation it landed in 2019",
        tools_used=set(),
    )
    assert v.retry is True
    assert "web_search" in (v.nudge or "").lower()


def test_with_web_search_no_retry():
    g = default_grounding({"web_search"})
    v = g.review(
        "According to the official docs it is fine",
        tools_used={"web_search"},
    )
    assert v.retry is False


def test_with_web_fetch_counts_as_evidence():
    g = default_grounding({"web_search", "web_fetch"})
    v = g.review(
        "According to the official docs it is fine",
        tools_used={"web_fetch"},
    )
    assert v.retry is False


def test_ask_specialist_counts_as_evidence():
    g = default_grounding({"web_search", "ask_specialist"})
    v = g.review(
        "According to the official docs it is fine",
        tools_used={"ask_specialist"},
    )
    assert v.retry is False


def test_plain_answer_no_retry():
    g = default_grounding({"web_search"})
    v = g.review("Sure, I can help with that.", tools_used=set())
    assert v.retry is False
