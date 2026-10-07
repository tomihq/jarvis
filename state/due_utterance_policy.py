"""Host policy for dated propose: clock required, no invented times.

"later today" / "this afternoon" name a day-part, not a clock.
The model must not invent 17:00; the host asks when.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CODE_TIME_UNKNOWN = "time_unknown"

TIME_ASK_FALLBACK = "What time should I set that for?"

_CLOCK = re.compile(
    r"(?ix)"
    r"("
    r"\b\d{1,2}:\d{2}(\s*(am|pm|hs?))?\b"
    r"|\b\d{1,2}\s*(am|pm|hs)\b"
    r"|\bat\s+\d{1,2}(:\d{2})?\b"
    r"|\ba\s+las?\s+\d{1,2}(:\d{2})?\b"
    r"|\bin\s+\d+\s+(seconds?|minutes?|hours?|days?|weeks?)\b"
    r"|\ben\s+\d+\s+(segundos?|minutos?|horas?|d[ií]as?|semanas?)\b"
    r")"
)

_DAY_PART_WITHOUT_CLOCK = re.compile(
    r"(?ix)"
    r"("
    r"\blater\s+today\b"
    r"|\bsometime\s+(today|tonight|tomorrow)\b"
    r"|\bthis\s+(morning|afternoon|evening|week)\b"
    r"|\btonight\b"
    r"|\btomorrow\b"
    r"|\btoday\b"
    r"|\bm[aá]s\s+tarde(\s+hoy)?\b"
    r"|\besta\s+(ma[nñ]ana|tarde|noche)\b"
    r"|\bma[nñ]ana\b"
    r"|\bhoy\b"
    r")"
)


@dataclass(frozen=True)
class DueUtteranceDecision:
    ok: bool
    code: str | None = None
    error: str | None = None
    ask: str | None = None


def utterance_has_clock(user_text: str) -> bool:
    return bool(_CLOCK.search(user_text or ""))


def utterance_time_is_unknown(user_text: str) -> bool:
    """True when the user named a day-part but no clock/offset."""
    text = (user_text or "").strip()
    if not text:
        return False
    if utterance_has_clock(text):
        return False
    return bool(_DAY_PART_WITHOUT_CLOCK.search(text))


def time_ask_for(user_text: str) -> str:
    text = (user_text or "").strip()
    if re.search(r"(?i)\blater\s+today\b|\bm[aá]s\s+tarde(\s+hoy)?\b", text):
        return "What time later today?"
    if re.search(r"(?i)\btomorrow\b|\bma[nñ]ana\b", text):
        return "What time tomorrow?"
    if re.search(r"(?i)\btonight\b|\besta\s+noche\b", text):
        return "What time tonight?"
    return TIME_ASK_FALLBACK


def authorize_dated_propose(user_text: str) -> DueUtteranceDecision:
    if utterance_time_is_unknown(user_text):
        ask = time_ask_for(user_text)
        return DueUtteranceDecision(
            ok=False,
            code=CODE_TIME_UNKNOWN,
            error=(
                "time is missing or ambiguous — ask the user what time "
                "before proposing. Do not invent a clock."
            ),
            ask=ask,
        )
    return DueUtteranceDecision(ok=True)


def is_missing_clock_error(error: str | None) -> bool:
    err = (error or "").lower()
    return (
        "requires local_datetime" in err
        or "requires relative_amount" in err
        or "requires relative_unit" in err
        or "time is missing" in err
        or "time_unknown" in err
    )


_EXCEPT_KEEP = re.compile(
    r"(?ix)"
    r"\b(?:except|except\s+for|but\s+keep|menos|salvo|excepto)\s+"
    r"(.+?)\s*$"
)


def except_keep_from_utterance(user_text: str) -> str | None:
    """Host-parsed keep-set from 'except X' — not model-supplied."""
    text = (user_text or "").strip()
    if not text:
        return None
    match = _EXCEPT_KEEP.search(text)
    if not match:
        return None
    needle = match.group(1).strip().strip("\"'").strip()
    return needle or None
