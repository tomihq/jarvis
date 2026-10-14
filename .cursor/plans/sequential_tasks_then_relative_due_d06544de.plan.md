---
name: Sequential tasks then relative due
overview: Reordenar el flujo a “una tarea → decisión → siguiente” (sin pre-encolar proposes), luego modelar `due` como unión discriminada absoluto/relativo, implementar resolución relativa determinista en el host, y fijar el contrato con tests de regresión.
todos:
  - id: phase1-sequential
    content: Prompt teaches sequential A→resolve→B; host rejects extra propose as defense; rewrite queue tests; Natalia/Emilia isolation
    status: completed
  - id: phase2-due-union
    content: Add discriminated due resolver + flat due_type tool args; nest due in pending; migrate propose/revise absolute path
    status: completed
  - id: phase3-relative
    content: Implement relative amount/unit → due_utc in datetime_convert; update temporal prompts
    status: completed
  - id: phase4-tests
    content: Full due_type contract matrix (valid absolute/relative + all invalids) + isolation; run make test
    status: completed
isProject: false
---

# Sequential task units + discriminated due

## Design decisions (locked)

1. **Multi-task:** Prompt teaches sequential orchestration; host enforces it as defense. At most one confirmation pending. A second propose while one is active is **rejected with a nudge**, not queued. After confirm/discard, the LLM proposes the next remaining item from the original request (same agent loop OK). The FIFO queue path for tasks/reminders goes away as the multi-item contract.
2. **Division of labor:** The prompt is the normal orchestration mechanism (model should not batch-propose). The host rejection is a backstop so a misbehaving model cannot bind Task B while Task A is still open — not the intended steady-state control loop.
3. **Time shape:** Conceptual model is nested `due` (absolute | relative). Tool callables stay flat (Ollama schemas) with an explicit `due_type` discriminator; the host builds the nested pending payload and rejects illegal combinations.
4. **Relative:** LLM emits `{due_type: relative, amount, unit}`; host adds to `now` and freezes `due_utc`. No NL regex parsing.

```mermaid
flowchart TD
  utterance[User utterance]
  llm[LLM identifies N tasks conceptually]
  propose1[Propose Task 1 only]
  decide1[User confirm / revise / discard]
  propose2[Propose Task 2 only]
  decide2[User confirm / revise / discard]
  utterance --> llm --> propose1 --> decide1 --> propose2 --> decide2
```

```mermaid
flowchart TD
  due[due]
  abs[absolute: local_datetime]
  rel[relative: amount + unit]
  host[Host normalize]
  utc[due_utc frozen in pending]
  due --> abs --> host
  due --> rel --> host
  host --> utc
```

---

## Phase 1 — Utterance → one task at a time

**Host contract change** in [`tools/task_tools.py`](tools/task_tools.py) `_submit_confirmation`:

- If `USER_CONFIRMATION` is held and the new payload is **not** the same target → return `ok: false` with a clear error: finish active confirm/revise/discard first, then propose the next item. **Do not call** `actions.submit` (no queue).
- Keep `_same_confirmation_target` → `revise_active` for corrections mis-issued as propose.

**Confirm/discard:** stop depending on `next_pending` / `next_ask` from queue promotion for the happy path. After resolve, there is simply no active confirmation; the model may issue the next propose in the same `Agent.ask` loop.

**Coordinator:** leave [`state/action_coordinator.py`](state/action_coordinator.py) queue primitives in place (generic exclusive-resource infra), but task/reminder tools no longer enqueue. Optionally simplify docs/tests so task flows never assert `queued=True`.

**Prompts** ([`prompts/tools/tasks.md`](prompts/tools/tasks.md), [`prompts/tools/reminders.txt`](prompts/tools/reminders.txt)):

Replace “queue all then confirm in order” with an **explicit sequential walkthrough** so the model operates inside the contract without relying on host “no”s:

```text
User: A and B and C

→ identify conceptually A, B, C (do not propose all)
→ propose A only
→ wait for confirm / revise / discard

[confirmation resolved]

→ now propose B only
→ wait

[confirmation resolved]

→ now propose C
```

Rules to spell out in the prompt (not only imply):

- Mentally split the utterance into ordered independent items.
- **Propose exactly one** item that needs confirmation; then stop and speak that ask.
- Do **not** issue propose calls for B/C in the same turn as A (batch propose is wrong even if the host would reject them).
- After the active item is confirmed or discarded, if earlier items from the same request remain undone, **propose the next one immediately** (same agent loop / next tool round is fine).
- Never propose a later item while one is still active.
- Keep “active interaction takes precedence” examples (revise/confirm/discard of the active item only).

Host reject-on-second-propose stays as **defense** if the model still batches; success is measured by the model following the prompt, not by frequent host errors.

**Grounding** ([`agents/tool_grounding.py`](agents/tool_grounding.py)):

- Drop / rewrite assumptions that a queued propose returns `ask=None` and that confirm surfaces `next_ask` from the queue.
- Keep: unresolved active → re-speak active ask; affirmative → confirm; correction → revise.

**Tests to rewrite** (contract, not queue mechanics):

- [`tests/test_action_coordinator.py`](tests/test_action_coordinator.py): second propose while active → error, active unchanged; after confirm, second propose can succeed with **its own** time.
- [`tests/test_tasks_grounding.py`](tests/test_tasks_grounding.py): remove “queued ask suppressed” cases that depend on `queued=True`; keep Natalia-active-must-not-speak-Emilia.

**Isolation contract test** (Phase 1, before relative):

```text
propose Natalia @ T1 → active
propose Emilia @ T2 while active → rejected
confirm Natalia → stored due == T1
propose Emilia @ T2 → active
confirm Emilia → stored due == T2 (never T1)
```

---

## Phase 2 — `due` as one entity

Add a small resolver in [`tools/datetime_convert.py`](tools/datetime_convert.py) (or a thin helper next to `_build_pending`):

```text
due = {
  "type": "absolute", "local_datetime": "..."
} | {
  "type": "relative", "amount": int, "unit": "seconds"|"minutes"|"hours"|"days"|"weeks"|"months"|"years"
}
→ (due_utc, local_label, error)
```

**Tool surface** (flat, discriminator-first), e.g. on `tasks_propose_deadline` / `reminders_propose` / `tasks_revise_pending`:

- `due_type: str` — `"absolute"` | `"relative"`
- `local_datetime: str | None` — required iff absolute
- `relative_amount: int | None` — required iff relative
- `relative_unit: str | None` — required iff relative

Host validation (reject, do not coerce):

- unknown `due_type`
- absolute with relative fields set (or missing `local_datetime`)
- relative with `local_datetime` set (or missing amount/unit)
- relative amount ≤ 0 or non-int; unknown unit

Pending payload stores both:

- nested `due` (source of truth for what the model meant)
- frozen `due_utc` / `local_label` / `timezone` (what confirm persists)

Confirm remains zero temporal args.

**Revise:** same discriminator; omitted due fields keep the active pending’s `due` (not a half-merge of absolute+relative).

**Legacy reschedule** (`resolve_due` / `due_in_minutes`): leave as-is for now, or later point reschedule at the same discriminated helper — out of scope unless a test forces it.

---

## Phase 3 — Relative resolution (deterministic)

In `datetime_convert` (no NL regex):

- Resolve against configured timezone `now` (injectable for tests).
- `seconds|minutes|hours|days|weeks` → `timedelta`
- `months|years` → calendar-aware step (e.g. `dateutil.relativedelta` if already a dep, otherwise a small careful helper); document behavior in tests
- Convert result to UTC `Z` + `local_label` (same label style as absolute)

LLM never computes the ISO for relative; absolute path unchanged (`local_datetime` → UTC).

Update prompts: relative expressions → `due_type=relative` + amount/unit; do **not** call `get_current_datetime` to invent an absolute for “in N units” (clock tool remains for absolute anchors like “tomorrow”).

---

## Phase 4 — Contract tests

### Discriminated-union matrix (full contract, not only “sent both”)

| `due_type` | `local_datetime` | `relative_amount` | `relative_unit` | Expect |
|------------|------------------|-------------------|-----------------|--------|
| absolute | X | None | None | OK → correct `due_utc` |
| relative | None | 10 | minutes | OK → correct `due_utc` from frozen `now` |
| relative | None | 1 | seconds | OK |
| relative | None | 1 | years | OK |
| absolute | X | 10 | minutes | invalid (both sides) |
| relative | None | 10 | None | invalid (relative missing unit) |
| relative | None | None | minutes | invalid (relative missing amount) |
| absolute | None | None | None | invalid (absolute missing local_datetime) |
| relative | X | 10 | minutes | invalid (relative must not carry local_datetime) |

Also: unknown `due_type` → invalid; amount ≤ 0 → invalid.

### Sequential isolation

| Case | Expect |
|------|--------|
| Natalia T1 / Emilia T2 sequential | Emilia never gets T1; second propose while active → rejected |

Run full suite: `make test`.

---

## Implementation order

1. Phase 1 host + prompts + grounding + isolation test (no relative yet).
2. Phase 2 discriminator + pending shape + absolute path migrated off bare `local_datetime`-only API.
3. Phase 3 relative math + prompt rules.
4. Phase 4 full contract matrix; fix any fallout in reminder wrappers / docs ([`TECHNICAL.md`](TECHNICAL.md) exclusive-interactions section).

## Out of scope

- Host utterance splitter / counting tasks in code
- NL regex (“in (\d+) minutes”)
- Redesigning undated `tasks_create_many`
- Making the agent loop single-tool-call globally (only confirmation propose is serialized)