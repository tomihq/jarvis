# Known limitations

The limits below describe current behavior. See the [README](README.md) for setup and [Technical documentation](TECHNICAL.md) for implementation details.

## Desktop and voice

- **Linux desktop support.** Ubuntu is the documented setup target. System operations use a Linux backend. On X11, Jarvis can try to raise a matching window after launch and present it on the primary monitor. On Wayland, or when no matching window is found, the compositor controls focus. There is no portable focus-by-name operation. [System backend](system/linux.py) · [X11 window handling](system/window_x11.py)
- **Accessibility-tree lookup is unavailable in the bundled desktop provider.** The PyAutoGUI provider supports keyboard and pointer input. Screen tools use screenshots and vision for visual targets. The screenshot provider captures the first physical monitor and writes its latest image to `/tmp/jarvis_screen.png` by default. [Desktop provider](computer/pyautogui_provider.py) · [Screenshot provider](computer/screenshot.py)
- **Speech resumed during a pause can be clipped.** At the soft silence threshold, partial Whisper transcription runs synchronously while the recording loop stops reading the microphone. If you resume speaking during that interval, some audio may be missed. [Recording loop](features/audio/recording.py)
- **Screen inspection is read-only for the turn.** Jarvis can describe what it sees. If the model requests inspection and another tool in the same batch, the host blocks the other tool. It also removes tools from subsequent rounds of that turn. To ask for an action based on what you saw, send a separate request. [Screen inspection policy](agents/screen_safety.py)

## Models and integrations

- **Tool support varies by model.** The setup probe verifies that the model accepts a request with a tool definition and returns a response. Multi-turn tool use and the quality of tool arguments depend on the selected model. Screenshot tools require the separate Ollama vision model even when the coordinator uses cloud inference. [Model setup](jarvis_cli/setup/model.py) · [Vision provider](computer/ollama_vision.py)
- **HTTP provider replies arrive after each model round completes.** The chat completions adapter waits for a full response before passing it to the interface. Native Ollama supports incremental text during a round. [HTTP client](agents/http_chat.py) · [Ollama client](agents/llm_client.py)
- **Google Calendar access is read-only.** Jarvis lists events. It cannot create, update, or delete calendar events. Reminders created in Jarvis live in its local stores. [Calendar integration](tools/calendar.py) · [Configuration](docs/CONFIGURATION.md)
- **Playback checks can be too broad.** When Spotify tools are enabled, the response guard can interpret a generic playback claim as a Spotify claim and retry or replace it if no Spotify tool ran. This can affect wording about other media. [Playback grounding](agents/tool_grounding.py)

## Storage and reminder delivery

- **Related records are stored separately.** Task and reminder writes use separate files. The use cases compensate for some failures, and scheduler reconciliation cancels pending jobs whose linked tasks are missing or closed. A crash between writes can still leave an incomplete or inconsistent pair. [Task and reminder use cases](state/task_reminder_use_cases.py) · [Reconciliation](scheduling/delayed_job_service.py)
- **Reminder delivery can repeat or be missed after an interruption.** The scheduler queues a due event before marking the job triggered. A crash between those steps can cause it to be queued again. The delivery ledger suppresses repeats after delivery has been recorded. A crash before that record is written can still cause duplicate playback, and an event that was marked triggered before delivery may be lost from the in-memory queue. [Scheduler](scheduling/delayed_job_service.py) · [Delivery](scheduling/delivery.py)
- **Unconfirmed actions expire with the session.** A goodbye or session timeout clears the active proposal. If the process stops unexpectedly, the next session discards any proposal left on disk. Ask again if you still want the action performed. [Session memory](state/session_memory.py)
- **Ambiguous times and memory requests can require clarification.** Phrases such as “tomorrow” without a time may trigger a follow-up. Reminder lists and cancellation results use the underlying store. Durable memory writes require an identifiable piece of information and authorization in the current message, so vague requests or temporary instructions may be rejected. [Time handling](state/due_utterance_policy.py) · [Memory write policy](state/memory_write_policy.py)
