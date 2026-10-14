---
name: Memory write policy
overview: Introduce a host-owned Memory Write Policy that authorizes `memory_remember` from user-utterance provenance + durable candidate shape, so the model proposes writes but cannot persist without host approval — fixing the "Hello" failure without a growing imperative denylist.
todos:
  - id: policy-module
    content: Add state/memory_write_policy.py with candidate + authorize (complete / authorized / durable) and stable reject codes
    status: completed
  - id: wire-tool
    content: Bind turn user_text in agent.ask; gate memory_remember before LongTermMemory.remember
    status: completed
  - id: grounding-codes
    content: Differentiate incomplete vs not_authorized/not_durable in tool_grounding (no false clarify ask)
    status: completed
  - id: prompt-docs
    content: Tighten memory.md host-reject wording; update KNOWN_LIMITATIONS
    status: completed
  - id: test-matrix
    content: Policy + integration matrix tests; fix stress thanks-persist contract; make test-memory
    status: completed
isProject: false
---

# Memory Write Policy (host authorization)

## Diagnosis

Live failure:

1. User preference turn correctly persisted (`be more warm and friendly`).
2. Follow-up `So, say hello!` → model called `memory_remember(content="Hello")`.
3. Host accepted it (concrete non-placeholder string).
4. Grounding rewrote the spoken answer to `Got it — I'll remember that (Hello).`

The prompt in [`prompts/tools/memory.md`](prompts/tools/memory.md) already states opt-in intent and ACTION vs MEMORY. The gap is architectural: **write path is still LLM → tool → DB** with only completeness checks ([`tools/memory_tools.py`](tools/memory_tools.py) `_norm_content`). That matches the limitation already documented in [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) (“no full content allowlist”).

A `startswith("say ")` denylist is rejected as the fix. Same class of bug recurs for `tell me a joke`, weather, etc.

```mermaid
flowchart TB
  utterance[user_utterance]
  model[LLM proposes memory_remember]
  policy[MemoryWritePolicy]
  store[LongTermMemory]
  grounding[tool_grounding]

  utterance --> model
  model -->|"candidate + host provenance"| policy
  policy -->|authorized| store
  policy -->|rejected code| grounding
  store --> grounding
```

## Design choice (locked)

**Host computes authorization from the current user utterance** (provenance). The model must not supply a trusted `explicit=true` flag.

Authorization is **positive allow**, not action denylist:

- **Persist markers** — remember / store / save / don't forget / keep for later / future sessions / etc. (EN+ES, same spirit as existing vague-remember detection).
- **Lasting preference / identity frames** — e.g. `I prefer…`, `Call me…`, `Don't call me…`, `I always want…` (covers the matrix rows that should persist without the word “remember”).
- **Turn-scoped instructions** (`in your next answer…`, bare imperatives, questions) → **not authorized**.

Second axis: **candidate durability** — content must be a lasting preference/fact/decision/project-style proposition (reuse + extend incompleteness checks). Bare speech tokens as content (`Hello`, `a joke`) fail durability when they are not authorized as a *persistent instruction* under an explicit remember (e.g. `Remember: say hello first` → allowed as stored instruction; `Say hello` → rejected for lack of auth before content shape matters).

Ambiguous `Remember: say hello` with no clearer referent: allow only if content is non-placeholder **and** persist marker present; do not invent fillers (existing rule).

Aligns with local-first vision ([`.cursor/plans/local-first_ai_runtime_aaf71926.plan.md`](.cursor/plans/local-first_ai_runtime_aaf71926.plan.md)): Policy Engine on the write path; Phase 1 firewall remains egress. This slice is **write authorization**, not sensitivity/firewall.

## Implementation

### 1. New module: `state/memory_write_policy.py`

Pure functions, no I/O:

- `MemoryWriteCandidate(content, kind, scope, always_inject, user_text)`
- `PolicyDecision(ok: bool, code: str | None, error: str | None)`
- `authorize_memory_write(candidate) -> PolicyDecision`

Checks in order:

1. **complete** — delegate to existing `memory_content_incomplete` (placeholders / intent-as-content).
2. **authorized** — host classifier on `user_text` (persist marker **or** lasting pref/identity frame). No list of `say/tell/open…`.
3. **durable** — content looks like lasting memory substance (preference/fact/decision/project proposition or lasting instruction), not a one-shot speech object. Prefer structural signals (length + propositional cues + kind consistency) over “ban hello”.
4. **Optional soft dedupe later** — out of scope for this PR unless trivial exact-match skip; do not block the policy ship on it.

Reject codes (stable for grounding/tests):

- `incomplete` — ask what to store
- `not_authorized` — no persistence signal in utterance
- `not_durable` — content is not lasting memory substance

### 2. Wire provenance into the tool boundary

In [`agents/agent.py`](agents/agent.py) `ask()` (where `text` is already known):

- Bind turn utterance for memory tools before the loop (e.g. `memory_tools.set_turn_user_text(text)` / clear in `finally`).

In [`tools/memory_tools.py`](tools/memory_tools.py) `memory_remember`:

- Build candidate with host `user_text`.
- Run `authorize_memory_write` **before** `_store().remember`.
- Return `{"ok": False, "error": ..., "code": ...}` on reject — never persist.

Do **not** trust model-supplied provenance fields. If we later add optional `reason` for logging only, ignore it for authorization.

### 3. Grounding: reject ≠ “ask what to remember”

Today any failed remember with “ask the user” / “placeholder” forces [`MEMORY_ASK_FALLBACK`](agents/tool_grounding.py). That is wrong for `not_authorized` / `not_durable` on an action turn — the user wanted a greeting, not a clarify.

Update `observe` / `review`:

- `incomplete` → keep current ask path.
- `not_authorized` / `not_durable` → no memory confirmation; **do not** force ask; if the model claimed remember success, retry/nudge to answer the user request without memory (existing claim grounding).

Successful authorized writes keep the confirmation rewrite.

### 4. Prompt: keep conceptual, no denylist growth

[`prompts/tools/memory.md`](prompts/tools/memory.md) already has the ACTION vs MEMORY framing. Small edit only if needed: state that the **host rejects unauthorized writes**, and treat that error as “respond/act normally”, not “ask what to remember”.

### 5. Docs

Update [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) memory section: host now requires persistence authorization + durable candidate; still not a full semantic NLU system; edge cases remain.

Optionally one sentence in the local-first plan under Policy Engine: write gate lands here.

### 6. Test matrix (conceptual boundary)

New tests under `tests/memory/` (policy unit + tool integration), not a single `say hello` regex test:

| User text | Expected |
|-----------|----------|
| `Say hello` | reject `not_authorized` |
| `Tell me a joke` | reject `not_authorized` |
| `What's the weather?` | reject `not_authorized` |
| `In your next answer say hello` | reject `not_authorized` |
| `Remember that I like short answers` | accept |
| `I prefer short answers` | accept (lasting pref frame) |
| `Call me Tom` | accept (identity frame) |
| `I always want you to say hello first` | accept (lasting instruction) |
| `Remember: say hello` | accept if content concrete under persist marker |
| `I need you to remember something` | reject incomplete / vague (existing) |
| Model proposes `Hello` on `Say hello` | reject regardless of kind |

Also: grounding must **not** speak `Got it — I'll remember that (Hello).` when policy rejects; model path should be free to greet.

Update stress note in [`tests/stress/test_stress_chaos.py`](tests/stress/test_stress_chaos.py) that currently asserts `"thanks"` still persists — that contract changes under authorization (no persist marker → reject).

Run `make test-memory` (and `make test-changed` after edits). Cross-cutting touch of `agent.py` may warrant agents domain if wiring tests live there.

## Out of scope (this PR)

- User confirmation UI (`require_confirmation: true` from local-first config sketch).
- Sensitivity / Context Firewall (Phase 1 of local-first plan).
- Auto-remember of chat.
- Second LLM classifier for policy (host heuristics first; upgrade later if needed).
- Lexical denylist of imperatives (`say`, `tell me`, `open`…).
