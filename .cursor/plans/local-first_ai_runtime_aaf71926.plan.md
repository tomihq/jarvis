---
name: Local-first AI Runtime
overview: Evolve Jarvis into a local-first AI runtime where the user owns memory, identity, tools, and policies, and LLM providers are dumb interchangeable backends behind a Context Firewall — not a greenfield rewrite.
todos:
  - id: phase0-docs
    content: Document runtime vs provider contract and privacy config shape in TECHNICAL.md / RUNTIME.md
    status: pending
  - id: phase1-sensitivity
    content: Add MemoryEntry.sensitivity + JSON migration from kind/scope defaults
    status: pending
  - id: phase1-firewall
    content: Implement Context Firewall for always_inject + memory tool results using per-provider policy
    status: pending
  - id: phase1-audit
    content: Record last-turn outbound allow/block summary for inspect
    status: pending
  - id: phase1-tests
    content: "Regression tests: remote policy blocks personal/secret; local unrestricted; remember grounding unchanged"
    status: pending
  - id: phase2-providers
    content: "Later: real OpenAI client + provider-neutral LLMClient boundary"
    status: pending
  - id: phase3-modes
    content: "Later: private/smart/research modes + switch UX"
    status: pending
  - id: phase4-inspect
    content: "Later: expose outbound inspect in chat/CLI"
    status: pending
  - id: phase5-storage
    content: "Later: SQLite/encrypted MemoryStore backends"
    status: pending
isProject: false
---

# Local-first AI Runtime (Jarvis evolution)

## Principle

**The model is replaceable. Memory and state belong to the user.**

Remote providers are dumb: `messages + tools + config → response + tool_calls`. They never own memory, identity, preferences, history, or permissions. The runtime owns operational truth (same philosophy as grounding).

```mermaid
flowchart TB
  User --> Shell[AI Runtime]
  subgraph runtime [User-owned runtime]
    Conv[Conversation / Agent]
    Tools[Tool Router]
    MemMgr[Memory Manager]
    Policy[Policy Engine]
    Firewall[Context Firewall]
    Inspect[Outbound Inspect]
  end
  Shell --> Conv
  Conv --> MemMgr
  MemMgr --> Store[(User Memory Store)]
  MemMgr --> Firewall
  Firewall --> Inspect
  Inspect --> Provider[ModelProvider]
  Provider --> Local[Ollama / llama.cpp]
  Provider --> Remote[OpenAI / Gemini / DeepSeek / Anthropic]
  Tools --> OS[OS / APIs]
```

This is an evolution of Jarvis, not a parallel product. Existing pieces map cleanly:

| Vision | Today in Jarvis |
|--------|-----------------|
| Dumb provider | [`LLMClient`](agents/llm_client.py) Protocol + stubs in [`ModelRouter`](agents/model_router.py) |
| Memory outside LLM | [`LongTermMemory`](state/long_term_memory.py) + [`memory_*` tools](tools/memory_tools.py) |
| LLM proposes, host executes | tools + [`tool_grounding`](agents/tool_grounding.py) |
| Context slice | `always_inject_context()` in [`agents/runtime.py`](agents/runtime.py) |
| User data isolation | profile dirs under `~/.local/share/jarvis-assistant/` |
| Intelligence modes | **missing** (profile ≠ private/smart) |
| Context Firewall | **missing** |
| Outbound inspect | **missing** |
| Real cloud providers | **stubs only** |

## Non-goals (for this roadmap)

- Provider-owned memory (OpenAI Memory, etc.)
- Rewriting the agent loop or chat client
- Shipping every cloud provider at once
- Auto-remember of all chat into LTM

## Phased roadmap

### Phase 0 — Lock the contract (docs + config shape)

Document in [`TECHNICAL.md`](TECHNICAL.md) / a short `RUNTIME.md`:

- Runtime owns: identity, memory, session, tools, policies, credentials, outbound audit
- Provider owns: inference only
- Config sketch (YAML-shaped; may still land as `config.json` initially):

```yaml
providers:
  local: { type: ollama, model: qwen3:8b, privacy: unrestricted }
  gpt:   { type: openai, model: gpt-4o, privacy: { allow: [preference, project] } }
memory:
  policy: { auto_remember: false, require_confirmation: false }  # confirmation later
```

No code behavior change required beyond documenting the target.

### Phase 1 — Memory sensitivity + Context Firewall (first real slice)

**This is the first implementation milestone.** Unique product claim: storage location ≠ privacy.

1. **Classify memory** — extend [`MemoryEntry`](state/models.py) with `sensitivity`:

```text
public | preference | project | personal | sensitive | secret
```

   Map existing `kind`/`scope` as defaults (e.g. `preference`→`preference`, `project`→`project`, else `personal`). Migrate JSON on read. Keep `kind` for semantics; sensitivity is the privacy axis.

2. **Provider privacy policy** — per active `ModelRef.provider` in config: `unrestricted` or allow/deny lists of sensitivity classes. Default: local/`ollama` = unrestricted; any remote = deny `personal|sensitive|secret` unless explicitly allowed.

3. **Context Firewall** — single filter used by:
   - `always_inject_context()` (system prompt)
   - `memory_list` / `memory_recall` tool results before they return to the model
   - Any future retrieval path

   Blocked entries never leave the host process toward that provider.

4. **Outbound audit record** — for each model call, record what was sent vs blocked (counts + sensitivity classes, not full secret bodies in logs by default). Surface later via `inspect`; Phase 1 starts with structured in-memory/last-turn record on the agent/runtime.

5. **Regression tests** under `tests/memory/` + `tests/agents/`: remote policy blocks `secret`/`personal` from inject and tool recall; local unrestricted still sees all; grounding/memory remember behavior unchanged.

**Does not require a live cloud client yet** — tests use a fake provider labeled `openai` with a restrictive policy while inference can still be Ollama/`FakeLLMClient`.

### Phase 2 — Real interchangeable providers

1. Harden [`LLMClient`](agents/llm_client.py) as the sole provider boundary: normalize messages/tools in, normalize response/tool_calls out (stop leaking Ollama-only options into agent code where possible).
2. Implement one real remote client first (**OpenAI**, keys already stubbed in router), then Anthropic; Gemini/DeepSeek after the adapter pattern is proven.
3. Credentials via OS keyring / existing `secrets.env` — never commit keys in config. Config only references provider id + model name.
4. Keep coordinator default local; remote is opt-in via profile `config.json`.

### Phase 3 — Modes + light routing

Named modes (not the same as data profiles):

| Mode | Provider | Memory privacy |
|------|----------|----------------|
| `private` / `local` | ollama | unrestricted |
| `smart` | openai (or configured remote) | allow preference + project |
| `research` | deepseek/configured | allow project (+ technical prefs) |

CLI/UX: `jarvis use private` (or chat command) switches active mode for the profile. Routing starts simple: user-selected mode; optional later heuristics (tool-heavy → local, long reasoning → smart) without replacing user override.

### Phase 4 — Inspectability UX

Expose last outbound request (chat UI and/or CLI):

```text
Provider: gpt
Sent: user message, 2 preferences, project context
Blocked: 1 personal, secrets
Tools: calendar.read
```

Turns “trust me” into “you can see what left the machine.”

### Phase 5 — Memory storage backends (later)

Keep JSON until firewall + providers are real. Then: `SQLiteMemoryStore` (default), optional encrypted file / self-hosted Postgres. Same `MemoryStore` interface; location = local machine or user’s server — never provider memory unless the user explicitly opts in.

## Conversation vs session vs LTM (already partially true)

Keep the separation already in Jarvis; make policy explicit:

- **Conversation** — current turn
- **Session** — short RAM window ([`SessionMemory`](state/session_memory.py))
- **Long-term** — only via `memory_*` tools + host rules (no auto-promote; `auto_remember: false`)

Remote models never get a “remember this for me” provider API — only tool proposals that the runtime may execute into the user store.

## Grounding alignment

Context Firewall + host-owned memory reinforce current grounding work: spoken claims ≠ persistence; incomplete remember content is rejected; the model reasons over context the runtime chose to release. No change to MEMORY_RULE intent — firewall is an additional gate before context/tools reach the model.

## First coding milestone (when you say execute)

Implement **Phase 1 only**: sensitivity field + migration, privacy policy in config, filter in inject + memory tool results, last-turn outbound audit struct, domain tests (`make test-memory` / `make test-agents` via `make test-changed`).
