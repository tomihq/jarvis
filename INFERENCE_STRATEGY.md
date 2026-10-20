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
9. **Research dig = LangGraph** — `role=research` runs
   `agents/research_graph.py` (StateGraph: model ↔ sandboxed tools →
   structured report). Code/write still use the classic specialist loop.
   The coordinator, confirms, and TTS stay host-owned outside the graph.
10. **Self-hosted providers** — prefer models you host:
    - `provider: ollama` (default native client)
    - `provider: http_chat` + `base_url` (any server exposing
      `/chat/completions`; optional `api_key_env` naming a secret in
      env / `secrets.env` — never a vendor-specific key name in code)

Example profile snippet for a stronger local research model:

```json
"models": {
  "coordinator": {"provider": "ollama", "model": "qwen3:4b-instruct"},
  "specialists": {
    "research": {
      "provider": "http_chat",
      "model": "qwen2.5:14b",
      "base_url": "http://127.0.0.1:11434/v1"
    },
    "code": {"provider": "ollama", "model": "qwen3:4b-instruct"},
    "write": {"provider": "ollama", "model": "qwen3:4b-instruct"}
  }
}
```

With that, a small local model is enough for the slow path. Hard digs can
use a stronger self-hosted model behind Jarvis via `http_chat`.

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

## Latency per turn (warm model)

Measured on an RTX 3060, `llama3.1:8b`, ~9.4k-token coordinator prompt
(29 tool schemas + prompt files + profile + history). Trivial turn
("I'm fine thanks"):

| | before | after |
|---|---|---|
| Ollama model reloads per turn | 2 (`num_ctx` 2048 → 16384 → 2048) | 0 |
| Tokens re-evaluated per turn | ~9.4k cold / ~3.6k warm | ~50–150 |
| Extractor inference (8B, JSON) | every turn (~1.5s) | only on store-like utterances |
| Wall time to first token | ~10s | ~0.3–0.5s |

What makes it cheap, and what must stay true:

1. **One `num_ctx` per model.** Every call that targets the coordinator
   model sends `config.CTX_LENGTH`. Ollama keys the loaded runner on context
   size; a different value is a full reload plus an empty KV cache.
   Guarded by `tests/agents/test_llm_options.py`.
2. **Static → dynamic prompt order.** llama.cpp reuses the KV cache for the
   longest matching *prefix*. Tool schemas and prompt files go first; the
   clock, session events and pending confirmation go last
   (`agents/runtime.py::system_content`). The stock `llama3.1` template puts
   tools in the last user message, so `OllamaClient` transparently swaps in
   `jarvis-<model>` — same weights, template with tools at the head of the
   system block (`agents/ollama_models.py`). Guarded by
   `tests/agents/test_prefix_cache.py` and `test_ollama_models.py`.
3. **Stable tool set across ordinary turns.** Changing the tool set between
   turns costs a KV swap (~1s) or a re-evaluation (~5s). A "fewer tools for
   chit-chat" fast path was measured *slower* than keeping the core set, and
   it hides capabilities — do not add one.
4. **Gate the extractor.** `agents/store_gate.py` (MiniLM, ~5ms) skips the
   extractor when the utterance is plainly not about listing/deleting
   reminders, tasks or memory. False positives cost one extractor call;
   false negatives still work through the coordinator's tools.

Read the per-call line to tell cache hits from cold prefills:

```text
[agent:timing] load=0.00s prefill=9412tok/0.03s gen=8tok/0.15s wall=0.52s   # prefix hit
[agent:timing] load=2.99s prefill=9366tok/5.41s gen=24tok/0.49s wall=8.43s  # reload + cold
```

Optional server-side knobs (systemd override, `sudo systemctl edit ollama`):

```ini
[Service]
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
```

Ollama ≥ 0.32 already runs `--flash-attn auto` on CUDA; `q8_0` halves the KV
cache VRAM (16k ctx: ~2.1 GB → ~1.1 GB), useful when Whisper and the LLM
share a 12 GB card. Check with `ollama ps` that the model stays `100% GPU`.

## Product rule

Before adding model smarts, ask:

1. Can this be solved without an LLM (command, heuristic, direct tool)?
2. Can the prompt / tools be tightened so a 4B succeeds?
3. Is another inference (vision, tool round) required, or does one call suffice?

If (1) is yes — **do not use the model**.
