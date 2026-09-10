(() => {
  const STATUS = {
    idle: "Waiting",
    listening: "Listening",
    thinking: "Thinking",
    speaking: "Speaking",
  };

  const app = document.getElementById("app");
  const statusLabel = document.getElementById("status-label");
  const orbButton = document.getElementById("orb-button");
  const chat = document.getElementById("chat");
  const messagesEl = document.getElementById("messages");

  let expanded = false;
  let ws = null;
  let reconnectTimer = null;

  function setState(state) {
    if (!STATUS[state]) return;
    app.dataset.state = state;
    statusLabel.textContent = STATUS[state];
  }

  function setExpanded(next) {
    expanded = next;
    app.classList.toggle("expanded", expanded);
    app.classList.toggle("compact", !expanded);
    chat.hidden = !expanded;
    orbButton.setAttribute(
      "aria-label",
      expanded ? "Collapse conversation" : "Expand conversation"
    );
    orbButton.title = expanded ? "Collapse conversation" : "Expand conversation";
    if (expanded) {
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }
  }

  function appendMessage(role, text) {
    if (!text) return;
    const wrap = document.createElement("article");
    wrap.className = `msg msg-${role}`;

    const roleEl = document.createElement("p");
    roleEl.className = "msg-role";
    roleEl.textContent = role === "user" ? "You" : "Jarvis";

    const textEl = document.createElement("p");
    textEl.className = "msg-text";
    textEl.textContent = text;

    wrap.append(roleEl, textEl);
    messagesEl.appendChild(wrap);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function renderHistory(messages) {
    messagesEl.replaceChildren();
    for (const msg of messages || []) {
      appendMessage(msg.role, msg.text || msg.content || "");
    }
  }

  function handleEvent(event) {
    switch (event.type) {
      case "state":
        setState(event.state);
        break;
      case "session":
        if (!event.active) {
          // Keep history until next wake clears via history event.
        }
        break;
      case "transcript":
        appendMessage(event.role, event.text);
        break;
      case "history":
        renderHistory(event.messages);
        break;
      default:
        break;
    }
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${location.host}/ws`;

    ws = new WebSocket(url);

    ws.addEventListener("open", () => {
      statusLabel.dataset.connected = "1";
    });

    ws.addEventListener("message", (ev) => {
      try {
        handleEvent(JSON.parse(ev.data));
      } catch (_) {
        /* ignore malformed payloads */
      }
    });

    ws.addEventListener("close", () => {
      statusLabel.dataset.connected = "0";
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connect, 1200);
    });

    ws.addEventListener("error", () => {
      ws.close();
    });
  }

  orbButton.addEventListener("click", () => {
    setExpanded(!expanded);
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && expanded) {
      setExpanded(false);
    }
  });

  document.addEventListener("click", (ev) => {
    if (!expanded) return;
    if (app.contains(ev.target) && !orbButton.contains(ev.target) && !chat.contains(ev.target)) {
      // clicks on atmosphere / empty stage collapse
      if (ev.target === app || ev.target.classList.contains("atmosphere") || ev.target.classList.contains("stage")) {
        setExpanded(false);
      }
    }
  });

  setState("idle");
  setExpanded(false);
  connect();
})();
