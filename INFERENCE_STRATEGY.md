# Inference Strategy

Jarvis is not “always-on LLM thinking.” It is **few, well-placed inferences** — precise enough for a desktop agent **without** needing a frontier-scale model.

## Principle

```text
Call the model only when necessary.
Solve everything else with cheaper, deterministic layers.
```

If the user is idle, or the utterance matches a known command, **Ollama does not run**. Wake-word listening is not LLM inference.

## Why

A useful local assistant is not measured by sustained GPU load. It is measured by:

- perceived latency;
- reasonable energy use;
- predictable behavior;
- enough intelligence for the case — not maximum intelligence every turn.

A larger model does not fix a pipeline that invokes the LLM for everything. First: **do not call**.

## Cost ladder

Cost rises only when the previous layer fails:

```text
Wake word / VAD          → very cheap; rejects silence and noise
Whisper                  → local STT once there is an utterance
Speaker verification     → identity; often skipped inside an auth session
Intent Router (MiniLM)   → known commands → allowlist
Qwen (Ollama)            → open language, tools, conversation
Vision (qwen3-vl)        → locate / visual click / screen explain when needed
```

| Input | Path | Ollama |
|---|---|---|
| Silence / idle | wake-word loop | no |
| “mute” / volume / lock | Intent Router → allowlist | no |
| “open firefox” (known) | Intent Router → allowlist | no |
| “open Brave / Discord / …” | Agent → system tools (discover + launch) | yes |
| Keyboard noise | VAD reject | no |
| Weather / open chat | Agent → `ollama.chat` | yes |
| Visual UI click | Agent + vision | yes, targeted |
| Screen explain / “what is this” | Agent + `computer_inspect` | yes, targeted |

## Precision without a giant LLM

Accuracy comes from **system design**, not parameter count:

1. **Action allowlist** — fixed argv; Whisper text is never interpolated into a shell.
2. **Semantic router** — short-circuits the slow path for frequent intents.
3. **Typed tools** — the model selects tools and arguments; code executes.
4. **Bounded prompts and registry** — less ambiguity, less invention.
5. **Bounded session memory** — short history; no novel re-prefill every turn.
6. **Shared state outside the agent** — SessionMemory, LongTermMemory, and
   TaskStore are Jarvis services. The LLM path uses `memory_*` / `tasks_*`
   tools; orchestration may also call the same stores deterministically
   (e.g. list tasks) without inventing a second source of truth.
7. **Context builder (per turn)** — only core packs (memory, tasks, weather,
   web) plus domain packs whose triggers match the utterance (or recent
   session tools). Open-world facts go through `web_search`, not a skill library.
8. **LLMClient + ModelRouter** — the coordinator uses
   `models.coordinator` (cheap/local). Specialists use
   `models.specialists.{code,research,write}` via `ask_specialist` /
   `run_job`, sandboxed (no PC/Spotify/TV). Missing cloud keys fall back
   to Ollama; specialists never own the mic.

With that, a small local model is enough for the slow path. The goal is not to
beat a cloud frontier model; it is to **decide well with little compute**.

## Energy scale (order of magnitude)

Measured on an RTX 3060 with Jarvis’s real system prompt:

| Workload | GPU energy (order of magnitude) |
|---|---|
| Warm medium chat turn | ~**0.02–0.03 Wh** per inference |
| Intensive day (100–200 LLM turns) | still **a few Wh** of LLM compute |
| AAA game, ultra, ~3 hours (GPU near TGP) | **hundreds of Wh** GPU alone |

Design reading:

```text
Short inference spikes  ≪  sustained gaming-class load
Few filtered calls      ≫  “leave the model always thinking”
```

`keep_alive` may keep weights in VRAM for a few minutes after the last chat. That is residency, not idle reasoning. True idle (no `agent.ask`) means no `ollama.chat`.

## Product rule

Before adding model smarts, ask:

1. Can this be solved without an LLM (command, heuristic, direct tool)?
2. Can the prompt / tools be tightened so a 4B succeeds?
3. Is another inference (vision, tool round) required, or does one call suffice?

If (1) is yes — **do not use the model**.
