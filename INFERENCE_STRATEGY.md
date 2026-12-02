# Inference strategy

Jarvis uses the conversation model for open-ended language and tool selection. It handles known commands locally and keeps wake-word detection, speech recognition, and speaker verification on the device. This design keeps simple actions available when the conversation model is unavailable.

## When inference runs

| User activity | Processing | Conversation model |
| --- | --- | --- |
| Silence or background noise | Wake-word detection and voice activity detection when Voice is enabled | No |
| Spoken request | Local transcription and speaker checks when required | Only if the request reaches the agent |
| “Mute the laptop” or “Open Firefox” | MiniLM intent routing and an allowlisted command, when the match is confident | No |
| Open-ended chat, weather, or an unfamiliar app request | Agent with the selected provider and relevant tools | Yes |
| Listing or deleting tasks, reminders, or memory | A store-intent gate may invoke structured extraction before normal agent handling | When extraction or the agent is needed |
| Screen inspection or visual location | Agent plus a separate Ollama vision model if the relevant tool runs | Yes |

The [turn handler](features/session/text_turn.py) selects the local command or conversation path. The [store-intent gate](agents/store_gate.py) reuses the MiniLM encoder and runs extraction only when the request plausibly concerns a supported store operation. The coordinator can still use the normal store tools when extraction is skipped or yields no valid plan. Store reads and writes go through the same host APIs on both paths.

## Model providers and specialists

Fresh profiles use native Ollama with `llama3.1:8b`. Setup can instead configure a cloud provider with a compatible chat completions endpoint. The coordinator resolves `models.coordinator`. Specialist roles resolve `models.specialists.code`, `models.specialists.research`, and `models.specialists.write` independently. A missing or rejected required key produces a credential error. For setup and key storage, see [Model provider](docs/CONFIGURATION.md#model-provider).

Use a specialist when the work benefits from its restricted tool set or a different model. Research runs in a bounded graph. Code and writing use the specialist tool loop. Specialists report back to the coordinator and have no direct access to desktop controls. [Provider routing](agents/model_router.py) · [Specialists](agents/specialist.py) · [Research graph](agents/research_graph.py)

## Keeping Ollama turns fast

- **Use the coordinator context size consistently.** The coordinator and store helpers use `CTX_LENGTH` (16,384 tokens). Classic specialist calls use the same value. Research can specify `num_ctx`; when it shares the coordinator's Ollama model, use the same context size to avoid runner reloads. `MODEL_KEEP_ALIVE` defaults to 30 minutes, which controls model residency between requests.
- **Place stable prompt content first.** System instructions, tool packs, profile details, and durable preferences precede the clock, session events, and active confirmation. This gives Ollama a longer common prefix to reuse across turns. Core tool packs stay available during ordinary conversation, with domain packs added when the turn needs them.
- **Cache tool schemas with the prompt.** Some stock Llama templates put tool definitions inside the last user message. For matching templates, Jarvis prepares a `jarvis-<model>` variant that uses the same weights and renders the schemas early in the system block. If preparation fails, Jarvis uses the base model. Other templates retain their own layout.
- **Limit structured extraction.** The host checks whether the request looks like a store operation before paying for an extractor call. Use the coordinator's regular tools as the general fallback.

[Runtime prompt](agents/runtime.py) · [Prompt packs](agents/prompt_builder.py) · [Ollama template handling](agents/ollama_models.py) · [Context-size regression test](tests/agents/test_llm_options.py)

## Measuring latency

Use `make logs` and compare the `[agent:timing]` lines for the same model and request. Record the hardware, model, context size, whether the runner was warm, and whether the request needed any tools. Ollama reports model load time, prompt evaluation time and token count, and generation time and token count. Jarvis also measures the wall time for the round. Cloud round timings depend on the backend and network, and the HTTP client does not expose Ollama's counters.

| Signal | What to check |
| --- | --- |
| `load` is consistently high | Whether the runner was evicted or callers requested different context sizes. |
| A long prompt has low `prefill` time | The runner likely reused a cached prefix. Prompt token count alone does not show how much was recomputed. |
| Warm turns have high `prefill` time | Check prompt order, changes to the selected tool packs, and whether the model's template puts tools after per-turn content. |
| A simple turn has multiple model rounds | Look for an extractor call, a tool call, or a grounding retry. |

In an earlier project measurement on an RTX 3060 with a warm `llama3.1:8b` and roughly 9,400 prompt tokens, time to first token on a simple conversational turn dropped from about 10 seconds to 0.3–0.5 seconds after reducing runner reloads, improving prefix reuse, and gating extraction. Treat that as a historical observation for that workload. Cold loads, different hardware, and tool calls change the result.

## Reviewing changes

Before adding an inference, check whether a fixed command, a store lookup, or existing tool output can satisfy the request. If a model is needed, measure the added calls and prompt latency on both a representative request and a simple conversation turn. See [Known limitations](KNOWN_LIMITATIONS.md) for the current audio and tool boundaries.
