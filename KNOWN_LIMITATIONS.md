# Known Limitations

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
