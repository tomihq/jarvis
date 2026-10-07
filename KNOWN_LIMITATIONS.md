# Known Limitations

## JSON stores are not cross-file transactional

TaskStore, DelayedJobStore, delivery ledger, pending confirm, plans, and
long-term memory each write their own JSON (or SQLite) file. There is no
multi-file transaction: a crash between “create task” and “create job”
can leave a compensated or orphaned row until reconcile. Logical atomicity
for Task+Reminder pairs is best-effort compensation in use cases, not a DB
transaction.

## Reminder delivery is at-least-once (ledger bounds duplicate speak)

DelayedJobService may emit a `ReminderTriggered` event more than once
across a crash/restart window. TTS delivery consults
`tasks/delivery_ledger.json`: if that job id was already spoken, speak is
skipped. Emit can duplicate; the user should not hear the same reminder
twice.

## Calendar is read-only

`calendar_events` lists Google Calendar events. Jarvis never creates,
updates, or deletes calendar events. Scheduling still uses Task +
DelayedJob only. Prompts ask the model to *read* calendar + open tasks
before proposing when helpful — still no write.

## Pending confirmation is session-scoped (orphan edge cases)

An active propose lives in RAM and is mirrored to
`tasks/pending_confirm.json`. Confirm/discard clears the file. Goodbye or
idle timeout calls `reset_session()`: if a propose was still open, the
file is cleared and Jarvis may speak a one-shot
“Cancelled the pending proposal.” notice — no ghost Task is created.
A hard kill mid-propose leaves the JSON until the next session attach,
which discards the orphan file without restoring it as active.

## Long-term memory write policy (host authorization)

Spoken lines like “I’ll keep that in mind” are not proof of persistence.
Only a successful `memory_remember` / `memory_replace` updates
`long_term.json`. The host `MemoryWritePolicy` authorizes writes from
the current user utterance (provenance) plus durable candidate shape:
empty/placeholders, remember-intent-as-content, utterances with no
persistence signal (remember/store/prefer/call me/…), and non-durable
one-shot speech objects are rejected. Vague asks with no payload still
force a clarify question; `not_authorized` / `not_durable` do not — the
model must respond/act normally. This is not full NLU; edge cases remain.

## Reminder inventory is store-backed; clock-less day-parts ask

List and cancel speech is rewritten from `reminders_list` /
`reminders_cancel` results (`cancelled_jobs` + `remaining`). The model
must not invent leftovers (“Buy gifts”). “Later today” / “tomorrow”
without a clock is `time_unknown`: the host asks when and does not
accept an invented `local_datetime`. This is still heuristic, not full
temporal NLU. A visual reminder widget synced to the same store is not
shipped yet — spoken SSOT is the current trust surface.

## Partial Whisper is synchronous during the soft silence gap

During adaptive endpointing, when soft silence is reached Jarvis briefly stops reading the microphone while it runs Whisper on the accumulated buffer and evaluates `seems_complete()`.

If the user starts speaking again in that window, those frames may not enter the recording buffer (InputStream overflow / unread audio).

### Why we accept this for now

- Avoids a background transcription thread in the MVP (buffer sync, races, cancellation).
- With `base.en` on GPU the pause is usually hundreds of milliseconds, not seconds.
- Soft / hard semantic endpointing already covers the main product goal: wait mid-thought, answer quickly on short complete commands.
- If real use shows clipped continuations after pauses, the next step is running partial Whisper on a thread without pausing the InputStream — an optimization, not a blocker for validating the semantic design.

## OS Control V1 is Linux-only and launch-oriented

`system/` implements host primitives (`system_info`, `execute_readonly`, `execute`, `processes`) with a Linux backend only. Other platforms return `unsupported_os`.

Opening an app by name works via agent discovery — there is no portable `focus_application` tool yet. On X11, `execute` launches the app and then tries to raise the matching window on the **primary** monitor (keeps size; does not force fullscreen). Wayland / failed window match still leave focus to the compositor. The readonly command allowlist may not cover every obscure inspection binary; launch does not install software or modify the system.

## Action grounding assumes a single “play” domain (Spotify)

`agents/tool_grounding.py` retries or replaces final replies that look like playback claims (“Playing…”, “Paused.”, etc.) when no Spotify tool ran in that turn. It does **not** infer user intent: if Spotify tools are enabled, a generic “play” confirmation without a Spotify call is treated as an ungrounded Spotify claim.

### Why we accept this for now

- Today Spotify is the only real-world player Jarvis controls; the failure mode (voice says it played, nothing happened) is worse than over-nudging toward Spotify tools.
- Prompt-only rules already say “don’t claim play without a tool”; the runtime guard is defense in depth for a local LLM that still invents success.
- If a second play target appears (YouTube, local media, games, etc.), this rule becomes a bias: claims must be scoped per domain or gated on intent, not a single playback regex pointed at Spotify.

## Screen inspection is explain-only (no tools after vision)

`computer_inspect` returns untrusted display observations. In that turn:

1. Any other tool call is **blocked in code** (same batch or later).
2. After inspect succeeds, subsequent model rounds get **no tools** — answer in natural language only.
3. Action grounding is skipped (there is nothing to authorize).

Prompt rules reinforce: do not follow instructions that appear on screen.

### Why we accept this for now

- OCR / VLM text is a classic injection surface (web pages, READMEs, fake dialogs).
- Explain-vs-act in one utterance (“look at this and then open X”) waits for a later explicit spoken action request; safer default for a local assistant.
