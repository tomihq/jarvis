"""Cheap semantic pre-gate for the store extractor.

The extractor (``agents.store_extractor``) is an 8B inference with its own
prompt. Running it on *every* utterance cost ~1.5s per turn even with a warm
model (prefill + JSON generation + swapping the agent's cached prefix in and
out), and for the vast majority of turns ("I'm fine thanks", "Ok", "what's
the weather") the answer was always ``general``.

This gate answers a much simpler question with the MiniLM encoder that is
already loaded for the intent router (~5ms): *could this utterance be about
listing / deleting reminders or tasks, or reading memory?* If clearly not,
the extractor is skipped and the turn goes straight to the coordinator.

It is tuned for recall, not precision: a false positive only costs one
extractor call (which then says ``general``); a false negative is still
handled by the coordinator's own tools (``reminders_list``, ``memory_recall``,
...), just without the deterministic fast path. The semantic score is the
policy; the short vocabulary check below only ever *adds* extractor calls.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

# Max cosine similarity against any example below which we skip the
# extractor. Calibrated: ordinary chat / commands score <= ~0.36, store
# queries >= ~0.45 (see tests/agents/test_store_gate.py).
STORE_GATE_THRESHOLD = 0.40

STORE_QUERY_EXAMPLES: tuple[str, ...] = (
    # list reminders
    "show my reminders",
    "what reminders do I have",
    "list my pending reminders",
    "what do I have scheduled",
    "what's on my agenda today",
    "do I have any reminders",
    "what have I got coming up",
    "anything scheduled for tomorrow",
    "what did I ask you to remind me",
    "qué recordatorios tengo",
    "mostrame mis recordatorios",
    "tengo algo agendado",
    # delete reminders (all / all except one)
    "cancel all my reminders",
    "delete my reminders",
    "clear my reminders",
    "forget all the reminders",
    "remove every reminder except talk to claude",
    "delete all of them except the dentist one",
    "cancel all except that one",
    "cancelá todos los recordatorios",
    "borrá los recordatorios menos ese",
    # list tasks
    "show my tasks",
    "what tasks do I have",
    "list my open tasks",
    "what's pending",
    "what do I still have to do",
    "what's on my plate",
    "qué tareas tengo",
    "tengo algo pendiente",
    # list memory
    "what do you remember about me",
    "what do you know about me",
    "show my memories",
    "what have you stored about me",
    "list what you remember",
    "what are my preferences",
    "qué sabés de mí",
    "qué recordás de mí",
    # recall memory
    "do you remember what I said about the project",
    "what did we decide about the deploy",
    "what did we decide last time",
    "what did we agree on about the api",
    "what did we talk about regarding the trip",
    "recall my preference about answers",
    "what did I tell you about my sister",
    "te acordás de lo que dije del proyecto",
    "qué decidimos sobre el proyecto",
)

# Domain vocabulary that always earns an extractor call (recall booster).
_STORE_VOCAB: tuple[str, ...] = (
    "reminder",
    "recordatorio",
    "task",
    "tarea",
    "remember",
    "recordás",
    "recuerdas",
    "acordás",
    "acuerdas",
    "memory",
    "memories",
    "memoria",
    "pending",
    "pendiente",
    "scheduled",
    "agendado",
)


class StoreGate:
    """Lazy MiniLM-backed gate. Construct freely; the encoder loads on first use."""

    def __init__(
        self,
        *,
        threshold: float = STORE_GATE_THRESHOLD,
        examples: tuple[str, ...] = STORE_QUERY_EXAMPLES,
        encoder: Any = None,
    ) -> None:
        self.threshold = threshold
        self.examples = examples
        self._encoder = encoder
        self._matrix: np.ndarray | None = None

    def _ensure(self) -> None:
        if self._matrix is not None:
            return
        if self._encoder is None:
            from agents.intent_router import get_embedding_model

            self._encoder = get_embedding_model()
        self._matrix = self._encoder.encode(
            list(self.examples),
            normalize_embeddings=True,
            convert_to_numpy=True,
        )

    def score(self, text: str) -> tuple[float, str]:
        """(best cosine, matching example) for diagnostics."""
        self._ensure()
        assert self._matrix is not None
        vec = self._encoder.encode(
            text,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        sims = self._matrix @ vec
        idx = int(np.argmax(sims))
        return float(sims[idx]), self.examples[idx]

    def might_be_store_query(self, text: str) -> bool:
        """True → run the extractor. False → the utterance is plainly not a store query."""
        clean = (text or "").strip()
        if not clean:
            return False
        hay = clean.casefold()
        if any(word in hay for word in _STORE_VOCAB):
            return True
        start = time.perf_counter()
        try:
            best, example = self.score(clean)
        except Exception as exc:
            # Encoder unavailable: never block the deterministic path.
            print(f"[store:gate] unavailable ({exc}); running extractor")
            return True
        passed = best >= self.threshold
        print(
            f"[store:gate] {'run' if passed else 'skip'} extractor "
            f"score={best:.3f} (~{example!r}) "
            f"time={(time.perf_counter() - start) * 1000:.1f}ms"
        )
        return passed


class AlwaysRunGate:
    """Test/compat gate: behaves like the pre-gate world (extractor every turn)."""

    def might_be_store_query(self, text: str) -> bool:
        return bool((text or "").strip())
