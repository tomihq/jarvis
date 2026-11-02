import assert from "node:assert/strict";
import test from "node:test";

import {
  composerState,
  initialSession,
  reduceSession,
} from "./reduce.js";

function apply(events, session = initialSession()) {
  return events.reduce(reduceSession, session);
}

test("snapshot opens a session and keeps history order", () => {
  const session = apply([
    { type: "session", active: true },
    { type: "state", state: "listening" },
    { type: "input", mode: "both", busy: false, allows_text: true },
    {
      type: "history",
      messages: [
        { role: "user", text: "Hello" },
        { role: "assistant", text: "Hi." },
      ],
    },
  ]);

  assert.equal(session.sessionActive, true);
  assert.equal(session.state, "listening");
  assert.deepEqual(
    session.messages.map((msg) => msg.text),
    ["Hello", "Hi."]
  );
});

test("history replaces the feed instead of appending", () => {
  const session = apply([
    { type: "transcript", role: "user", text: "Hello" },
    {
      type: "history",
      messages: [{ role: "user", text: "Hello" }],
    },
  ]);
  assert.equal(session.messages.length, 1);
  assert.equal(session.messages[0].text, "Hello");
});

test("stream deltas land on the open line and a cut replaces it", () => {
  const session = apply([
    { type: "transcript_start", role: "assistant", id: 3 },
    { type: "transcript_delta", id: 3, delta: "Hel" },
    { type: "transcript_delta", id: 3, delta: "lo" },
    { type: "transcript_truncate", id: 3, role: "assistant", text: "Hel" },
  ]);

  assert.equal(session.messages.length, 1);
  assert.equal(session.messages[0].text, "Hel");
  assert.equal(session.messages[0].streaming, false);
});

test("abandon drops an empty stream and a closed session clears the feed", () => {
  const streaming = apply([
    { type: "transcript_start", role: "assistant", id: 1 },
    { type: "transcript_abandon", id: 1 },
  ]);
  assert.equal(streaming.messages.length, 0);

  const closed = apply(
    [{ type: "session", active: false }],
    apply([
      { type: "session", active: true },
      { type: "transcript", role: "user", text: "Remember this" },
    ])
  );
  assert.equal(closed.sessionActive, false);
  assert.equal(closed.messages.length, 0);
  assert.equal(closed.state, "idle");
});

test("unknown state is ignored and activity clears when listening", () => {
  const session = apply([
    { type: "state", state: "thinking" },
    { type: "activity", message: "Looking at your calendar…" },
    { type: "state", state: "nope" },
    { type: "state", state: "listening" },
  ]);
  assert.equal(session.state, "listening");
  assert.equal(session.activity, "");
});

test("composer blocks while Jarvis is speaking and hides in voice mode", () => {
  const speaking = composerState({
    ...initialSession(),
    link: "live",
    state: "speaking",
    mode: "both",
    allowsText: true,
  });
  assert.equal(speaking.canSend, false);
  assert.equal(speaking.canStop, true);

  const voice = composerState({
    ...initialSession(),
    link: "live",
    mode: "voice",
    allowsText: false,
  });
  assert.equal(voice.visible, false);
  assert.equal(voice.canSend, false);
});
