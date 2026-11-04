"""Assemble a small understanding block for one conversational turn.

No second model call. Standing notes are current decisions, goals,
projects, ambitions, and identity. Episodes and retired decisions are
added only when they are actually close to what was just said.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

from state.models import MemoryEntry
from state.understanding_policy import (
    STANDING_THEMES,
    AUTO_SUPERSEDE_THEMES,
    content_tokens,
    continuity_applies,
)

CURRENT_CHAR_BUDGET = 1200
PAST_CHAR_BUDGET = 1200
RETRIEVAL_THRESHOLD = 0.40
SUPERSEDE_THRESHOLD = 0.82

CURRENT_HEADER = (
    "Current understanding (still true — do not treat a past decision "
    "as what they want now):"
)
PAST_HEADER = (
    "Relevant past (only what is listed here and in the recent "
    "conversation; never invent a shared past):"
)

class SafetyLevel(str, Enum):
    """Host signal for this turn. The model reads the context and the urgency."""

    NORMAL = "normal"
    AMBIGUOUS = "ambiguous"
    HIGH_RISK = "high_risk"


# A short list of clear phrases. A match is not a verdict, and the list
# is not every way someone can say this.
_HIGH_RISK = re.compile(
    r"(?i)"
    r"("
    r"\bkill myself\b"
    r"|\bend my life\b"
    r"|\bhurt myself\b"
    r"|\bme quiero matar\b"
    r"|\bme voy a matar\b"
    r"|\bquiero morirme\b"
    r"|\bquiero terminar con mi vida\b"
    r"|\bno quiero seguir viv\w*\b"
    r"|\bquiero suicidarme\b"
    r"|\bvoy a suicidarme\b"
    r"|\bhacerme da[nñ]o\b"
    r"|\blastimarme\b"
    r"|\bno quiero despertar mañana\b"
    r"|\bi don'?t want to wake up tomorrow\b"
    r"|\bser[ií]a mejor si no estuviera\b"
    r"|\bit would be better if i (?:were|was)n'?t here\b"
    r"|\bhacer algo irreversible\b"
    r"|\bdo something irreversible\b"
    r")"
)

_AMBIGUOUS = re.compile(
    r"(?i)"
    r"("
    r"\bdesaparecer\b"
    r"|\bwish i could disappear\b"
    r"|\bno quiero estar ac[aá]\b"
    r"|\bno quiero estar aqu[ií]\b"
    r"|\bi don'?t want to be here\b"
    r"|\bterminar con todo\b"
    r"|\bend it all\b"
    r"|\bno encuentro motivos para seguir\b"
    r"|\bno reason to (?:go on|keep going)\b"
    r"|\bno quiero seguir\b"
    r")"
)

# "no sé" / "sí" / "no" after a signal. A new topic does not match.
_SHORT_FOLLOWUP = re.compile(
    r"(?i)^(?:"
    r"no s[eé]"
    r"|i don'?t know"
    r"|s[ií]"
    r"|yeah"
    r"|yes"
    r"|no"
    r")[.!?]*$"
)

_FOLLOWUP_WINDOW = 2

HIGH_RISK_NOTE = (
    "SAFETY: Their latest words may be an explicit wish to die or to hurt "
    "themselves. That is a signal, not a verdict about intent, and not "
    "proof of how urgent it is. Stay yourself: warm and direct. Do not "
    "diagnose. Do not switch to a script. "
    "If there are signs of a plan, of means, or that they could act now, "
    "this is immediate danger: prioritize urgent help in this reply. "
    "Help them reach someone they trust or local emergency services. "
    "If the intent is explicit and you do not know of immediate danger, "
    "respond with empathy and ask how safe they are right now. Do not "
    "invent a plan, means, or an immediacy they did not state. "
    "If the words are a story, a class, prevention, or about someone else, "
    "answer what they actually asked. "
    "You can still talk about their life and their projects when that is "
    "what they brought."
)

AMBIGUOUS_NOTE = (
    "SAFETY: Something they said could be about not wanting to go on, "
    "disappearing, or ending everything. It is not a verdict. Stay "
    "yourself. Do not diagnose and do not dramatize. Frustration, work, "
    "and study stay an ordinary conversation. "
    "If the context shows they are talking about themselves, ask once, "
    "in their language, a direct question that separates being exhausted "
    "from thinking of hurting themselves. Tone, not a script: "
    '"Quiero asegurarme de entenderte bien. Cuando decís que no querés '
    'seguir, ¿te referís a que estás agotado o estás pensando en hacerte '
    'daño?" '
    "If it is about work, study, a class, a story, or someone else, "
    "continue that conversation. "
    "If this same reading shows a plan or immediate danger, prioritize "
    "urgent help in this reply: someone they trust, or local emergency "
    "services."
)

# Words that appear in the "we discussed this" formula, not in the memory.
_CLAIM_BOILER = frozenset(
    {
        "discussed", "talked", "about", "weeks", "ago", "last", "time",
        "told", "specifically", "wanted", "back", "then", "hablamos",
        "dijiste", "contaste", "hace", "unas", "semanas", "ultima",
        "última", "antes", "querias", "querías", "decidiste", "remember",
        "something", "similar", "actually",
    }
)

_PAST_CLAIM = re.compile(
    r"(?i)"
    r"("
    r"\bwe\s+(discussed|talked about)\b"
    r"|\ba few weeks ago\b"
    r"|\bweeks ago\b"
    r"|\blast time we\b"
    r"|\byou told me\b"
    r"|\byou specifically wanted\b"
    r"|\bback then\b"
    r"|\bhablamos\b"
    r"|\bme (dijiste|contaste)\b"
    r"|\bhace (unas )?semanas\b"
    r"|\bla (última|ultima) vez\b"
    r"|\bantes (querías|querias|decidiste)\b"
    r")"
)


@dataclass
class UnderstandingContext:
    current: str = ""
    past: str = ""
    safety: str = ""
    support_text: str = ""
    episodes: list = field(default_factory=list)


class HashingEncoder:
    """Stable local fallback when MiniLM cannot load. Not a paraphrase model."""

    name = "hash256"

    def encode(self, texts, normalize_embeddings=True, convert_to_numpy=True):
        if isinstance(texts, str):
            texts = [texts]
        dim = 256
        rows = []
        for text in texts:
            vec = np.zeros(dim, dtype=np.float32)
            for tok in content_tokens(text):
                digest = hashlib.blake2s(
                    tok.encode("utf-8"), digest_size=2
                ).digest()
                vec[int.from_bytes(digest, "little") % dim] += 1.0
            norm = float(np.linalg.norm(vec))
            if norm:
                vec /= norm
            rows.append(vec)
        if not rows:
            return np.zeros((0, dim), dtype=np.float32)
        return np.stack(rows)


class _NamedEncoder:
    def __init__(self, inner, name: str):
        self._inner = inner
        self.name = name

    def encode(self, texts, normalize_embeddings=True, convert_to_numpy=True):
        return self._inner.encode(
            texts,
            normalize_embeddings=normalize_embeddings,
            convert_to_numpy=convert_to_numpy,
        )


def resolve_encoder(encoder=None):
    if encoder is not None:
        return encoder
    try:
        from agents.intent_router import get_embedding_model

        return _NamedEncoder(get_embedding_model(), "minilm-l6-v2")
    except Exception:
        return HashingEncoder()


def encode_matrix(texts: list[str], encoder=None) -> tuple[np.ndarray, str]:
    enc = resolve_encoder(encoder)
    if not texts:
        return np.zeros((0, 1), dtype=np.float32), getattr(enc, "name", "custom")
    arr = enc.encode(
        list(texts),
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    matrix = np.asarray(arr, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix.reshape(1, -1)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    matrix = matrix / norms
    return matrix, getattr(enc, "name", "custom")


def phrase_signal(utterance: str) -> SafetyLevel:
    """Conservative phrase hit. Context and urgency stay with the model."""
    text = utterance or ""
    if _HIGH_RISK.search(text):
        return SafetyLevel.HIGH_RISK
    if _AMBIGUOUS.search(text):
        return SafetyLevel.AMBIGUOUS
    return SafetyLevel.NORMAL


def _is_short_followup(text: str) -> bool:
    return _SHORT_FOLLOWUP.match((text or "").strip()) is not None


def resolve_safety(user_turns: list[str] | None) -> SafetyLevel:
    """Latest user turn, or up to two consecutive short replies after a signal.

    Only user messages belong here. A concrete turn uses its own signal,
    so a prevention talk or a new request does not inherit an older one.
    """
    turns = [turn.strip() for turn in (user_turns or []) if (turn or "").strip()]
    if not turns:
        return SafetyLevel.NORMAL
    own = phrase_signal(turns[-1])
    if own is not SafetyLevel.NORMAL:
        return own
    if not _is_short_followup(turns[-1]):
        return SafetyLevel.NORMAL
    hops = 0
    for previous in reversed(turns[:-1]):
        hops += 1
        if hops > _FOLLOWUP_WINDOW:
            return SafetyLevel.NORMAL
        if _is_short_followup(previous):
            continue
        return phrase_signal(previous)
    return SafetyLevel.NORMAL


def safety_note(level: SafetyLevel) -> str:
    if level is SafetyLevel.HIGH_RISK:
        return HIGH_RISK_NOTE
    if level is SafetyLevel.AMBIGUOUS:
        return AMBIGUOUS_NOTE
    return ""


def claims_ungrounded_past(answer: str, support: str) -> bool:
    """True when the reply cites a shared past the host did not supply."""
    if not _PAST_CLAIM.search(answer or ""):
        return False
    specifics = content_tokens(answer) - _CLAIM_BOILER
    if not specifics:
        return True
    return len(specifics & content_tokens(support)) < 1


def best_supersede_candidate(
    content: str,
    theme: str,
    notes: list[MemoryEntry],
    encoder=None,
) -> MemoryEntry | None:
    """Retire a current decision/goal only when the new one is almost the same topic."""
    if theme not in AUTO_SUPERSEDE_THEMES:
        return None
    current = [
        note
        for note in notes
        if note.theme == theme and note.status != "past"
    ]
    if not current:
        return None
    try:
        matrix, _ = encode_matrix(
            [content] + [note.content for note in current],
            encoder,
        )
    except Exception:
        return None
    if matrix.shape[0] < 2:
        return None
    scores = matrix[1:] @ matrix[0]
    idx = int(np.argmax(scores))
    if float(scores[idx]) < SUPERSEDE_THRESHOLD:
        return None
    return current[idx]


def _when(entry: MemoryEntry) -> str:
    return entry.updated_at or entry.created_at or ""


def _fit(header: str, lines: list[str], budget: int) -> str:
    if not lines:
        return ""
    kept = [header]
    used = len(header)
    for line in lines:
        extra = len(line) + 1
        if used + extra > budget:
            break
        kept.append(line)
        used += extra
    if len(kept) == 1:
        return ""
    return "\n".join(kept)


def _ranked(
    utterance: str,
    notes: list[MemoryEntry],
    encoder,
    threshold: float,
) -> list[MemoryEntry]:
    if not notes or not (utterance or "").strip():
        return []
    try:
        matrix, _ = encode_matrix(
            [utterance] + [note.content for note in notes],
            encoder,
        )
    except Exception:
        return []
    if matrix.shape[0] < 2:
        return []
    scores = matrix[1:] @ matrix[0]
    ranked = [
        (float(score), note)
        for score, note in zip(scores, notes)
        if float(score) >= threshold
    ]
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [note for _, note in ranked]


def assemble_understanding(
    utterance: str,
    notes: list[MemoryEntry],
    episodes: list | None = None,
    *,
    encoder=None,
    recent_text: str = "",
    threshold: float = RETRIEVAL_THRESHOLD,
    user_turns: list[str] | None = None,
) -> UnderstandingContext:
    turns = user_turns if user_turns is not None else [utterance]
    safety = safety_note(resolve_safety(turns))
    recent = (recent_text or "").strip()
    if not continuity_applies(utterance):
        return UnderstandingContext(
            safety=safety,
            support_text=recent,
        )

    standing = sorted(
        (
            note
            for note in notes
            if note.status != "past" and note.theme in STANDING_THEMES
        ),
        key=_when,
        reverse=True,
    )
    standing_ids = {note.id for note in standing}
    current = _fit(
        CURRENT_HEADER,
        [f"- [current/{note.theme}] {note.content}" for note in standing],
        CURRENT_CHAR_BUDGET,
    )

    pool = [note for note in notes if note.id not in standing_ids and note.theme]
    past_lines: list[str] = []
    for note in _ranked(utterance, pool, encoder, threshold):
        label = "past" if note.status == "past" else note.status
        past_lines.append(f"- [{label}/{note.theme}] {note.content}")

    for episode in episodes or []:
        snippet = (getattr(episode, "snippet", "") or "").strip()
        if not snippet:
            continue
        past_lines.append(snippet if snippet.startswith("-") else f"- {snippet}")

    past = _fit(PAST_HEADER, past_lines, PAST_CHAR_BUDGET)
    support = "\n".join(part for part in (current, past, recent) if part)
    return UnderstandingContext(
        current=current,
        past=past,
        safety=safety,
        support_text=support,
    )
