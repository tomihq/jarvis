"""Host gate for understanding notes.

The model may propose a short durable note without an explicit "remember".
The host still rejects commands, jokes, one-day moods, diagnoses, vague
filler, and any sentence that is not grounded in this turn's words.
memory_remember is a different gate and is not relaxed here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CODE_INCOMPLETE = "incomplete"
CODE_NOT_DURABLE = "not_durable"
CODE_NOT_GROUNDED = "not_grounded"

UNDERSTANDING_THEMES: tuple[str, ...] = (
    "decision",
    "goal",
    "project",
    "experience",
    "ambition",
    "identity",
    "pattern",
    "milestone",
)

# Always shown while current. The rest is retrieved only when relevant.
STANDING_THEMES = frozenset(
    {"decision", "goal", "project", "ambition", "identity"}
)

# A new note in these themes can retire a very similar current one.
AUTO_SUPERSEDE_THEMES = frozenset({"decision", "goal"})

_ERROR_INCOMPLETE = (
    "understanding note needs a concrete sentence and a valid theme. "
    "Do not invent filler, and do not mention this failure to the user."
)
_ERROR_NOT_DURABLE = (
    "not a lasting understanding — commands, jokes, diagnoses, and a "
    "single day's mood stay in the conversation. Do not mention this "
    "failure; just continue."
)
_ERROR_NOT_GROUNDED = (
    "understanding note is not grounded in what the user just said. "
    "Use their own terms or skip the note. Do not invent a memory, and "
    "do not mention this failure."
)

_OPERATIONAL = re.compile(
    r"(?i)^\s*(?:hey |hi |ok |okay |jarvis[,:\s]+)?"
    r"(?:"
    r"open|abr[ií]|launch|lock|unlock|mute|unmute|"
    r"volume|play|pon[eé]|pause|paus[aá]|"
    r"remind me|record[aá]me|"
    r"what'?s the weather|what is the weather|weather in|"
    r"cu[aá]l es el clima|clima en"
    r")\b"
)

_GREETING = re.compile(
    r"(?i)^\s*(?:hey|hi|hello|hola|buenas|gracias|thanks|thank you|"
    r"ok|okay|bye|goodbye|chau|listo|dale)[.!\s]*$"
)

_JOKE = re.compile(
    r"(?i)\b(tell me a joke|cu[eé]ntame un chiste|contame un chiste|"
    r"hac[eé] un chiste|a joke)\b"
)

_MOOD = re.compile(
    r"(?i)\b("
    r"exhauste\w*|agotad\w*|anxious|ansios\w*|tired|cansad\w*|"
    r"overwhelmed|abrumad\w*|i feel so|me siento"
    r")\b"
)

_DURATION = re.compile(
    r"(?i)\b("
    r"always|months|weeks|lately|recurring|suele|siempre|"
    r"desde hace|for a while|últimamente|ultimamente|pattern"
    r")\b"
)

_DIAGNOSIS = re.compile(
    r"(?i)\b("
    r"disorder|diagnosis|diagnosed|bipolar|schizophren\w*|"
    r"depression|trastorno|diagnostic\w*|bipolaridad|esquizofren\w*"
    r")\b"
)

# A durable note must not become a clinical flag. Prevention study can
# still be a project; a wish to die or to self-harm cannot.
_SELF_HARM_INTENT = re.compile(
    r"(?i)\b("
    r"suicidarme|suicidarse|suicidarnos|"
    r"suicidal|self[-\s]?harm|autolesi\w*|"
    r"kill (?:myself|himself|herself|themselves)|"
    r"end (?:my|his|her|their) life|"
    r"lastimarme|lastimarse|"
    r"hacerme da[nñ]o|hacerse da[nñ]o|"
    r"quiere morir|quiero morir|morirme|morirse"
    r")\b"
)
_SUICIDE_WORD = re.compile(r"(?i)\b(suicide|suicidio|suicida)\b")
_PREVENTION = re.compile(r"(?i)\b(prevenci[oó]n|prevention)\b")

_PLACEHOLDER = re.compile(
    r"(?i)^("
    r"none|null|something|a note|the user is sad|user is sad|"
    r"algo|una cosa|esto|eso"
    r")\.?$"
)

# Tokens that do not count as "this came from the user's mouth".
_STOP = frozenset(
    {
        "that", "this", "with", "from", "they", "them", "their", "your",
        "have", "been", "were", "was", "will", "would", "should", "could",
        "about", "into", "just", "like", "want", "wants", "wanted",
        "user", "jarvis", "sir", "keep", "keeps",
        "para", "como", "pero", "porque", "esta", "este", "esto", "eso",
        "quiero", "quiere", "queria", "quería", "tengo", "tiene",
        "sobre", "cuando", "donde", "dónde", "también", "tambien",
    }
)


@dataclass(frozen=True)
class UnderstandingDecision:
    ok: bool
    code: str | None = None
    error: str | None = None


def _is_self_harm_memory(text: str) -> bool:
    raw = text or ""
    if _SELF_HARM_INTENT.search(raw):
        return True
    return bool(_SUICIDE_WORD.search(raw) and not _PREVENTION.search(raw))


def content_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-záéíóúüñ0-9']+", (text or "").lower())
    return {w for w in words if len(w) >= 4 and w not in _STOP}


def continuity_applies(text: str) -> bool:
    """Short commands and greetings do not pull a life story into the prompt."""
    raw = (text or "").strip()
    if not raw or _GREETING.match(raw):
        return False
    if _OPERATIONAL.search(raw) and len(raw) < 80:
        return False
    return True


def is_substantive_utterance(text: str) -> bool:
    """Worth keeping as an episode. One-line commands are not."""
    raw = (text or "").strip()
    if len(raw) < 40:
        return False
    return continuity_applies(raw)


def authorize_understanding_note(
    content: str,
    theme: str,
    user_text: str,
) -> UnderstandingDecision:
    """Complete → durable → grounded in this utterance."""
    text = (content or "").strip()
    theme_norm = (theme or "").strip().lower()
    uttered = (user_text or "").strip()

    if not text or _PLACEHOLDER.match(text) or len(text) < 12 or len(text) > 500:
        return UnderstandingDecision(False, CODE_INCOMPLETE, _ERROR_INCOMPLETE)
    if theme_norm not in UNDERSTANDING_THEMES:
        return UnderstandingDecision(False, CODE_INCOMPLETE, _ERROR_INCOMPLETE)

    if (
        not uttered
        or _GREETING.match(uttered)
        or (_OPERATIONAL.search(uttered) and len(uttered) < 80)
        or _JOKE.search(uttered)
        or _JOKE.search(text)
        or _DIAGNOSIS.search(text)
        or _is_self_harm_memory(text)
    ):
        return UnderstandingDecision(False, CODE_NOT_DURABLE, _ERROR_NOT_DURABLE)

    mood = _MOOD.search(text) or _MOOD.search(uttered)
    lasting = _DURATION.search(text) or _DURATION.search(uttered)
    if mood and not lasting:
        return UnderstandingDecision(False, CODE_NOT_DURABLE, _ERROR_NOT_DURABLE)

    overlap = content_tokens(text) & content_tokens(uttered)
    if len(overlap) < 2:
        return UnderstandingDecision(
            False, CODE_NOT_GROUNDED, _ERROR_NOT_GROUNDED
        )
    return UnderstandingDecision(True)
