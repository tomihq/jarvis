"""Host authorization for long-term memory writes.

The model proposes memory_remember; the host decides whether to persist.
Authorization is computed from the user utterance (provenance), never from
model-supplied explicitness flags.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from state.models import MemoryKind, MemoryScope

# Stable reject codes for grounding / tests.
CODE_INCOMPLETE = "incomplete"
CODE_NOT_AUTHORIZED = "not_authorized"
CODE_NOT_DURABLE = "not_durable"

_ERROR_INCOMPLETE = (
    "content is missing or is only a placeholder — ask the user "
    "what to remember before calling memory_remember. Do not invent "
    "filler like 'something to remember' / 'algo para recordar', and "
    "do not store the user's remember-intent utterance as content."
)

_ERROR_NOT_AUTHORIZED = (
    "memory write not authorized — the user utterance has no "
    "persistence signal (remember/store/prefer/call me/…). "
    "Respond or act on the request; do not claim you remembered."
)

_ERROR_NOT_DURABLE = (
    "memory content is not durable — store lasting preferences, "
    "facts, decisions, or project notes, not one-shot speech or "
    "action objects. Respond or act; do not claim you remembered."
)

# Explicit persist markers (positive allow).
_PERSIST_MARKER = re.compile(
    r"(?ix)"
    r"("
    r"\b(remember|memorize|store|save)\b"
    r"|\bdon'?t\s+forget\b"
    r"|\bdo\s+not\s+forget\b"
    r"|\bkeep\s+(this|that|it)\b"
    r"|\bfor\s+(future\s+)?(sessions?|conversations?)\b"
    r"|\bacross\s+sessions?\b"
    r"|\brecord[aá](r|s|te|me)?\b"
    r"|\bacordate\b"
    r"|\bguarda(r|s|lo|la)?\b"
    r"|\bno\s+te\s+olvides\b"
    r"|\bno\s+olvides\b"
    r")"
)

# Lasting preference / identity frames (persist without "remember").
_LASTING_PREF_FRAME = re.compile(
    r"(?ix)"
    r"("
    r"\bi\s+prefer\b"
    r"|\bi('?d|\s+would)\s+prefer\b"
    r"|\bi\s+always\s+(want|like|prefer|need)\b"
    r"|\bi\s+want\s+you\s+to\s+always\b"
    r"|\balways\s+(be|use|answer|speak|call|say)\b"
    r"|\bfrom\s+now\s+on\b"
    r"|\bcall\s+me\b"
    r"|\bdon'?t\s+call\s+me\b"
    r"|\bdo\s+not\s+call\s+me\b"
    r"|\bmy\s+name\s+is\b"
    r"|\bi\s+like\s+.+\s+(better|more)\b"
    r"|\bprefiero\b"
    r"|\bsiempre\s+(quiero|prefer|usa|responde|habl)\w*"
    r"|\bll[aá]mame\b"
    r"|\bno\s+me\s+llames\b"
    r"|\bde\s+ahora\s+en\s+m[aá]s\b"
    r")"
)

# Turn-scoped: blocks lasting frames when clearly about this reply only.
_TURN_SCOPED = re.compile(
    r"(?ix)"
    r"("
    r"\bin\s+(your\s+)?(next|this)\s+(answer|response|reply|message)\b"
    r"|\b(for|in)\s+this\s+(answer|response|reply|turn|message)\b"
    r"|\bright\s+now\b"
    r"|\bjust\s+(this|once)\b"
    r"|\ben\s+(tu\s+)?(pr[oó]xima|esta)\s+respuesta\b"
    r"|\bsolo\s+(esta|esta\s+vez)\b"
    r")"
)

# Bare one-shot speech / action objects as memory content.
_NON_DURABLE_CONTENT = re.compile(
    r"""(?ix)^
    (
        hello|hi|hey|hola|thanks|thank\s+you|ok|okay|bye|goodbye
        |
        a\s+joke|the\s+weather|a\s+greeting|a\s+hello
        |
        ['\"]?(hello|hi|hey|hola)['\"]?
    )
    \.?$
    """,
)

# Content that already looks like a lasting proposition.
_DURABLE_CONTENT_CUE = re.compile(
    r"(?ix)"
    r"("
    r"\bprefer(s|ence)?\b"
    r"|\balways\b"
    r"|\bfrom\s+now\s+on\b"
    r"|\bcall\s+me\b"
    r"|\bdon'?t\s+call\b"
    r"|\bshould\b"
    r"|\bwant(s)?\s+(you\s+)?to\b"
    r"|\buses?\b"
    r"|\bproject\b"
    r"|\bdecision\b"
    r"|\blike(s)?\b"
    r"|\bname\s+is\b"
    r"|\bchallenge\b"
    r"|\bconcise\b"
    r"|\bfriendly\b"
    r"|\bwarm\b"
    r"|\bshort\s+answers?\b"
    r"|\bsay\s+.+\s+first\b"
    r"|\bprefiero\b"
    r"|\bsiempre\b"
    r")"
)


@dataclass(frozen=True)
class MemoryWriteCandidate:
    content: str
    kind: MemoryKind
    scope: MemoryScope | None
    always_inject: bool
    user_text: str


@dataclass(frozen=True)
class PolicyDecision:
    ok: bool
    code: str | None = None
    error: str | None = None


def utterance_has_persist_marker(user_text: str) -> bool:
    return bool(_PERSIST_MARKER.search(user_text or ""))


def utterance_has_lasting_pref_frame(user_text: str) -> bool:
    text = user_text or ""
    if _TURN_SCOPED.search(text):
        return False
    return bool(_LASTING_PREF_FRAME.search(text))


def utterance_authorizes_memory_write(user_text: str) -> bool:
    """Positive allow: persist marker or lasting preference/identity frame."""
    text = (user_text or "").strip()
    if not text:
        return False
    if _TURN_SCOPED.search(text) and not utterance_has_persist_marker(text):
        return False
    return (
        utterance_has_persist_marker(text)
        or utterance_has_lasting_pref_frame(text)
    )


def content_is_durable(
    content: str,
    *,
    kind: MemoryKind,
    user_authorized: bool,
) -> bool:
    """Lasting memory substance — not a one-shot speech/action object."""
    text = (content or "").strip()
    if not text:
        return False
    if _NON_DURABLE_CONTENT.match(text):
        return False
    if _DURABLE_CONTENT_CUE.search(text):
        return True
    # Explicit remember of a short instruction ("say hello").
    if user_authorized and re.match(r"(?ix)^say\s+\S+", text):
        return True
    if kind in ("preference", "decision", "project") and len(text) >= 8:
        return True
    if user_authorized and len(text) >= 8:
        return True
    return len(text) >= 16


def authorize_memory_write(candidate: MemoryWriteCandidate) -> PolicyDecision:
    """Gate persistence: complete → authorized → durable."""
    # Lazy import avoids tools.memory_tools ↔ policy cycle at import time.
    from tools.memory_tools import memory_content_incomplete

    content = (candidate.content or "").strip()
    if memory_content_incomplete(content):
        return PolicyDecision(
            ok=False,
            code=CODE_INCOMPLETE,
            error=_ERROR_INCOMPLETE,
        )

    if not utterance_authorizes_memory_write(candidate.user_text):
        return PolicyDecision(
            ok=False,
            code=CODE_NOT_AUTHORIZED,
            error=_ERROR_NOT_AUTHORIZED,
        )

    if not content_is_durable(
        content,
        kind=candidate.kind,
        user_authorized=True,
    ):
        return PolicyDecision(
            ok=False,
            code=CODE_NOT_DURABLE,
            error=_ERROR_NOT_DURABLE,
        )

    return PolicyDecision(ok=True)
