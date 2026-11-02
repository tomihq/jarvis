/** Translate daemon UI events into screen state. No network, no DOM. */

export const VISUAL_STATES = [
  "idle",
  "listening",
  "thinking",
  "speaking",
  "cancelling",
];

export function initialSession() {
  return {
    link: "connecting",
    state: "idle",
    sessionActive: false,
    mode: "both",
    busy: false,
    allowsText: true,
    activity: "",
    notice: "",
    messages: [],
    seq: 0,
  };
}

function pushMessage(session, message) {
  const seq = session.seq + 1;
  return {
    ...session,
    seq,
    messages: [
      ...session.messages,
      { key: `m${seq}`, streaming: false, ...message },
    ],
  };
}

export function reduceSession(session, event) {
  if (!event || typeof event !== "object" || !event.type) return session;

  switch (event.type) {
    case "state": {
      if (!VISUAL_STATES.includes(event.state)) return session;
      const quiet = event.state === "idle" || event.state === "listening";
      return {
        ...session,
        state: event.state,
        activity: quiet ? "" : session.activity,
      };
    }

    case "session": {
      const active = !!event.active;
      if (!active) {
        return {
          ...session,
          sessionActive: false,
          state: "idle",
          activity: "",
          messages: [],
        };
      }
      return { ...session, sessionActive: true };
    }

    case "input":
    case "input_ack": {
      const mode = event.mode || session.mode;
      const allowsText =
        typeof event.allows_text === "boolean"
          ? event.allows_text
          : mode !== "voice";
      const notice =
        event.type === "input_ack" && event.ok === false
          ? "That mode isn't available."
          : session.notice;
      return {
        ...session,
        mode,
        busy: typeof event.busy === "boolean" ? event.busy : session.busy,
        allowsText,
        notice,
      };
    }

    case "history": {
      const messages = (event.messages || []).map((msg, index) => ({
        key: `h${index}`,
        streamId: index,
        role: msg.role === "user" ? "user" : "assistant",
        text: msg.text || msg.content || "",
        streaming: !!msg.streaming,
      }));
      return { ...session, messages };
    }

    case "transcript": {
      const text = event.text || "";
      if (!text) return session;
      return pushMessage(session, {
        streamId: null,
        role: event.role === "user" ? "user" : "assistant",
        text,
      });
    }

    case "transcript_start": {
      return pushMessage(session, {
        streamId: event.id,
        role: event.role === "user" ? "user" : "assistant",
        text: "",
        streaming: true,
      });
    }

    case "transcript_delta": {
      return {
        ...session,
        messages: session.messages.map((msg) =>
          msg.streamId === event.id
            ? { ...msg, text: msg.text + (event.delta || "") }
            : msg
        ),
      };
    }

    case "transcript_end":
    case "transcript_truncate": {
      const text = event.text || "";
      const exists = session.messages.some((msg) => msg.streamId === event.id);
      if (!exists) {
        if (!text) return session;
        return pushMessage(session, {
          streamId: event.id,
          role: event.role === "user" ? "user" : "assistant",
          text,
        });
      }
      return {
        ...session,
        messages: session.messages.flatMap((msg) => {
          if (msg.streamId !== event.id) return [msg];
          if (!text) return [];
          return [
            {
              ...msg,
              role: event.role === "user" ? "user" : msg.role,
              text,
              streaming: false,
            },
          ];
        }),
      };
    }

    case "transcript_abandon":
      return {
        ...session,
        messages: session.messages.filter((msg) => msg.streamId !== event.id),
      };

    case "activity": {
      const message = String(event.message || "").trim();
      if (!message) return session;
      return { ...session, activity: message };
    }

    case "user_text_ack":
      if (event.ok) return { ...session, notice: "" };
      return {
        ...session,
        notice: "That didn't go through. Try again.",
      };

    default:
      return session;
  }
}

export function composerState(session) {
  const allowsText = session.allowsText && session.mode !== "voice";
  const working =
    session.busy ||
    session.state === "thinking" ||
    session.state === "speaking" ||
    session.state === "cancelling";
  return {
    visible: allowsText,
    canSend: allowsText && !working && session.link === "live",
    canStop:
      session.link === "live" &&
      (session.state === "thinking" ||
        session.state === "speaking" ||
        session.state === "cancelling"),
  };
}

export const STATUS_LABEL = {
  idle: "Standby",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  cancelling: "Stopping",
};

export const MODE_HINT = {
  voice: "Say “Hey Jarvis”. Typing is off.",
  text: "Type below. The microphone is off.",
  both: "Voice or type. One turn at a time.",
};
