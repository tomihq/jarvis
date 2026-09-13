"""Semantic end-of-turn heuristics for adaptive voice endpointing.

Conservative by default: only end early on strong "finished turn" signals.
Conversational / hesitant speech waits for the hard silence gap.
"""

from __future__ import annotations

# Trailing cues that mean the user is still mid-thought.
INCOMPLETE_TRAILING_WORDS = frozenset({
    "a",
    "an",
    "about",
    "and",
    "at",
    "by",
    "for",
    "from",
    "i",
    "if",
    "in",
    "into",
    "like",
    "my",
    "of",
    "on",
    "or",
    "our",
    "please",
    "so",
    "the",
    "to",
    "um",
    "uh",
    "erm",
    "with",
    "your",
})

INCOMPLETE_TRAILING_PHRASES = (
    "i want",
    "i need",
    "i was",
    "i was thinking",
    "i was thinking about",
    "i think",
    "i would like",
    "i'd like",
    "can you",
    "could you",
    "would you",
    "will you",
    "please open",
    "please turn",
    "open the",
    "turn the",
    "what is the",
    "what's the",
    "how do i",
    "tell me",
    "thinking about",
)

# Short standalone commands that are already a full turn.
COMPLETE_SHORT_COMMANDS = frozenset({
    "mute",
    "unmute",
    "help",
    "lock",
    "unlock",
    "goodbye",
    "bye",
    "hello",
    "hi",
    "hey",
    "stop",
    "volume up",
    "volume down",
    "turn up",
    "turn down",
})

# Only these patterns may end the turn at the soft gap.
COMPLETE_COMMAND_PREFIXES = (
    "open ",
    "launch ",
    "start ",
    "close ",
    "mute ",
    "unmute ",
    "volume ",
    "turn volume ",
    "lock the",
    "unlock the",
    "hello jarvis",
    "hi jarvis",
    "hey jarvis",
    "good morning",
    "good afternoon",
    "good evening",
    "what's on my calendar",
    "what is on my calendar",
    "what time is",
)


def normalize_endpoint_text(text: str) -> str:
    out = []
    for c in text.lower():
        out.append(c if c.isalnum() or c.isspace() else " ")
    return " ".join("".join(out).split())


def _looks_hesitant(raw: str) -> bool:
    """Whisper / speech cues that the user is still thinking."""
    stripped = raw.strip()
    if stripped.endswith("...") or "..." in stripped:
        return True
    if stripped.endswith(("-", "—", ",")):
        return True
    lowered = stripped.lower()
    for filler in (" um ", " uh ", " erm ", " hmm "):
        if filler in f" {lowered} ":
            return True
    return False


def looks_truncated(text: str) -> bool:
    """
    True when the transcript looks cut off mid-thought.

    Used after hard/max close to avoid sending unfinished speech to the agent.
    Broader than soft-gap ``seems_complete``: a finished chat sentence is OK
    even if it would not soft-close early.
    """
    raw = (text or "").strip()
    if not raw:
        return False

    if _looks_hesitant(raw):
        return True

    normalized = normalize_endpoint_text(raw)
    if not normalized:
        return False

    tokens = normalized.split()
    for phrase in INCOMPLETE_TRAILING_PHRASES:
        if normalized == phrase or normalized.endswith(" " + phrase):
            return True

    if tokens[-1] in INCOMPLETE_TRAILING_WORDS:
        return True

    return False


def seems_complete(text: str) -> bool:
    """
    Conservative completeness check for soft-gap early close.

    Default is incomplete (keep listening). Only return True for strong
    finished-command / clear-question signals. Mid-thought conversational
    speech should wait for the hard silence timeout.
    """
    raw = (text or "").strip()
    if not raw:
        return False

    if _looks_hesitant(raw):
        return False

    had_question = "?" in raw
    normalized = normalize_endpoint_text(raw)
    if not normalized:
        return False

    tokens = normalized.split()

    if normalized in COMPLETE_SHORT_COMMANDS:
        return True

    for phrase in INCOMPLETE_TRAILING_PHRASES:
        if normalized == phrase or normalized.endswith(" " + phrase):
            return False

    if tokens[-1] in INCOMPLETE_TRAILING_WORDS:
        return False

    # Clear question that does not trail off.
    if had_question and len(tokens) >= 3:
        return True

    for prefix in COMPLETE_COMMAND_PREFIXES:
        if normalized.startswith(prefix) and len(tokens) >= 2:
            return True

    # Everything else (chatty / thinking / ambiguous) → wait for hard gap.
    return False
