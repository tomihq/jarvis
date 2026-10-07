"""Host provenance for the current user utterance.

Tools must not trust model-supplied explicitness flags. Agent.ask binds
this for the turn and clears it in finally.
"""

from __future__ import annotations

_turn_user_text: str = ""


def set_turn_user_text(text: str | None) -> None:
    global _turn_user_text
    _turn_user_text = (text or "").strip()


def clear_turn_user_text() -> None:
    set_turn_user_text("")


def turn_user_text() -> str:
    return _turn_user_text
