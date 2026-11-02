import { useEffect, useRef, useState } from "react";

import { Orb } from "./Orb.jsx";
import { MODE_HINT, STATUS_LABEL } from "./jarvis/reduce.js";
import { useJarvis } from "./jarvis/useJarvis.js";

const MODES = [
  { id: "voice", label: "Voice" },
  { id: "both", label: "Both" },
  { id: "text", label: "Text" },
];

function linkLabel(link) {
  if (link === "live") return "Here";
  if (link === "connecting") return "Connecting";
  return "Away";
}

export function App() {
  const { session, draft, setDraft, submit, stop, setMode, composer } =
    useJarvis();
  const feedRef = useRef(null);
  const [clock, setClock] = useState(() => formatClock(new Date()));

  useEffect(() => {
    const timer = setInterval(() => setClock(formatClock(new Date())), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const feed = feedRef.current;
    if (feed) feed.scrollTop = feed.scrollHeight;
  }, [session.messages, session.activity]);

  const status = STATUS_LABEL[session.state] || STATUS_LABEL.idle;
  const hint = MODE_HINT[session.mode] || MODE_HINT.both;

  function onSubmit(event) {
    event.preventDefault();
    submit();
  }

  return (
    <div className="shell" data-state={session.state} data-link={session.link}>
      <div className="grid-bg" />
      <div className="vignette" />

      <header className="top">
        <div>
          <p className="name">J.A.R.V.I.S</p>
          <p className="sub">Just A Rather Very Intelligent System</p>
        </div>
        <div className="top-meta">
          <p className="clock">{clock}</p>
          <p className="link">
            {linkLabel(session.link)}
            {session.sessionActive ? " · In conversation" : " · Standing by"}
          </p>
        </div>
      </header>

      <main className="stage">
        <Orb state={session.state} label={status} />

        <section className="dialogue" aria-label="Conversation">
          <div className="feed" ref={feedRef}>
            {session.messages.length === 0 ? (
              <p className="empty">Tell Jarvis what you want.</p>
            ) : (
              session.messages.map((msg) => (
                <article
                  key={msg.key}
                  className={`msg msg-${msg.role}${msg.streaming ? " is-streaming" : ""}`}
                >
                  <p className="msg-role">
                    {msg.role === "user" ? "You" : "Jarvis"}
                  </p>
                  <p className="msg-text">{msg.text}</p>
                </article>
              ))
            )}
          </div>
          {session.activity ? (
            <p className="activity" role="status">
              {session.activity}
            </p>
          ) : null}
        </section>
      </main>

      <footer className="dock">
        {session.link === "offline" ? (
          <p className="notice" role="status">
            Jarvis isn't running. Start it and this screen will connect on its own.
          </p>
        ) : null}
        {session.notice ? (
          <p className="notice" role="status">
            {session.notice}
          </p>
        ) : null}

        <div className="modes" role="group" aria-label="How you talk to Jarvis">
          {MODES.map((mode) => (
            <button
              key={mode.id}
              type="button"
              className={session.mode === mode.id ? "is-on" : ""}
              aria-pressed={session.mode === mode.id}
              disabled={session.link !== "live"}
              onClick={() => setMode(mode.id)}
            >
              {mode.label}
            </button>
          ))}
        </div>
        <p className="hint">{hint}</p>

        {composer.visible ? (
          <form className="composer" onSubmit={onSubmit}>
            <input
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Tell Jarvis…"
              aria-label="Message"
              disabled={!composer.canSend}
              autoComplete="off"
            />
            {composer.canStop ? (
              <button type="button" className="stop" onClick={stop}>
                Stop
              </button>
            ) : (
              <button type="submit" disabled={!composer.canSend || !draft.trim()}>
                Send
              </button>
            )}
          </form>
        ) : null}
      </footer>
    </div>
  );
}

function formatClock(date) {
  return date.toLocaleTimeString("en-GB", { hour12: false });
}
