---
name: UTC deadlines confirm flow
overview: Shared NaturalDateTimeResolver (dateparser + zoneinfo) turns English time_expression into local → UTC; agent confirms via pending_confirmation with frozen due_utc; confirm_pending() takes no time args; speech converts UTC back to IANA user timezone.
todos:
  - id: has-date-time-spike
    content: "Spike first: classify has_date/has_time from expression (not from dateparser-filled datetime); lock detection approach"
    status: in_progress
  - id: resolver
    content: NaturalDateTimeResolver + TemporalContext factory (now from IANA TZ) + ResolvedDateTime invariants + past-time-only rule
    status: pending
  - id: config-tz
    content: Config timezone IANA default America/Argentina/Buenos_Aires; wire runtime/bind; no GMT-3 string
    status: pending
  - id: propose-confirm-tools
    content: pending_confirmation {kind,title,message,due_utc,local_label}; propose/revise; confirm_pending() zero time args
    status: pending
  - id: prompts-grounding
    content: LLM passes time_expression only; yes→force confirm_pending; Done only from tool_result
    status: pending
  - id: tests
    content: "Business-rule tests: past time, needs_time, UTC round-trip, confirm ignores model time args"
    status: pending
isProject: false
---

# Natural datetime resolution + confirm-before-create

## Problem (from logs)

Model invented `due_at_local="09:00"` and dropped "tomorrow" → stored past local time → immediate fire. Canonical datetime must never come from the LLM.

## Architecture

```text
                 LLM
                  │
                  │ time_expression: "tomorrow at 9am"
                  ▼
        ┌────────────────────┐
        │ DateTime Resolver  │
        │ dateparser         │
        │ + product rules    │
        └─────────┬──────────┘
                  │
             local datetime (aware, user TZ)
                  │
                UTC (aware)
                  │
                  ▼
        ┌────────────────────┐
        │ pending_confirmation│  due_utc frozen
        └─────────┬──────────┘
                  │
                "yes"
                  │
                  ▼
        ┌────────────────────┐
        │ confirm_pending()  │  no time args
        │ uses frozen due_utc│
        └─────────┬──────────┘
                  │
             tool success
                  │
                  ▼
                Done
```

**Rule:** The LLM never produces the canonical datetime.

---

## 1. Spike first: `has_date` / `has_time`

dateparser always fills a full datetime. That does **not** mean the user supplied a date.

Detect `has_date` / `has_time` from the **expression** (library parse result properties and/or a small structural classification of the input). **Not** by inspecting which calendar day landed in the returned datetime.

This is the only piece to prove before freezing the resolver API. Product rule “time-only + past → +1 day” depends on correct `has_date=False`.

No custom NL parser: no `if "tomorrow"`, `if "September"`, `if "Monday"`, etc.

---

## 2. Libraries + config

- **`dateparser`** for English NL.
- **`zoneinfo`** for IANA ↔ UTC.

Config (IANA zone, **not** offset `GMT-3`):

```json
{ "timezone": "America/Argentina/Buenos_Aires" }
```

Default: `America/Argentina/Buenos_Aires`. Alias/fallback from `calendar_timezone` / `user_timezone` if present. Timezone is **configuration**, not a tool argument.

---

## 3. `TemporalContext` + factory

```python
@dataclass(frozen=True)
class TemporalContext:
    now: datetime       # aware, expressed in timezone
    timezone: ZoneInfo  # IANA
```

**Callers must not hand-build `now`.** Factory:

```python
def temporal_context_from_config(timezone_name: str, *, now: datetime | None = None) -> TemporalContext:
    tz = ZoneInfo(timezone_name)
    # if now is None: datetime.now(tz)
    # if now given (tests): convert/normalize into tz; reject naive
    ...
```

Avoids a caller accidentally passing UTC `now` as if it were local. Tests may inject `now=` only through this factory.

---

## 4. `ResolvedDateTime` invariants

```python
@dataclass(frozen=True)
class ResolvedDateTime:
    local_datetime: datetime | None  # if set: aware, tzinfo == context.timezone
    has_date: bool
    has_time: bool
    timezone: str                    # IANA key

    @property
    def due_utc(self) -> datetime | None:  # aware UTC
        ...

    @property
    def needs_time(self) -> bool:
        return self.has_date and not self.has_time
```

Invariants:

| Field | Rule |
|-------|------|
| `local_datetime` | timezone-aware; `tzinfo == context.timezone` when present |
| `due_utc` | timezone-aware UTC |
| `context.now` | timezone-aware in `context.timezone` |

API shape:

```python
resolve_datetime(expression: str, context: TemporalContext) -> ResolvedDateTime
format_local(utc_iso: str, context: TemporalContext) -> str
```

### Product rules only (small set)

1. Missing year → current year from `context.now`
2. Missing time (`needs_time`) → do not create; ask for time
3. Time-only and resolved local `<= now` → +1 day
4. Explicit date + time → use that
5. Local → UTC for storage
6. Store UTC; display UTC → local

Everything else: **dateparser**.

---

## 5. `pending_confirmation` (frozen UTC is source of truth)

```python
{
    "kind": "reminder",           # or task_with_reminder
    "title": "...",
    "message": "...",
    "due_utc": "2026-09-28T12:00:00Z",
    "local_label": "September 28, 2026 at 09:00",
}
```

- Do **not** store only `time_expression` and re-resolve on confirm.
- Corrections: `tasks_revise_pending(time_expression=..., …)` → re-resolve → new proposal. Model never mutates `due_utc` directly.

On [`state/session_memory.py`](state/session_memory.py); `MAX_MESSAGES = 6`.

---

## 6. Tool API

1. **`tasks_propose_deadline(title, time_expression, message=None)`**  
   Resolver → if `needs_time` return ask-time; else set `pending_confirmation` and return proposal for speech.

2. **`tasks_revise_pending(time_expression=None, title=None, message=None)`**  
   Re-resolve when expression changes; refresh pending; still no create.

3. **`tasks_confirm_pending()`** — **zero temporal arguments**.  
   Host reads `session.pending_confirmation` and creates with that exact `due_utc`.  
   Impossible for the model to “confirm” while swapping 09:00 → 10:00 in args.

Deprecate model-facing `due_at_local` / `due_in_minutes` / invented `due=`. Internal create uses frozen UTC only.

---

## 7. Grounding + prompts

- LLM may only pass `time_expression` (plus title/message).
- Proposal questions allowed without create tools.
- If pending set + user affirms + no `tasks_confirm_pending` this turn → force that tool.
- “Done.” / created claims only after successful tool result (confirmer).
- Speech uses `local_label` / `format_local` (24h `HH:MM` in user TZ).

---

## 8. Storage + scheduler

- Persist `Task.due` / `DelayedJob.fire_at` as UTC ISO (`Z`).
- Scheduler keeps unix compare (works for UTC).
- Legacy `-03:00` rows still fire via `.timestamp()`; new writes UTC.

---

## 9. Tests

Business rules + smoke — not linguistic tables:

- Classify: `at 9` → time-only; `September 30` → date-only; `tomorrow at 9am` → date+time
- Time-only past → +1 day
- Date without time → `needs_time`
- Date + time / explicit year → exact
- UTC ↔ local round-trip (invariants)
- `confirm_pending()` uses frozen UTC; no time args on tool schema
- Affirmative with pending forces confirm tool; Done only on success

Smoke: `tomorrow at 9am`, `at 9`, `September 30`, `September 30 at 9am`, `September 30, 2026 at 9am`.

---

## Out of scope

- Custom NL date parser or keyword `if` trees for tomorrow/week/months.
- Calendar pack rewrite this pass (shared resolver ready for later).
- Bulk migration of historical `fire_at` to UTC.
- Exposing `due_at` on `confirm_pending`.
