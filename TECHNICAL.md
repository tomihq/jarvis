# Jarvis — Technical Documentation

Jarvis is a **local personal assistant** designed to run on your machine and adapt to the way you work.

The design goal is simple:

```text
Local by default.
Customizable by anyone.
Useful for many kinds of tasks.
```

It is not a cloud chatbot with unrestricted system privileges. It is a layered pipeline in which every stage has a clear role: listen, understand, authorize, decide, act, and respond—always within explicit boundaries enforced in code.

This document describes that architecture: audio, wake-word detection, VAD, speech-to-text, speaker verification, semantic routing, the local agent, tools for information and desktop control, sessions, TTS, and the security model.

To adapt Jarvis for another user, command set, or tool set, change the configuration, prompts, and registry rather than rewriting the pipeline.

---

# 1. Architecture

Jarvis uses a layered architecture.

The main pipeline is:

```text
Microphone
    │
    ▼
openWakeWord
    │
    ▼
Wake-word detection
    │
    ▼
Session active
    │
    ▼
RMS / Noise Floor
    │
    ▼
WebRTC VAD
    │
    ▼
Speech detected
    │
    ▼
Command recording
    │
    ├──────────────────────┐
    │                      │
    ▼                      ▼
Whisper                ECAPA-TDNN
    │                      │
    ▼                      ▼
Transcription         Speaker embedding
    │                      │
    │                      ▼
    │                Voice verification
    │                      │
    │                      ▼
    │                Auth session
    │                      │
    └──────────┬───────────┘
               │
               ▼
      Semantic Intent Router
               │
        ┌──────┴───────┐
        │              │
      MATCH          NO MATCH
        │              │
        ▼              ▼
     Allowlist      Local Agent
        │           Ollama / Qwen
        ▼              │
 Action Executor       │
                       ▼
                  Tool Calling
                       │
                       ▼
                  Tool Registry
     ┌───────┬───────┬─────────┬────────┬──────────┐
     │       │       │         │        │          │
     ▼       ▼       ▼         ▼        ▼          ▼
  Weather Calendar Web    System   Computer   Spotify
                       (open apps) (UI / vision)
                           │
                           ▼
                      Tool Result
                           │
                           ▼
                      Local Agent
                           │
                           ▼
                       Response
                           │
                           ▼
                      TTS / Piper
                           │
                           ▼
                        Speaker
```

The system deliberately separates:

1. activation detection;
2. human speech detection;
3. content recognition;
4. identity recognition;
5. authenticated sessions, avoiding verification on every utterance;
6. fast deterministic and semantic interpretation;
7. LLM-based interpretation;
8. controlled tool selection;
9. authorization and execution;
10. response generation;
11. speech synthesis.

This separation gives each layer a specific responsibility and allows Jarvis to be extended with new commands, tools, or personalities without coupling voice processing, identity, and execution.

---

# 2. Audio

Jarvis captures mono audio at:

```text
16 kHz
```

Audio is represented as a discrete sequence of samples:

\[
x = (x_1,x_2,\ldots,x_n)
\]

Samples are processed in small blocks to support real-time activity detection.

RMS energy is calculated during capture:

\[
RMS =
\sqrt{
\frac{1}{N}
\sum_{i=1}^{N}x_i^2
}
\]

RMS estimates the acoustic energy in a block.

However:

```text
high RMS ≠ human speech
```

A keyboard, an impact on the desk, or ambient noise can produce high values.

For this reason, RMS is used only as an initial acoustic filter.

---

# 3. Adaptive Noise Floor

Before listening for a command, Jarvis samples the ambient environment.

It uses those blocks to estimate:

```text
noise_floor = median(RMS samples)
```

It then constructs a dynamic threshold:

```text
threshold = max(
    noise_floor * noise_multiplier,
    noise_floor + minimum_margin,
    absolute_minimum
)
```

This adapts microphone sensitivity to the current environment.

Conceptually:

```text
Quiet room
    ↓
Low noise floor
    ↓
Lower threshold

Noisy room
    ↓
Higher noise floor
    ↓
Higher threshold
```

This threshold alone does not determine whether speech is present.

It only determines whether there is enough energy to invoke the next layer.

---

# 4. Voice Activity Detection

Jarvis uses WebRTC VAD to distinguish human speech from other sounds.

The pipeline is:

```text
Audio frame
    │
    ▼
RMS
    │
    ├── below threshold ──→ ignore
    │
    ▼
WebRTC VAD
    │
    ├── non-speech ───────→ ignore
    │
    ▼
speech
```

WebRTC VAD processes small PCM audio frames.

Jarvis currently uses WebRTC VAD-compatible frames, for example:

```text
30 ms
```

One positive frame is not enough to mark the start of an utterance.

Jarvis requires several consecutive frames classified as speech.

For example, with:

```text
onset_seconds = 0.15
frame = 0.03 s
```

this requires approximately:

\[
\frac{0.15}{0.03}=5
\]

consecutive frames.

Conceptually:

```text
Keyboard:

speech
non-speech
non-speech

→ ignored


Human speech:

speech
speech
speech
speech
speech

→ speech started
```

This substantially reduces accidental activations caused by keyboards, impacts, or other sounds.

---

# 5. End-of-Speech Detection

After an utterance begins, Jarvis continues analyzing frames with WebRTC VAD.

## Adaptive endpointing (default)

With `endpointing_enabled: true` (the default), recording uses two silence thresholds and a semantic check:

```text
soft_silence_seconds   (~0.9s)  → Whisper partial over the accumulated buffer
                                   → seems_complete(text)?
                                        yes → end turn early (semantic)
                                        no  → keep listening

hard_silence_seconds   (~2.2s)  → end turn anyway (hard timeout)
```

`seems_complete()` is **conservative**: it ends the turn at the soft gap only when there are strong signals, such as short commands or clear questions. Conversational or hesitant speech (`...`, fillers) waits for the hard gap.

Conceptually:

```text
speech
speech
speech
silence ... soft gap
    │
    ▼
Whisper(partial buffer) → "open firefox"
    │
    ▼
seems_complete = true
    │
    ▼
End of speech (fast path)
```

```text
speech
speech
silence ... soft gap
    │
    ▼
Whisper(partial) → "I want you to"
    │
    ▼
seems_complete = false
    │
    ▼
keep listening / wait for more speech or hard gap
```

Audio accumulates in a single buffer. At each soft gap, the entire buffer is transcribed again; text from separate segments is not concatenated.

If semantic endpointing has already produced a useful partial transcript, Jarvis reuses it and avoids a second Whisper pass.

## Fixed silence (enrollment / fallback)

Voice enrollment and `endpointing_enabled: false` continue to use fixed silence:

```text
minimum speech duration reached
AND
silence duration >= silence_seconds
```

This captures complete utterances without a fixed recording duration, but without a semantic check.

---

# 6. Wake Word

Jarvis uses `openWakeWord` to detect:

```text
Hey Jarvis
```

Microphone input is processed continuously in small blocks.

The model produces an activation score:

\[
s_{wake}\in[0,1]
\]

When:

\[
s_{wake}\geq\tau_{wake}
\]

Jarvis starts an active session.

Conceptually:

```text
Idle
  │
  │ "Hey Jarvis"
  ▼
Wake-word detected
  │
  ▼
Session active
```

The wake word does not need to be repeated during an active session.

---

# 7. Speech-to-Text

After detecting valid speech, Jarvis uses `faster-whisper`.

Whisper transforms:

\[
Audio \rightarrow Text
\]

Example:

```text
audio waveform
      ↓
faster-whisper
      ↓
"open visual studio code"
```

The model runs locally.

The resulting transcription is never executed directly.

It first passes through the identity and interpretation layers.

---

# 8. Speaker Recognition

Jarvis uses an ECAPA-TDNN model through SpeechBrain to obtain numerical representations of speaker identity.

Instead of comparing WAV files directly, each recording is transformed into a:

```text
speaker embedding
```

Formally:

\[
f(x)=v
\]

where:

\[
v\in\mathbb{R}^{d}
\]

and `d` is the dimensionality of the embedding produced by the model.

Two recordings of the same person should produce similar embeddings even when the spoken content differs.

This separates two problems:

```text
Whisper
"What was said?"

ECAPA
"Who said it?"
```

---

# 9. Voice Enrollment

Jarvis does not use a single recording as an identity profile.

During:

```bash
make voice
```

multiple samples are captured:

```text
sample_01.wav
sample_02.wav
sample_03.wav
...
sample_n.wav
```

Enrollment uses different phrases to prevent the profile from being built around a single utterance.

Each sample produces an embedding:

\[
v_1,v_2,\ldots,v_n
\]

These vectors are stacked into a matrix:

\[
E=
\begin{pmatrix}
v_1^T\\
v_2^T\\
\vdots\\
v_n^T
\end{pmatrix}
\]

therefore:

\[
E\in\mathbb{R}^{n\times d}
\]

Each row represents an independent observation of the enrolled voice.

---

# 10. Embedding Normalization

Embeddings are normalized using the L2 norm:

\[
\hat v =
\frac{v}{\|v\|_2}
\]

where:

\[
\|v\|_2 =
\sqrt{
\sum_{i=1}^{d}v_i^2
}
\]

After normalization:

\[
\|\hat v\|_2=1
\]

This allows embeddings to be compared primarily by their orientation in vector space.

---

# 11. Voice Centroid

A centroid is calculated from the enrolled embeddings:

\[
c=
\frac{1}{n}
\sum_{i=1}^{n}v_i
\]

The centroid is also normalized:

\[
\hat c=
\frac{c}{\|c\|}
\]

This vector serves as the central representation of the voice profile.

Conceptually:

```text
              v₂

        v₁          v₅

             ★ c

        v₄          v₃
```

The samples form a cluster, and `c` represents its center.

---

# 12. Cosine Similarity

The similarity between two embeddings is measured using cosine similarity:

\[
similarity(a,b)=
\frac{a\cdot b}
{\|a\|\|b\|}
\]

Because the embeddings are normalized:

\[
\|a\|=\|b\|=1
\]

then:

\[
similarity(a,b)=a\cdot b
\]

The comparison can therefore be reduced computationally to an inner product.

---

# 13. Speaker Verification

When a new command arrives:

```text
new audio
    ↓
ECAPA-TDNN
    ↓
embedding x
```

its similarity to the profile is calculated.

It can first be compared with the centroid:

\[
s_c =
similarity(x,c)
\]

Similarities against each sample can also be calculated:

\[
s_i =
similarity(x,v_i)
\]

producing:

\[
S=
(s_1,s_2,\ldots,s_n)
\]

These values can be used to calculate:

\[
\mu =
\frac{1}{n}
\sum_{i=1}^{n}s_i
\]

and:

\[
\sigma =
\sqrt{
\frac{1}{n}
\sum_{i=1}^{n}(s_i-\mu)^2
}
\]

These metrics indicate how consistently a new sample resembles the complete profile.

---

# 14. Verification Threshold

The final decision uses a threshold:

\[
\tau
\]

In simplified form:

\[
similarity(x,c)\geq\tau
\Rightarrow ACCEPT
\]

\[
similarity(x,c)<\tau
\Rightarrow REJECT
\]

The threshold does not represent a probability.

For example:

```text
score = 0.80
```

does not mean:

```text
80% probability that this is the user
```

It is a geometric measure of similarity between embeddings.

The threshold must be calibrated experimentally with positive and negative samples.

---

# 15. Enrollment Quality

The profile's internal consistency is analyzed during enrollment.

For each enrolled embedding:

\[
s_i =
similarity(v_i,c)
\]

The following metrics are calculated:

- mean similarity;
- minimum similarity;
- maximum similarity;
- standard deviation.

A consistent profile should contain embeddings that are relatively close to one another in vector space.

The enrollment progress bar can account for both sample count and profile stability.

Therefore:

```text
100% enrollment
```

should not be interpreted simply as:

```text
10 / 10 WAV files
```

Instead, it indicates that enough samples with acceptable consistency have been collected.

---

# 16. Voice Profile Storage

The profile is stored in:

```text
~/.local/share/jarvis-assistant/voice/
```

Structure:

```text
voice/
├── samples/
│   ├── 001.wav
│   ├── 002.wav
│   ├── 003.wav
│   └── ...
├── embeddings.npy
└── profile.json
```

`embeddings.npy` contains the matrix:

\[
E\in\mathbb{R}^{n\times d}
\]

`profile.json` contains profile metadata, for example:

```json
{
  "version": 1,
  "samples": 10,
  "mean_similarity": 0.82,
  "std_similarity": 0.04,
  "min_similarity": 0.74,
  "threshold": 0.65
}
```

The values shown are illustrative.

---

# 17. Semantic Intent Routing

After Whisper produces a transcription and the identity or session authorizes it, the text first passes through a **semantic router**, not the LLM.

Current implementation:

```text
sentence-transformers/all-MiniLM-L6-v2
```

Each known intent has example phrases. Jarvis computes the transcription embedding, compares it with each intent centroid using cosine similarity, and accepts a match only if:

1. the score exceeds a threshold (`INTENT_THRESHOLD`);
2. the margin over the second-best intent is sufficient (`INTENT_MARGIN`).

Conceptually:

```text
"can you lock my computer"
          ↓
    IntentRouter.detect()
          ↓
         lock
```

If similarity is low or ambiguous, there is no match:

```text
"what about you bro?"
          ↓
    no local action
          ↓
      agent path
```

The design rule is:

```text
Only bypass the LLM when confidence
in a known system command is high.
```

This prevents casual conversation from being interpreted as system commands and keeps fast, predictable intents outside the agent.

Intents are defined in code (`INTENT_EXAMPLES` + `COMMANDS`). In practice, adding a command for another user or workflow requires:

1. example phrases in the router;
2. an allowlist entry with fixed `argv`;
3. an optional TTS response.

---

# 18. Fast Path

Known commands use a fast path.

```text
Transcription
      ↓
Semantic Intent Router
      ↓
Known action
      ↓
Allowlist
      ↓
Action executor (subprocess)
```

Current examples:

```text
lock / unlock computer
open terminal
open firefox
volume up / down
mute
help
```

These commands do not need to pass through the LLM.

This reduces:

- latency;
- energy consumption;
- GPU usage;
- nondeterministic behavior.

The LLM serves as a fallback for open-ended language, questions, and tasks that require tools—not as the first layer for every interaction.

---

# 19. Action Allowlist

Available actions are defined explicitly.

Conceptually:

```python
COMMANDS = {
    "unlock": {"argv": ["loginctl", "unlock-session"], "dangerous": True},
    "lock": {"argv": ["loginctl", "lock-session"], "dangerous": True},
    "terminal": {"argv": ["gnome-terminal"], "background": True},
    "firefox": {"argv": ["firefox"], "background": True},
    "volume_up": {"argv": ["wpctl", "set-volume", ...]},
    # ...
}
```

Text generated by Whisper is never interpolated directly into a shell command.

Jarvis avoids unsafe architectures such as:

```text
Whisper
   ↓
"rm -rf ..."
   ↓
shell
```

Instead:

```text
Whisper
   ↓
Intent Router
   ↓
Known intent
   ↓
Allowlist
   ↓
Known argv
   ↓
subprocess
```

The router produces an internal intent, not an arbitrary shell command.

---

# 20. Local Agent

When the Intent Router cannot identify a command with sufficient confidence, Jarvis delegates interpretation to a local agent.

The agent currently uses:

```text
Ollama
   +
qwen3:4b-instruct
```

The model does **not** directly control the computer or shell.

Its responsibilities include:

- natural conversation;
- natural-language interpretation;
- reference resolution within the session;
- tool selection;
- argument structuring;
- result interpretation;
- natural response generation.

Conceptually:

```text
User
 │
 ▼
"What is the weather in Buenos Aires?"
 │
 ▼
Qwen
 │
 ▼
weather(city="Buenos Aires")
```

For a desktop task:

```text
User
 │
 ▼
"Click the Spotify icon"
 │
 ▼
Qwen
 │
 ▼
computer_click_visual(...)
```

The model selects a known capability. Actual execution remains controlled by registered Python functions.

---

# 21. Agent Prompts

The agent's behavior is defined through external prompts.

Example:

```text
prompts/
├── system.txt
└── personality.txt
```

`system.txt` defines:

- agent identity;
- general rules;
- tool usage;
- conversational behavior;
- constraints.

`personality.txt` defines:

- tone;
- conversational style;
- humor;
- level of formality;
- response style.

Prompts are kept separate from code so the agent's behavior can be changed without modifying Python logic.

---

# 22. Tool Calling

The agent can request tool execution.

A tool represents a controlled external capability.

Example:

```text
User
 │
 ▼
"What's the weather in Buenos Aires?"
 │
 ▼
Qwen
 │
 ▼
{
    tool: "weather",
    city: "Buenos Aires"
}
```

Jarvis receives the structured request and looks up the corresponding function in the Tool Registry.

The model does not execute the function directly.

---

# 23. Tool Registry

Available tools are registered explicitly.

Conceptually, the current registry can be summarized as follows:

```python
TOOLS = {
    # Information
    "weather": weather,
    "calendar_events": calendar_events,
    "web_search": web_search,

    # Host / OS control (open apps by discovery)
    "system_info": system_info,
    "execute_readonly": execute_readonly,
    "execute": execute,
    "processes": processes,

    # Desktop UI control
    "computer_find": computer_find,
    "computer_click": computer_click,
    "computer_type": computer_type,
    "computer_press": computer_press,
    "computer_scroll": computer_scroll,
    "computer_hotkey": computer_hotkey,
    "computer_click_visual": computer_click_visual,
    "computer_type_focused": computer_type_focused,

    # Spotify (when configured)
    # spotify_now_playing, spotify_pause, spotify_resume,
    # spotify_next, spotify_previous, spotify_play
}
```

The flow is:

```text
LLM
 │
 ▼
Structured tool call
 │
 ▼
Tool Registry
 │
 ▼
Known Python function
 │
 ▼
External service / desktop action
```

This prevents:

```text
LLM
 ↓
arbitrary Python
```

or:

```text
LLM
 ↓
arbitrary shell
```

The agent's capabilities are bounded by registered functions. Extending Jarvis to support more tasks means adding a function there and documenting it in the prompt or metadata—not granting the model unrestricted system access.

---

# 24. Weather Tool

The weather tool queries Open-Meteo without an API key.

Conceptually:

```text
Qwen
 │
 │ weather(city="Buenos Aires")
 ▼
Weather Tool
 │
 ├── Geocoding API
 │
 ▼
Coordinates
 │
 ▼
Forecast API
 │
 ▼
Weather data
```

The structured response is returned to the agent.

Example:

```text
{
    temperature: 10,
    conditions: "overcast",
    location: "Buenos Aires"
}
```

Qwen then converts the result into a natural-language response:

```text
"It's currently 10 degrees in Buenos Aires and overcast."
```

The tool retrieves the data.

The model decides how to present it.

---

# 25. Calendar Tool

Jarvis can integrate data from Google Calendar using OAuth with a read-only scope.

Conceptually:

```text
User
 │
 ▼
"What do I have tomorrow?"
 │
 ▼
Qwen
 │
 ▼
Calendar Tool
 │
 ▼
Google Calendar
 │
 ▼
Events
 │
 ▼
Qwen
 │
 ▼
Natural response
```

The agent can interpret natural expressions such as:

```text
today
tomorrow
next meeting
this afternoon
next Monday
```

and convert them into structured tool arguments (`start` / `end` in ISO 8601).

Linguistic interpretation belongs to the agent.

The actual calendar query belongs to the tool.

---

# 26. Web Search Tool

For current or unknown information, the agent can use web search.

Current implementation:

```text
DuckDuckGo (ddgs)
```

Conceptually:

```text
User
 │
 ▼
"What's Emma Stone doing lately?"
 │
 ▼
Qwen
 │
 ▼
web_search(query="...")
 │
 ▼
title / url / snippet results
 │
 ▼
Qwen
 │
 ▼
Natural response
```

The tool does not navigate the desktop or execute actions; it only retrieves results. The model summarizes them and responds.

This complements the weather and calendar tools when a question does not fit a fixed API.

---

# 27. Computer Control

In addition to retrieving information, Jarvis can act on the desktop through computer-control tools.

These tools cover interacting with UI inside applications that are already open: clicking elements, typing, scrolling, and shortcuts — without giving the LLM unrestricted system access.

**Opening an application by name** is handled by the OS Control tools (§28), not by clicking dock icons with vision.

## Layers

```text
Agent tool call
      │
      ▼
DesktopController
      │
      ├──────────────┐
      ▼              ▼
Accessibility    Vision (VLM)
(UI tree)        screenshot + locate
      │              │
      └──────┬───────┘
             ▼
        Mouse / keyboard
         (PyAutoGUI)
```

1. **Accessibility first** — `computer_find` searches the UI tree for elements by role and name. When it finds an ID, `computer_click` and `computer_type` operate on that element.
2. **Visual fallback** — when the tree is insufficient, such as for dock icons or UIs without useful accessibility data, `computer_click_visual` uses a local vision model (`qwen3-vl`) and a screenshot to locate and click the target.
3. **Input helpers** — `computer_press`, `computer_scroll`, `computer_hotkey`, and `computer_type_focused` handle keyboard input and focus without reimplementing each interaction.

## Prompt Preference

The system prompt enforces this order:

```text
Prefer computer_find → computer_click / computer_type

If not found and the target is visual:
  computer_click_visual(...)
```

For a simple visual click, the model is not expected to compose `locate` and `click_at` manually; `computer_click_visual` encapsulates that flow.

## Why This Layer Exists

The fast path (Intent Router and allowlist) is ideal for fixed, safe actions such as `lock`, volume control, and opening a terminal.

Computer control handles interacting with specific applications, dynamic UIs, and multistep workflows that do not fit a static `argv`, while keeping execution behind the registry.

---

# 28. OS Control / System Tools

Jarvis can open applications by name without hardcoded per-app launchers (`open_spotify()`, `open_brave()`, etc.).

The agent receives **host primitives**, researches the machine when needed, discovers how to launch the app, executes it, and verifies the result.

```text
User: "Open Brave"
        ↓
Agent
        ↓
system_info → processes → execute_readonly → execute → processes
        ↓
Brief confirmation (or "not installed")
```

## Layers

```text
Agent
  ↓
System tools (agnostic)
  ↓
OperatingSystem ABC
  ↓
LinuxOperatingSystem (V1)
```

Registered tools:

| Tool | Role |
|------|------|
| `system_info` | OS / distribution / version / architecture |
| `execute_readonly` | Inspection-only commands (discover apps / paths) |
| `execute` | Launch an application (detached) |
| `processes` | List / filter running processes (verify / already-open) |

`web_search` remains available as a fallback when local discovery fails.

## Security

These tools are **not** a free shell:

- Commands are parsed with `shlex` and run with `shell=False` (argv only).
- `execute_readonly` allows only an inspection binary allowlist (`which`, `find`, `ls`, `cat`, `ps`, `flatpak list`, …).
- `execute` is launch-oriented: denylist for destructive binaries; no `bash -c` / interpreter code flags; `flatpak run` / `snap run` allowed as launch wrappers.
- No per-app knowledge lives in this layer — only OS capabilities.

## Platform

V1 implements Linux only (`system/linux.py`). The ABC and factory leave room for other OS backends later. Unsupported hosts return `unsupported_os`.

Fast-path allowlist entries such as `firefox` / `terminal` remain as latency optimizations; unknown “open \<app\>” requests use this agent loop.

---

# 29. Tool Result Loop

A tool call normally requires two inference passes.

First inference:

```text
User
 ↓
Qwen
 ↓
Tool selection
```

Then:

```text
Tool
 ↓
Result
```

Finally:

```text
Result
 ↓
Qwen
 ↓
Natural response
```

Complete pipeline:

```text
User
 │
 ▼
Qwen
 │
 ▼
Tool Call
 │
 ▼
Tool Registry
 │
 ▼
Tool
 │
 ▼
External API
 │
 ▼
Tool Result
 │
 ▼
Qwen
 │
 ▼
Final response
```

---

# 30. Conversation Sessions

Jarvis uses conversation sessions after the wake word.

Conceptually:

```text
"Hey Jarvis"
      ↓
Session starts
      ↓
command
      ↓
command
      ↓
conversation
      ↓
tool
      ↓
conversation
      ↓
"Goodbye Jarvis"
      ↓
Session ends
```

In addition to the conversation session, Jarvis maintains an **AuthSession** based on speaker verification:

```text
First accepted voice check
      ↓
AuthSession refreshed
      ↓
Later turns in the timeout window
      ↓
Skip re-verification (unless dangerous)
```

- Typical timeout: several minutes of inactivity.
- Actions marked as `dangerous`, such as unlock or lock, can force voice re-verification even while the session remains active.
- Saying goodbye ends the conversation session.

The architecture maintains conversational state during a session.

This makes it possible to resolve references such as:

```text
User:
"What's the weather in Buenos Aires?"

Jarvis:
"It's 10 degrees."

User:
"And tomorrow?"
```

The second message can be interpreted using context from the first.

## Shared state (not owned by agents)

Jarvis keeps structured shared state separate from any single agent:

```text
JarvisState
├── SessionMemory     — current conversation + recent events (RAM)
│   └── ActionCoordinator — exclusive interaction resources (see below)
├── LongTermMemory    — preferences / decisions / facts (JSON on disk)
├── TaskStore         — open/done/cancelled intentions (JSON on disk)
├── DelayedJobStore   — scheduled reminders / delayed jobs (JSON on disk)
└── PlanStore         — stub plan grouping (JSON; no agent tools yet)
```

Agents and other components (voice, DelayedJob scheduler, future Morning
Routine, UI) **use** these stores via APIs or tools. They do not embed
`TaskStore` / `DelayedJobStore` / memory implementations inside the
General Agent.

```text
Session memory
    ↓
temporary conversational context
(+ recent actions / events, tagged with actor)
(+ ActionCoordinator for exclusive user interactions)

Long-term memory
    ↓
typed persistent notes (preference | decision | fact | project)
always_inject subset → system prompt; rest via memory_* tools

Tasks
    ↓
structured pending intentions; match by id or casefold substring
(no NL in the store)

Delayed jobs (reminders)
    ↓
time-triggered notifications, optionally linked to a Task by task_id
```

Paths (local-first):

```text
~/.local/share/jarvis-assistant/memory/long_term.json
~/.local/share/jarvis-assistant/tasks/tasks.json
~/.local/share/jarvis-assistant/tasks/delayed_jobs.json
~/.local/share/jarvis-assistant/tasks/plans.json
```

Session memory resets on goodbye / idle timeout (including the
ActionCoordinator). Long-term memory, tasks, and delayed jobs persist
across sessions (and across goodbye — the scheduler is process-lifetime).
Ordinary chat is never auto-promoted to long-term memory.

Orchestration (`jarvis.py`) wires voice-session state and a process-wide
`DelayedJobService`. The agent runtime (`TurnContext`) builds the prompt
for a turn; the General Agent reasons and calls tools — it does not own
the stores. The scheduler only fires events; it does not speak or mutate
Tasks.

### Exclusive interactions (`ActionCoordinator`) — agnostic queue

**This is not a tasks/reminders feature.** It is a session-scoped
coordinator for **exclusive shared resources / interactions**.

Code: `state/action_coordinator.py`, held on `SessionMemory.actions`.

Some operations need a resource that only one action can hold at a time
(today: `user_confirmation` — the user can only affirm/revise/discard
one proposal at a time). Actions declare what they `requires`. If the
resource is free, the action becomes **active**. If not, it is
**queued FIFO** behind whoever holds it. Unrelated actions that do not
need that resource are unaffected and may proceed independently.

```text
Action A  requires {user_confirmation}  →  ACTIVE
Action B  requires {user_confirmation}  →  QUEUED
Action C  requires {}                     →  can run now (no conflict)

User resolves A (confirm | revise | discard)
      ↓
B is promoted to ACTIVE
```

#### API (domain-agnostic)

```text
USER_CONFIRMATION = "user_confirmation"   # resource id string

submit(kind, payload, ask, requires={USER_CONFIRMATION})
    → active  |  queued (does not overwrite the active holder)

revise_active(resource, payload, ask)
    → updates the active holder only; queue untouched

resolve_active(resource)   # after successful side effect
discard_active(resource)   # cancel without executing
    → release resource; promote next waiter whose requires are free

active_for(resource) / pending_confirmation()
    → read the current holder (structured state, not chat history)
```

`kind` / `payload` are opaque to the coordinator. Tasks use kinds such
as `task_with_reminder` / `reminder`; Spotify, TV, calendar, or future
packs can submit their own kinds with the same or other resource ids.

#### Rules

1. **Not a global execution queue.** Only access to a shared exclusive
   resource is serialized. Independent work stays independent.
2. **Active interaction takes precedence.** While something holds
   `user_confirmation`, user replies that confirm / correct / reject
   that proposal operate on the **active** action (`revise` /
   `confirm` / `discard`). They must not enqueue a twin via `submit`
   for the same target.
3. **Frozen structured state.** The active payload (e.g. `due_utc`) is
   the source of truth for the eventual side effect. Confirmation does
   not re-interpret natural language or invent a new timestamp.
4. **Consumers own their side effects.** The coordinator only
   serializes interaction. Creating a Task+DelayedJob, playing Spotify,
   etc. happens in the consumer after `resolve` / on confirm tools.

#### First consumer: dated tasks / reminders

Dated creates go through propose → (optional revise) → confirm.
Task/reminder tools allow **at most one** active confirmation: a
second propose while one is active is rejected (defense). The model
must walk multi-item utterances sequentially (propose A → resolve →
propose B). The coordinator may still queue for other domains.

```text
tasks_propose_deadline / reminders_propose
    → due_type absolute|relative → freeze due_utc
    → submit(requires={USER_CONFIRMATION}) if free
    → else error (finish active first)

tasks_revise_pending
    → revise_active (correction only)

tasks_confirm_pending   # zero temporal args
    → create from frozen due_utc → resolve_active
    → model proposes next remaining item if any

tasks_discard_pending
    → discard_active
```

Local/relative → UTC conversion and persistence live in the task tools /
stores. The coordinator never parses "tomorrow" or timezones.

Any new feature that needs exclusive user confirmation should call
`SessionMemory.actions.submit(...)` with `requires={USER_CONFIRMATION}`
(or another resource string) instead of inventing a second pending
slot on session memory.

### Domain: Task vs Reminder (do not conflate)

A **Task** is a pending **user intention**.

A **Reminder** (DelayedJob of type `reminder`) is a **temporal mechanism**
to notify the user about that intention (or a standalone nudge).

**Invariant:** every Task with a deadline has a linked reminder
(propose → confirm creates Task + DelayedJob atomically; deadline time
= `fire_at`, stored as UTC). Undated Tasks use `tasks_create` with no
due. If the user wants a task but the deadline is ambiguous, ask before
proposing.

They are different states and must not be confused:

```text
Reminder / DelayedJob
    fire_at < now  →  the originally chosen notify time has passed
                      (the temporal event is no longer "pending")

Task
    OPEN       →  the intention is still pending
    COMPLETED  →  the intention was done (explicit domain action)
    CANCELLED  →  the intention was discarded (explicit domain action)
```

**Rule:** `Reminder.fire_at < now` means only that the notify window
passed. It does **not** mean the associated Task was completed,
cancelled, or abandoned. The passage of time never changes Task status.
Only an explicit domain operation (`tasks_complete`, cancel, etc.) may
move a Task from `OPEN` to `COMPLETED` or `CANCELLED`.

Consequently:

1. A Task may remain `OPEN` after its linked reminder has already fired
   or been marked `triggered`.
2. An open Task whose reminder is overdue is still a pending intention —
   and is a candidate for **proactive recovery**: when deferred fires
   become deliverable, Jarvis reads overdue intentions, speaks a
   **concrete brief** (task titles / messages), writes that line into
   SessionMemory (or primes the next session if spoken out-of-session),
   then clears the ephemeral deferred buffer. Lock/unlock is only a
   delivery gate for TTS — not the source of truth for what is overdue.
   Recovery does **not** complete or cancel Tasks.
3. Completing or cancelling the Task ends the intention, regardless of
   whether its reminder already fired or was cancelled.
4. The DelayedJob scheduler must **not** infer Task status from the
   clock. It may read Tasks (e.g. skip firing if the Task is no longer
   open) but must not complete/cancel Tasks because time passed.

Example:

```text
User: "Remind me at 19:00 that I have to go for a run."

→ Task { title: "Go for a run", status: OPEN }
→ Reminder { fire_at: 19:00, task_id: <task> }

19:00 → Reminder fires (triggered). Task stays OPEN.

22:00 → Reminder is temporally past. Task is still OPEN
        if the user never completed or cancelled it.
```

Do **not** treat an overdue reminder as a completed Task, and do **not**
auto-delete the Task↔Reminder association solely because `fire_at`
elapsed.

Read-side helpers for recovery (pure domain — no lock / TTS):

```text
get_overdue_intentions(tasks, jobs) → list[OverdueIntention]
build_overdue_recovery_brief(tasks, jobs, deferred=...) → list[...]
format_overdue_recovery_speech(items) → str
```

Returns / formats open Tasks linked to a non-cancelled reminder whose
`fire_at` is already past (plus optional deferred standalone nudges).
Scheduler remains unaware of this query.

To move the notify time without changing the intention:

```text
reschedule_task_reminder(task_id, new_fire_at)
    → DelayedJob.fire_at = new_fire_at, status = pending
    → Task unchanged
```

Prefer this over creating a second Task when the user says
"remind me about that tomorrow".

---

# 31. Conversation Context

Conversation context can be represented as a sequence of messages:

```text
SYSTEM
USER
ASSISTANT
USER
ASSISTANT
...
```

Example:

```text
USER:
I'm tired today.

ASSISTANT:
Long day?

USER:
What did I tell you before?

ASSISTANT:
You said you were tired today.
```

History should not grow indefinitely.

One strategy is to retain only the last `N` messages:

```text
Sliding Window
```

For example:

```text
last 6-10 interactions
```

Longer conversations could later use:

```text
summary
+
recent messages
```

This limits the size of the context sent to the model.

---

# 32. Text-to-Speech

Jarvis responses are synthesized using Piper.

Pipeline:

```text
Response text
      ↓
TTS sanitization
      ↓
Piper
      ↓
Audio
      ↓
Speaker
```

TTS runs locally.

This allows the agent to respond verbally without external speech-synthesis services.

---

# 33. TTS Sanitization

Text generated by an LLM can contain elements that should not be spoken:

```text
emoji
Markdown (**bold**, *italics*, bullets, links, code fences)
formatting symbols
```

Example:

```text
"I'm fine! 😊 **Study Algebra**"
```

The interface can preserve the original response in logs while Piper
receives plain speech text via `sanitize_for_tts()` /
`features.plain_text.plain_for_speech` (Markdown unwrapped, then
decorative unicode dropped). Task titles and reminder messages are
also stripped on write so the store never keeps `**…**`.

Conceptually:

```text
Agent response
      │
      ├──────────────→ logs / conversation
      │
      ▼
sanitize_for_tts()
      │
      ▼
Piper
```

---

# 34. Process Management

Jarvis can run in the background with:

```bash
make start
```

The PID is stored in:

```text
.jarvis.pid
```

This supports:

```bash
make status
make stop
make restart
```

without searching arbitrarily through system processes.

Logs are stored in:

```text
jarvis.log
```

and can be viewed with:

```bash
make logs
```

---

# 35. Makefile Lifecycle

The Makefile defines the project lifecycle.

```text
                 make setup
                     │
                     ▼
                 Environment
                     │
                     ▼
                  make voice
                     │
                     ▼
                Voice profile
                     │
                     ▼
                  make start
                     │
                     ▼
                    Jarvis
```

`check-setup` prevents commands that require the environment from running before installation is complete.

`check-voice` prevents Jarvis from starting without a configured identity.

As a result, users normally do not need to manage the virtual environment manually.

---

# 36. Security Model

Jarvis uses multiple independent layers.

```text
                    Audio
                      │
                      ▼
               Wake-word detection
                      │
                      ▼
                  RMS filter
                      │
                      ▼
                 WebRTC VAD
                      │
                      ▼
                   Whisper
                      │
                      ▼
             Speaker verification
             (+ AuthSession)
                      │
                      ▼
            Semantic Intent Router
                      │
              ┌───────┴────────┐
              │                │
              ▼                ▼
        Known command      Unknown input
              │                │
              ▼                ▼
          Allowlist         Local LLM
              │                │
              ▼                ▼
          subprocess       Tool Registry
                               │
                               ▼
                    Known functions
                    (APIs / system / computer)
```

The architecture preserves an important property:

```text
Whisper does not control the shell.

Qwen does not control the shell.
Qwen does not move the mouse directly.
OS tools accept command strings, but trusted code parses them into argv
and enforces allowlists / denylists (`shell=False`).
```

Models produce information or structured intents.

Deterministic code—the allowlist and tool registry—controls which operations can execute.

---

# 37. Security Boundaries

The system defines several trust levels:

```text
Audio
  ↓
Untrusted

Whisper transcription
  ↓
Untrusted text

LLM output
  ↓
Untrusted structured intent

Tool Registry / Allowlist
  ↓
Trusted boundary

Known implementation
  ↓
Execution
```

This means model output must never be interpreted automatically as executable code.

Unsafe example:

```text
LLM
 ↓
"sudo ..."
 ↓
shell
```

Expected example:

```text
LLM
 ↓
tool="weather"
 ↓
Registry
 ↓
known weather()
```

---

# 38. Speaker Verification Security

Speaker verification reduces the risk of accepting commands from other people.

However, it must not be treated as a cryptographic authentication mechanism.

Possible attacks include:

- recordings;
- audio playback;
- voice cloning;
- generative voice models.

Particularly sensitive operations may therefore require additional safeguards.

Conceptually:

```text
normal action
     ↓
speaker verification
     ↓
execute


sensitive action
     ↓
speaker verification
     ↓
additional confirmation
     ↓
execute
```

---

# 39. Performance Strategy

Jarvis avoids running heavyweight models when they are unnecessary.

The pipeline uses progressively more expensive layers.

```text
RMS
 ↓
very cheap

WebRTC VAD
 ↓
cheap

Whisper
 ↓
more expensive

ECAPA
 ↓
more expensive (often skipped inside AuthSession)

Semantic Intent Router (MiniLM)
 ↓
cheap relative to LLM

Qwen
 ↓
expensive relative to router

Vision (computer locate)
 ↓
expensive, only when needed

External tools
 ↓
network dependent
```

This avoids unnecessary inference.

Example:

```text
keyboard noise
    ↓
VAD rejects
    ↓
STOP
```

The following do not run:

```text
Whisper
ECAPA
Qwen
```

For a known command:

```text
"lock my computer"
     ↓
Whisper
     ↓
ECAPA (if needed)
     ↓
Intent Router
     ↓
Allowlist action
```

Qwen is not required either.

## Slow-path latency: one runner, one cached prefix

When the LLM *does* run, the cost of a turn is dominated by work that has
nothing to do with the user's sentence. A warm `llama3.1:8b` on an RTX 3060
used to take ~13 s to answer "I'm fine thanks". Measured breakdown (from
`journalctl -u ollama`):

```text
extractor call   num_ctx=2048   → Ollama reloads the runner        ~2.0 s
agent call       num_ctx=16384  → Ollama reloads it again, KV empty ~2.1 s
cold prefill     9.6k tokens (29 tool schemas + prompts + history)  ~5.6 s
tool misfire     memory_list / web_search("Ok")                     +1 round
```

Five host-side changes bring the same turn to ~0.8 s. Each one is a
property the code now guarantees, with a test that fails if it regresses.

### 1. One `num_ctx` per model

Ollama keys the loaded runner on context size. Three callers (extractor,
narrator, specialist) used smaller `num_ctx` values than the agent against
the *same* model, so every turn unloaded and reloaded the weights twice.

```text
config.CTX_LENGTH        → the only num_ctx sent to the coordinator model
config.MODEL_KEEP_ALIVE  → 30m, longer than a pause between spoken turns
```

Guard: `tests/agents/test_llm_options.py`.

### 2. Real inference counters

Ollama reports `load_duration`, `prompt_eval_count/duration`,
`eval_count/duration` on every response (final chunk when streaming).
`agents/llm_client.py::inference_stats` surfaces them; every LLM call logs
one line:

```text
[agent:timing]     load=0.00s prefill=9412tok/0.03s gen=8tok/0.15s wall=0.52s   # prefix hit
[agent:timing]     load=2.99s prefill=9366tok/5.41s gen=24tok/0.49s wall=8.43s  # reload + cold
[store:extractor]  intent=list_reminders keep=None load=0.24s prefill=256tok/0.05s ...
```

`prefill` is the prompt size; a 9k prompt that prefills in tens of
milliseconds is a KV-cache hit, seconds mean cold. `load` > 0 means Ollama
reloaded the model.

### 3. Static → dynamic prompt order

llama.cpp reuses the KV cache for the longest prefix identical to the
previous request. Anything that changes per turn must therefore come
*after* the large stable parts.

```text
system block (agents/runtime.py::system_content)

  prompt files + packs          stable per process
  timezone, home, user name     stable
  persistent preferences        changes when memory changes
  ── cache boundary ──────────────────────────────
  current datetime (seconds)    changes every turn
  session events                changes every turn
  ACTIVE confirmation           changes every turn
```

Guard: `tests/agents/test_prefix_cache.py`.

### 4. Tool schemas inside the cached prefix (derived model)

Ollama's stock `llama3.1` template renders the tool JSON **inside the last
user message** ("Given the following functions … Question: …"). Two
effects: the ~2.7k tool tokens sit after the per-turn text, so they are
re-evaluated every turn; and on the second round of a turn (after a tool
result) the user message is no longer last, the block disappears, and the
prefix diverges again.

`agents/ollama_models.py` derives `jarvis-<model>` once (`FROM` the base,
shared weights, no copy) with a template that renders tools at the head of
the system block and keeps the stock tool-call wire format, so Ollama's
parser is unchanged. `OllamaClient` swaps the name transparently; the user
keeps configuring `llama3.1:8b`, non-llama templates are left alone, and
any Ollama error falls back to the base model.

```text
measured per-turn cache misses

  stock template, dynamic last     3663 tokens   2.3 s
  derived template                   58 tokens   0.08 s
```

The template also says "only call a function when it is actually needed;
for greetings and ordinary conversation answer directly", which removed the
`web_search("Ok")` / `memory_list` misfires on small talk. The few that
remain (`memory_remember` on "be concise") are rejected by the host write
policy and cost one ~1 s round, never a persisted entry.

Guard: `tests/agents/test_ollama_models.py`.

### 5. Gate the extractor

The store extractor is a full 8B inference with its own prompt, run before
every turn so "show my reminders" can take a deterministic path. For
ordinary chat it always answered `general`, at ~1.5 s per turn (prefill +
JSON + swapping the agent's cached prefix out and back in).

`agents/store_gate.py` asks a much simpler question with the MiniLM encoder
already loaded for the intent router (~5 ms): *could this be about listing
or deleting reminders/tasks, or reading memory?* Clear "no" skips the
extractor. It is tuned for recall: a false positive costs one extractor
call; a false negative still works through the coordinator's own tools
(`reminders_list`, `memory_recall`, …). Calibration with positives and
negatives lives in `tests/agents/test_store_gate.py`.

### What was deliberately *not* done

A "no tools for chit-chat" fast path. With tools in the cached prefix,
dropping them saves no prefill; alternating tool sets between turns was
measured at ~1 s of KV-cache swap per switch — slower than a stable core
set — and it silently removes capabilities ("is it going to rain?" has no
trigger word). `CORE_PACK_IDS` must stay stable across ordinary turns;
`test_small_talk_turns_keep_one_tool_set` enforces it.

### Result

```text
"I'm fine thanks", warm model, RTX 3060

                         before        after
model reloads / turn        2            0
tokens re-evaluated      ~9.4k        50–150
extractor inference      always    store-like only
wall to answer           ~13 s        ~0.8 s
```

Server-side knobs and the energy view are in
[INFERENCE_STRATEGY.md](INFERENCE_STRATEGY.md).

---

# 40. Fast Path vs Slow Path

Jarvis has two primary paths.

## Fast Path

```text
Speech
 ↓
Whisper
 ↓
Identity / AuthSession
 ↓
Semantic Intent Router
 ↓
Allowlist action
```

Characteristics:

```text
deterministic
fast
cheap
predictable
```

## Slow Path

```text
Speech
 ↓
Whisper
 ↓
Identity / AuthSession
 ↓
No intent match
 ↓
Qwen
 ↓
Conversation / Tools
 (weather, calendar, search, computer)
 ↓
Response
```

Characteristics:

```text
flexible
natural language
tool capable
more computationally expensive
```

This separation makes it possible to use a local LLM as the final interpretation layer without depending on it for every action.

---

# 41. Current Stack

```text
Audio capture          sounddevice / soundfile
Wake word              openWakeWord
Voice activity         WebRTC VAD
Speech-to-text         faster-whisper
Speaker recognition    SpeechBrain / ECAPA-TDNN
Intent routing         sentence-transformers (MiniLM)
Local LLM              Ollama / qwen3:4b-instruct
Local vision           Ollama / qwen3-vl (computer locate)
Text-to-speech         Piper
Weather                Open-Meteo
Web search             DuckDuckGo (ddgs)
Calendar               Google Calendar API (optional)
Desktop input          PyAutoGUI
OS control             system/ (Linux V1; argv allowlists)
Numerical ops          NumPy
Process execution      subprocess (allowlist / typed tools only)
Orchestration          Python / Make
```

---

# 42. Current Architecture Summary

The current architecture can be summarized as follows:

```text
                         ┌───────────────┐
                         │  Microphone   │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │ openWakeWord  │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │ RMS + WebRTC  │
                         │      VAD      │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │    Whisper    │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │ ECAPA + Auth  │
                         │    Session    │
                         └───────┬───────┘
                                 │
                                 ▼
                     ┌───────────────────────┐
                     │ Semantic Intent Router│
                     └───────────┬───────────┘
                                 │
                      ┌──────────┴──────────┐
                      │                     │
                      ▼                     ▼
               ┌─────────────┐       ┌─────────────┐
               │ Known Action│       │ Ollama/Qwen │
               └──────┬──────┘       └──────┬──────┘
                      │                     │
                      ▼                     ▼
               ┌─────────────┐       ┌─────────────┐
               │  Allowlist  │       │Tool Registry│
               └──────┬──────┘       └──────┬──────┘
                      │                     │
                      ▼              ┌──────┴───────┐
               ┌─────────────┐       │              │
               │   System    │       ▼              ▼
               │   Action    │   Info APIs     System + Computer
               └─────────────┘   (weather /    (open apps /
                                  calendar /    a11y / vision)
                                  search)
                                        │
                                        ▼
                                  ┌─────────────┐
                                  │    Qwen     │
                                  │  Response   │
                                  └──────┬──────┘
                                         │
                                         ▼
                                  ┌─────────────┐
                                  │    Piper    │
                                  │     TTS     │
                                  └─────────────┘
```

---

# 43. Customization

Jarvis is designed so that another person can adapt it without rebuilding the pipeline.

The natural extension points are:

```text
config.json
  → name, city, thresholds, TTS voice, Whisper model, timezone

prompts/system.txt + personality.txt
  → behavior, style, tool rules

INTENT_EXAMPLES + COMMANDS
  → fast system commands (allowlist)

TOOLS registry
  → new agent capabilities

Voice enrollment
  → owner identity
```

Typical customization examples:

- change the personality or response language;
- add a fixed command (`open my IDE`) to the fast path;
- register a new tool for notes, home automation, or a custom API;
- tune wake-word, speaker, and intent thresholds for the environment;
- connect Google Calendar, or leave it disabled.

The rule that applies to every customization is:

```text
New capability → explicit registry / allowlist entry
Never → free-form shell or arbitrary code from the model
(OS tools parse to argv + allowlists; still not a free shell)
```

---

# 44. Design Principle

Jarvis's core principle is:

```text
Use the cheapest deterministic layer capable of solving the request.

Escalate to intelligence only when necessary.
```

Therefore:

```text
Noise
→ VAD

Known system command
→ semantic intent router + allowlist

Natural language / ambiguity
→ local LLM

External information
→ tool (weather / calendar / search)

Desktop interaction
→ computer tools (a11y, then vision)

Natural response
→ local LLM

Speech output
→ Piper
```

The LLM serves as a reasoning and interpretation layer.

It does not replace the deterministic security, authorization, and execution layers.

This keeps Jarvis:

- local;
- personal;
- customizable;
- useful for many tasks;
- relatively efficient;
- controlled;
- conversational.


# 45. Running Tests
python3 -m tests.[file]