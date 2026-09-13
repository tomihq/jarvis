"""Keep final replies grounded in real tool results.

Domain-specific claim detectors live here so the agent loop only asks
"should I retry / replace / rewrite?" without knowing about Spotify, etc.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Callable, Pattern

ConfirmFn = Callable[[dict], str | None]


@dataclass(frozen=True)
class ActionGroundingRule:
    """One action domain that must not be claimed without a tool call."""

    name: str
    tools: frozenset[str]
    claim_pattern: Pattern[str]
    nudge: str
    fallback: str
    confirmers: dict[str, ConfirmFn] = field(default_factory=dict)

    def enabled(self, active_tool_names: set[str]) -> bool:
        return bool(active_tool_names & self.tools)

    def claims(self, text: str) -> bool:
        return bool(text and self.claim_pattern.search(text))


@dataclass(frozen=True)
class GroundingVerdict:
    answer: str
    retry: bool = False
    nudge: str | None = None
    log: str | None = None


class ToolGrounding:
    """Per-turn state for action grounding across enabled rules."""

    def __init__(
        self,
        rules: list[ActionGroundingRule],
        active_tool_names: set[str],
    ) -> None:
        self._rules = [r for r in rules if r.enabled(active_tool_names)]
        self._retried: set[str] = set()
        self._confirmations: dict[str, str] = {}

    def observe(self, tool_name: str, result: Any) -> None:
        if not isinstance(result, dict):
            return
        for rule in self._rules:
            confirmer = rule.confirmers.get(tool_name)
            if confirmer is None:
                continue
            text = confirmer(result)
            if text is not None:
                self._confirmations[rule.name] = text

    def review(self, answer: str, tools_used: set[str]) -> GroundingVerdict:
        # Vision/explain turns never authorize actions — do not nudge or
        # rewrite toward any action tools.
        if "computer_inspect" in tools_used:
            return GroundingVerdict(answer=answer)

        for rule in self._rules:
            used = bool(tools_used & rule.tools)
            if not (rule.claims(answer) and not used):
                continue
            if rule.name not in self._retried:
                self._retried.add(rule.name)
                return GroundingVerdict(
                    answer=answer,
                    retry=True,
                    nudge=rule.nudge,
                    log=(
                        f"ungrounded {rule.name} claim — "
                        "forcing tool retry"
                    ),
                )
            return GroundingVerdict(
                answer=rule.fallback,
                log=(
                    f"ungrounded {rule.name} claim after retry — "
                    "replacing answer"
                ),
            )

        for rule in self._rules:
            confirmed = self._confirmations.get(rule.name)
            if confirmed is not None:
                return GroundingVerdict(answer=confirmed)

        return GroundingVerdict(answer=answer)


def spotify_play_confirmation(result: dict) -> str:
    if result.get("error"):
        return f"Couldn't play that: {result['error']}"
    title = result.get("matched_title") or result.get("title")
    artists = result.get("matched_artists") or result.get("artists")
    if not title:
        return "Done."
    if artists:
        return f'Playing "{title}" by {artists}.'
    return f'Playing "{title}".'


SPOTIFY_RULE = ActionGroundingRule(
    name="spotify",
    tools=frozenset(
        {
            "spotify_play",
            "spotify_pause",
            "spotify_resume",
            "spotify_next",
            "spotify_previous",
            "spotify_now_playing",
        }
    ),
    claim_pattern=re.compile(
        r"("
        r'Playing\s+"|'
        r"(^|\n)\s*Paused\.?\s*($|\n)|"
        r"(^|\n)\s*Resumed\.?\s*($|\n)|"
        r"(^|\n)\s*Skipped\.?\s*($|\n)|"
        r"(^|\n)\s*Next\.\s*($|\n)|"
        r"(^|\n)\s*Previous\.\s*($|\n)|"
        r"\b(I('m| am)|Now)\s+playing\b|"
        r"\b(I('ve| have)\s+)?(paused|resumed|skipped)\b|"
        r"\bI\s+played\b"
        r")",
        re.IGNORECASE,
    ),
    nudge=(
        "[Jarvis runtime] You claimed a Spotify result without calling a "
        "Spotify tool this turn. Call the correct tool now "
        "(spotify_play / spotify_pause / spotify_resume / spotify_next / "
        "spotify_previous / spotify_now_playing), then confirm using only "
        "that tool's result. Do not invent that a song is playing."
    ),
    fallback=(
        "I didn't actually change Spotify yet — I need to call the player "
        "first. Say the song again and I'll play it."
    ),
    confirmers={"spotify_play": spotify_play_confirmation},
)

DEFAULT_RULES: list[ActionGroundingRule] = [SPOTIFY_RULE]


def default_grounding(active_tool_names: set[str]) -> ToolGrounding:
    return ToolGrounding(DEFAULT_RULES, active_tool_names)
