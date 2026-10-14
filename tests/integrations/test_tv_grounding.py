from agents.tool_grounding import (
    TV_RULE,
    ToolGrounding,
    default_grounding,
    tv_launch_confirmation,
    tv_stremio_confirmation,
)


def test_claims_tv_actions():
    assert TV_RULE.claims("Opened Stremio on the TV.")
    assert TV_RULE.claims("I launched Netflix on the television.")
    assert TV_RULE.claims('Searching for "Breaking Bad" on Stremio.')
    assert TV_RULE.claims('Opening "Breaking Bad" on Stremio.')
    assert TV_RULE.claims("Home.")
    assert TV_RULE.claims("Back.")
    assert TV_RULE.claims("Turned the TV off.")
    assert not TV_RULE.claims('Playing "Instant Crush" by Daft Punk.')
    assert not TV_RULE.claims("What can I help with?")


def test_tv_launch_confirmation():
    assert (
        tv_launch_confirmation({"ok": True, "app": "stremio"})
        == "Opened stremio on the TV."
    )
    assert "Couldn't open" in tv_launch_confirmation({"error": "offline"})


def test_tv_stremio_confirmation():
    assert (
        tv_stremio_confirmation(
            {
                "ok": True,
                "mode": "search",
                "query": "Resident Evil",
                "search_query": "Resident Evil 2026",
            }
        )
        == 'Searching for "Resident Evil 2026" on Stremio.'
    )
    assert (
        tv_stremio_confirmation(
            {
                "ok": True,
                "mode": "detail",
                "matched_title": "tt0903747",
                "matched_type": "series",
            }
        )
        == 'Opening "tt0903747" on Stremio.'
    )
    assert "Couldn't open" in tv_stremio_confirmation(
        {"ok": False, "error": "No match"}
    )


def test_ungrounded_tv_claim_retries():
    grounding = default_grounding(set(TV_RULE.tools))
    first = grounding.review("Opened Stremio on the TV.", tools_used=set())
    assert first.retry
    second = grounding.review("Opened Stremio on the TV.", tools_used=set())
    assert not second.retry
    assert "didn't actually control the TV" in second.answer


def test_tv_result_rewrites_final_answer():
    grounding = ToolGrounding([TV_RULE], set(TV_RULE.tools))
    grounding.observe(
        "tv_launch_app",
        {"ok": True, "app": "stremio", "target": "stremio://"},
    )
    verdict = grounding.review("Sure.", tools_used={"tv_launch_app"})
    assert verdict.answer == "Opened stremio on the TV."


def test_stremio_play_result_rewrites_final_answer():
    grounding = ToolGrounding([TV_RULE], set(TV_RULE.tools))
    grounding.observe(
        "tv_stremio_play",
        {
            "ok": True,
            "mode": "search",
            "query": "Inception 2010",
            "search_query": "Inception 2010",
        },
    )
    verdict = grounding.review("Sure.", tools_used={"tv_stremio_play"})
    assert verdict.answer == 'Searching for "Inception 2010" on Stremio.'
