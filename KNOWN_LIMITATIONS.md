# Known Limitations

## Partial Whisper is synchronous during the soft silence gap

During adaptive endpointing, when soft silence is reached Jarvis briefly stops reading the microphone while it runs Whisper on the accumulated buffer and evaluates `seems_complete()`.

If the user starts speaking again in that window, those frames may not enter the recording buffer (InputStream overflow / unread audio).

### Why we accept this for now

- Avoids a background transcription thread in the MVP (buffer sync, races, cancellation).
- With `base.en` on GPU the pause is usually hundreds of milliseconds, not seconds.
- Soft / hard semantic endpointing already covers the main product goal: wait mid-thought, answer quickly on short complete commands.
- If real use shows clipped continuations after pauses, the next step is running partial Whisper on a thread without pausing the InputStream — an optimization, not a blocker for validating the semantic design.
