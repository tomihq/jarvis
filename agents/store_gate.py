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
    "remove all my tasks",
    "delete all tasks except today's",
    "remove all the tasks except the today tasks",
    "borrá las tareas menos las de hoy",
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

# Creates: the extractor has nothing to do with these, and when it is run
# on them anyway it has misread "create a task to …" as list_tasks (the
# user then heard "No changes were made to the tasks"). Used only to keep
# the vocabulary booster below from forcing the extractor on an utterance
# that reads more like a create than like a store query.
CREATE_REQUEST_EXAMPLES: tuple[str, ...] = (
    "create a task to call John tomorrow",
    "create a task to go to the gym tomorrow night",
    "add a task: buy milk",
    "add a new task for Friday",
    "remind me to call mom at 9",
    "remind me to go to the dentist tomorrow at 9",
    "set a reminder for tomorrow at 8",
    "add a reminder to buy the tickets tonight",
    "I'd like to add a new reminder",
    "we're going out tomorrow, remind me",
    "remember that I prefer short answers",
    "schedule a meeting for Friday",
    "creá una tarea para llamar a Juan",
    "agregá una tarea para mañana",
    "recordame mañana a las 9 que llame a mamá",
    "poné un recordatorio para las 8",
    "acordate que prefiero respuestas cortas",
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
        create_examples: tuple[str, ...] = CREATE_REQUEST_EXAMPLES,
        encoder: Any = None,
    ) -> None:
        self.threshold = threshold
        self.examples = examples
        self.create_examples = create_examples
        self._encoder = encoder
        self._matrix: np.ndarray | None = None
        self._create_matrix: np.ndarray | None = None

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
        self._create_matrix = self._encoder.encode(
            list(self.create_examples),
            normalize_embeddings=True,
            convert_to_numpy=True,
        )

    def _scores(self, text: str) -> tuple[float, str, float, str]:
        self._ensure()
        assert self._matrix is not None and self._create_matrix is not None
        vec = self._encoder.encode(
            text,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        sims = self._matrix @ vec
        idx = int(np.argmax(sims))
        csims = self._create_matrix @ vec
        cidx = int(np.argmax(csims))
        return (
            float(sims[idx]),
            self.examples[idx],
            float(csims[cidx]),
            self.create_examples[cidx],
        )

    def score(self, text: str) -> tuple[float, str]:
        """(best cosine, matching store example) for diagnostics."""
        best, example, _, _ = self._scores(text)
        return best, example

    def might_be_store_query(self, text: str) -> bool:
        """True → run the extractor. False → the utterance is plainly not a store query."""
        clean = (text or "").strip()
        if not clean:
            return False
        start = time.perf_counter()
        try:
            best, example, create, create_example = self._scores(clean)
        except Exception as exc:
            # Encoder unavailable: never block the deterministic path.
            print(f"[store:gate] unavailable ({exc}); running extractor")
            return True
        elapsed = (time.perf_counter() - start) * 1000
        if best >= self.threshold:
            print(
                f"[store:gate] run extractor score={best:.3f} "
                f"(~{example!r}) time={elapsed:.1f}ms"
            )
            return True
        # Below threshold: the vocabulary booster adds recall, except when
        # the utterance reads more like a create ("create a task to …").
        hay = clean.casefold()
        if any(word in hay for word in _STORE_VOCAB):
            if create > best:
                print(
                    f"[store:gate] skip extractor — reads as create "
                    f"{create:.3f} (~{create_example!r}) > store {best:.3f} "
                    f"time={elapsed:.1f}ms"
                )
                return False
            print(
                f"[store:gate] run extractor (vocabulary) score={best:.3f} "
                f"(~{example!r}) time={elapsed:.1f}ms"
            )
            return True
        print(
            f"[store:gate] skip extractor score={best:.3f} "
            f"(~{example!r}) time={elapsed:.1f}ms"
        )
        return False


class AlwaysRunGate:
    """Test/compat gate: behaves like the pre-gate world (extractor every turn)."""

    def might_be_store_query(self, text: str) -> bool:
        return bool((text or "").strip())
