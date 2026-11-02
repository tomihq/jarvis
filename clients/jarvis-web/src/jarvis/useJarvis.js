import { useEffect, useRef, useState } from "react";

import { composerState, initialSession, reduceSession } from "./reduce.js";

const MIN_DELAY_MS = 500;
const MAX_DELAY_MS = 5000;

function socketUrl() {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws`;
}

export function useJarvis() {
  const [session, setSession] = useState(initialSession);
  const [draft, setDraft] = useState("");
  const wsRef = useRef(null);

  useEffect(() => {
    let disposed = false;
    let socket = null;
    let timer = null;
    let delay = MIN_DELAY_MS;

    function connect() {
      if (disposed) return;
      setSession((current) => ({ ...current, link: "connecting" }));
      const next = new WebSocket(socketUrl());
      socket = next;
      wsRef.current = next;

      next.onopen = () => {
        if (disposed || socket !== next) return;
        delay = MIN_DELAY_MS;
        setSession((current) => ({ ...current, link: "live", notice: "" }));
      };

      next.onmessage = (event) => {
        if (disposed || socket !== next) return;
        let data;
        try {
          data = JSON.parse(event.data);
        } catch {
          return;
        }
        setSession((current) => reduceSession(current, data));
      };

      next.onclose = () => {
        if (socket === next) {
          socket = null;
          if (wsRef.current === next) wsRef.current = null;
        }
        if (disposed) return;
        setSession((current) => ({ ...current, link: "offline" }));
        const wait = delay;
        delay = Math.min(MAX_DELAY_MS, wait * 2);
        timer = setTimeout(connect, wait);
      };
    }

    connect();
    return () => {
      disposed = true;
      clearTimeout(timer);
      const current = socket;
      socket = null;
      if (wsRef.current === current) wsRef.current = null;
      current?.close();
    };
  }, []);

  function send(payload) {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(payload));
    return true;
  }

  const composer = composerState(session);

  function submit() {
    const text = draft.trim();
    if (!text || !composer.canSend) return;
    if (!send({ type: "user_text", text })) {
      setSession((current) => ({
        ...current,
        notice: "Jarvis isn't available right now.",
      }));
      return;
    }
    setDraft("");
  }

  function stop() {
    if (!composer.canStop) return;
    send({ type: "stop" });
  }

  function setMode(mode) {
    send({ type: "set_mode", mode });
  }

  return { session, draft, setDraft, submit, stop, setMode, composer };
}
