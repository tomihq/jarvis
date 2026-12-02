# Jarvis technical documentation

Jarvis runs a Python service for conversation, voice, scheduling, and desktop actions. The Go terminal client and browser interfaces connect to that service. Voice and text share the same conversation pipeline, and each profile selects the model that handles open-ended requests.

For installation and everyday use, see the [README](README.md). For provider settings and profile paths, see [Configuration](docs/CONFIGURATION.md).

## Architecture

```text
Microphone → wake word → recording and transcription ─┐
                                                     ├→ shared turn handler
Terminal chat or browser → WebSocket input ───────────┘
                                                           │
                       ┌───────────────────────────────────┴─────────────────┐
                       ▼                                                     ▼
              Local intent router                                  Conversation agent
              → allowlisted action                                 → model and tools
                       └───────────────────────────────────┬─────────────────┘
                                                           ▼
                                      Transcript and optional Piper playback
```

| Component | Responsibility |
| --- | --- |
| [Python service](jarvis.py) | Starts the local interface, loads enabled capabilities, handles turns, and wires the reminder scheduler. |
| [Input and turn handling](features/session/) | Receives typed input and routes voice transcripts and typed messages through the same turn handler. |
| [Agents](agents/) | Selects the intent or model path, builds prompts, and runs tool calls. |
| [Shared state](state/) and [scheduling](scheduling/) | Owns conversation state, tasks, memory, confirmations, and delayed jobs. |
| [Tools](tools/), [desktop automation](computer/), and [system operations](system/) | Connects application integrations and desktop capabilities through host code. |
| [Setup CLI](clients/jarvis-setup/), [terminal chat](clients/jarvis-chat/), and [browser interfaces](features/ui/) | Provides first-run setup, a terminal client, and a bundled web interface. The [React client](clients/jarvis-web/README.md) is a separate development client. |

## Setup and process lifecycle

`make setup` launches the Go wizard. Python workers install dependencies and enable capabilities. The wizard stores first-run progress in the active profile and verifies the selected model before proceeding. With **Voice + Chat**, it enables Chat before voice enrollment so the user can continue with text if enrollment is paused.

`make start` runs the Python service in the background. The local HTTP and WebSocket server listens on `127.0.0.1:8765` by default. The Makefile records the process in `.jarvis.pid` and writes output to `jarvis.log`. `make start` and `make chat` wait for `/api/ready` to report the requested profile as ready. During initialization, the readiness endpoint reports the current startup stage. `make ui` opens the bundled interface, and `make stop` stops the background process. To diagnose configuration and device issues, run `./bin/jarvis doctor`.

## Voice pipeline

| Stage | Implementation |
| --- | --- |
| Capture and activation | The default microphone supplies 16 kHz mono audio. openWakeWord detects the wake phrase. During recording, Jarvis reads 30 ms frames and passes frames above the RMS threshold to WebRTC VAD. A short buffer retains audio immediately before speech onset. |
| Endpointing | During adaptive recording, the default soft silence window is 0.9 s and the hard window is 2.2 s. At soft silence, a partial transcription of the accumulated audio can end the turn if it appears complete. An incomplete utterance can continue until hard silence or the recording limit. Enrollment and the fallback recording mode use fixed silence thresholds. |
| Transcription | faster-whisper runs locally. The profile defaults to `medium` with automatic language selection. A suitable partial transcription can be reused when the recording ends. |
| Speaker verification | Enrollment records eight usable samples in the default wizard. SpeechBrain generates normalized embeddings. Jarvis normalizes their mean to obtain the enrollment centroid, then compares each new embedding against it by cosine similarity. |
| Playback | Piper synthesizes locally. Text is simplified for speech before playback. If the user interrupts playback, Jarvis records the approximate spoken prefix in session history. |

Enrollment saves the embedding matrix and similarity statistics in the profile's `voice/` directory. Verification accepts a score at or above the lower of the profile threshold and the configured `speaker_threshold`. The score measures similarity in embedding space. Voice authorization can carry across turns within a five-minute inactivity window. Sensitive routed commands can require fresh verification. The typed channel follows the local keyboard trust path. [Recording](features/audio/recording.py) · [Enrollment](features/audio/audio.py) · [Speaker verification](features/audio/speaker.py) · [Voice authentication](features/session/auth_session.py) · [Playback](features/audio/tts.py)

## Turn routing and model execution

The [shared turn handler](features/session/text_turn.py) handles short greetings and goodbyes directly. The [intent router](agents/intent_router.py) compares the user text against MiniLM embeddings for known commands. It requires both a minimum similarity and a margin over the next candidate. Accepted intents map to entries in the [command allowlist](commands.py).

Other requests go to the [conversation agent](agents/agent.py). The agent builds context for the turn from the system prompt, the profile's personality and preferences, recent history, and tool results. [Prompt packs](agents/prompt_builder.py) supply a stable core set plus tools selected from the request, recent activity, and machine configuration.

The coordinator reads `models.coordinator` from the profile. The default is native Ollama with `llama3.1:8b`. The HTTP backend accepts compatible `/chat/completions` endpoints. The same runtime supports `code`, `research`, and `write` specialist bindings. Specialists use their own bounded tool sets and return reports to the coordinator. Research uses a LangGraph loop. The host owns session state, confirmations, and delivery. [Client interface](agents/llm_client.py) · [Provider selection](agents/model_router.py) · [Specialists](agents/specialist.py) · [Research graph](agents/research_graph.py)

### Tool execution

The model requests tools by name with structured arguments. The host checks the available tools, applies registration and confirmation rules, calls the implementation, and returns the result to the model. Tool grounding checks selected success claims against actual outcomes. Integration packs include web search and page fetching, weather, Google Calendar reads, Spotify, Google TV, browser control, and desktop automation.

Desktop automation uses PyAutoGUI for keyboard and pointer input and a separate Ollama vision provider for screen inspection and visual location. The vision provider uses `qwen3-vl:4b-instruct` by default, independently of the coordinator. `computer_inspect` treats visible text as untrusted data and blocks other tools in the same batch and later rounds. [Tool schemas](agents/tool_schema.py) · [Grounding](agents/tool_grounding.py) · [Computer control](computer/controller.py) · [Screen policy](agents/screen_safety.py)

## State and reminders

[JarvisState](state/jarvis_state.py) wires the stores into the runtime. The default data root is `~/.local/share/jarvis-assistant`. Each profile has its own directory under `profiles/<id>/`. Integration credentials have separate paths under `~/.config/jarvis-assistant/profiles/<id>/`. Shared voice model caches sit outside individual profiles.

| Data | Storage and lifecycle |
| --- | --- |
| Active conversation | [SessionMemory](state/session_memory.py) holds a bounded window of messages, recent actions and tool events, and active confirmation state. Resetting the session clears that context. |
| Searchable history | [SessionHistoryStore](state/session_history.py) stores turns in `sessions/history.db` using SQLite FTS5. An [episode index](state/episode_index.py) maintains a separate searchable representation in `sessions/episodes.sqlite`. |
| Long-term memory | `memory/long_term.json` stores durable entries. The [write policy](state/memory_write_policy.py) checks authorization in the current user message and whether the proposed content is suitable for persistence. Selected entries are included in the system prompt. |
| Tasks and plans | `tasks/tasks.json` tracks task status. `tasks/plans.json` stores task groupings accessed through the [plan tools](tools/plan_tools.py). |
| Scheduled jobs | `tasks/delayed_jobs.json` stores UTC trigger times and optional links to tasks. `tasks/delivery_ledger.json` records handled deliveries. |
| Pending confirmation | `tasks/pending_confirm.json` mirrors the active proposal for the session. A new session discards an orphaned proposal after a crash. |

### Confirmations and task deadlines

[ActionCoordinator](state/action_coordinator.py) serializes interactions that need the same resource, such as a user confirmation. A dated task proposal freezes the resolved UTC time. A correction revises that proposal, and confirmation commits the saved arguments. [Task and reminder use cases](state/task_reminder_use_cases.py) coordinate the writes and compensate for failures where possible.

A task represents a user intention. Its linked reminder determines when to notify the user. A task can stay open after its reminder fires. Completing or cancelling the task resolves the intention, while rescheduling changes the reminder time. A standalone reminder can run without a linked task.

[DelayedJobService](scheduling/delayed_job_service.py) runs for the life of the process and emits due events. [Delivery policy](scheduling/delivery.py) checks whether the event should be delivered now or deferred, for example while the desktop is locked. Recovery can surface overdue open intentions when delivery resumes. The consistency and delivery limits are documented in [Known limitations](KNOWN_LIMITATIONS.md#storage-and-reminder-delivery).

## Trust boundaries

- **System commands.** Known actions use fixed command arguments. Model-requested system operations pass through [system validation](system/security.py), which checks arguments, restricts read-only commands and launch targets, and executes with shell interpretation disabled.
- **Desktop changes.** The host uses [confirmation policy](state/confirmation.py) for selected side effects. Confirmation operates on the stored proposal so the action does not acquire new arguments from a later model response.
- **Memory changes.** Durable writes depend on the user's current authorization and the proposed content. Chat responses alone carry no persistence guarantee.
- **Local interfaces.** The HTTP and WebSocket service is designed for local desktop clients. Keep it bound to loopback for normal use.
- **Cloud inference.** After opt-in, the selected provider receives the context needed for its model requests, which can include profile information, conversation history, memory, and tool results. Setup accepts a key through the Linux keyring or a configured environment variable. [Model configuration](docs/CONFIGURATION.md#model-provider)

## Extension points

| To change | Start with |
| --- | --- |
| Profile defaults such as wake threshold, language, or speech model | [config.py](config.py) seeds `config.json` for a new profile. |
| Personality and model instructions | The active profile's `personality.md` and the bundled [prompts](prompts/). |
| A known desktop command | Add the handler to the [allowlist](commands.py) and representative phrases to the [intent router](agents/intent_router.py). |
| An agent tool | Register the callable and schema in the [agent](agents/agent.py), assign it to a [prompt pack](agents/prompt_builder.py), and define any required confirmation policy. |

## Development and diagnostics

| To investigate | Start with |
| --- | --- |
| Input reaches the wrong path | [Shared turn handler](features/session/text_turn.py) and [intent router](agents/intent_router.py) |
| An unexpected tool appears or runs | [Prompt packs](agents/prompt_builder.py), [agent loop](agents/agent.py), and [confirmation policy](state/confirmation.py) |
| First reply is slow | `make logs` and the timing guide in [Inference strategy](INFERENCE_STRATEGY.md#measuring-latency) |
| A reminder was delivered late or twice | [Scheduler](scheduling/delayed_job_service.py), [delivery policy](scheduling/delivery.py), and [delivery ledger](state/delivery_ledger.py) |
| A model or audio device is unavailable | `./bin/jarvis doctor` and [Configuration](docs/CONFIGURATION.md) |

Use `make test-changed` for the Python domains affected by a change, `make test-agents` or `make test-profiles` for focused checks, and `go test ./...` from the relevant Go module. See [Contributing](CONTRIBUTING.md#test-your-change) for prerequisites and the test matrix.
