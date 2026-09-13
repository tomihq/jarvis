(() => {
  const STATUS = {
    idle: "STANDBY",
    listening: "LISTENING",
    thinking: "PROCESSING",
    speaking: "SPEAKING",
  };

  const app = document.getElementById("app");
  const statusLabel = document.getElementById("status-label");
  const metricState = document.getElementById("metric-state");
  const orbButton = document.getElementById("orb-button");
  const chat = document.getElementById("chat");
  const messagesEl = document.getElementById("messages");
  const clockEl = document.getElementById("clock");
  const coordsEl = document.getElementById("coords");
  const sysLog = document.getElementById("sys-log");
  const linkStatus = document.getElementById("link-status");
  const sessionStatus = document.getElementById("session-status");
  const waveCanvas = document.getElementById("wave");
  const waveCtx = waveCanvas.getContext("2d");
  const atmoPanel = document.querySelector(".atmo-panel");
  const atmoTemp = document.getElementById("atmo-temp");
  const atmoPlace = document.getElementById("atmo-place");
  const atmoConditions = document.getElementById("atmo-conditions");
  const atmoFeels = document.getElementById("atmo-feels");
  const atmoHumidity = document.getElementById("atmo-humidity");

  const WEATHER_REFRESH_MS = 5 * 60 * 1000;

  let expanded = false;
  let ws = null;
  let reconnectTimer = null;
  let currentState = "idle";
  let sessionActive = false;
  let logLines = [];
  let wavePhase = 0;

  function pushLog(line) {
    const stamp = new Date().toLocaleTimeString("en-GB", { hour12: false });
    logLines.push(`[${stamp}] ${line}`);
    if (logLines.length > 8) logLines = logLines.slice(-8);
    sysLog.textContent = logLines.join("\n");
  }

  function setState(state) {
    if (!STATUS[state]) return;
    currentState = state;
    app.dataset.state = state;
    statusLabel.textContent = STATUS[state];
    metricState.textContent = state.toUpperCase();
    pushLog(`STATE → ${state.toUpperCase()}`);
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
    orbButton.title = expanded
      ? "Collapse conversation"
      : "Expand conversation";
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
    roleEl.textContent = role === "user" ? "USER" : "JARVIS";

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
        sessionActive = !!event.active;
        sessionStatus.textContent = sessionActive
          ? "SESSION · ACTIVE"
          : "SESSION · STANDBY";
        pushLog(sessionActive ? "SESSION OPEN" : "SESSION CLOSED");
        break;
      case "transcript":
        appendMessage(event.role, event.text);
        pushLog(
          event.role === "user"
            ? `RX · ${String(event.text).slice(0, 42)}`
            : `TX · ${String(event.text).slice(0, 42)}`
        );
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
      linkStatus.textContent = "WS · ONLINE";
      pushLog("UPLINK ESTABLISHED");
    });

    ws.addEventListener("message", (ev) => {
      try {
        handleEvent(JSON.parse(ev.data));
      } catch (_) {
        /* ignore */
      }
    });

    ws.addEventListener("close", () => {
      linkStatus.textContent = "WS · RETRY";
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connect, 1200);
    });

    ws.addEventListener("error", () => {
      ws.close();
    });
  }

  function tickClock() {
    const now = new Date();
    const h = String(now.getHours()).padStart(2, "0");
    const m = String(now.getMinutes()).padStart(2, "0");
    const s = String(now.getSeconds()).padStart(2, "0");
    const ms = String(Math.floor(now.getMilliseconds() / 10)).padStart(2, "0");
    clockEl.textContent = `${h}:${m}:${s}.${ms}`;
  }

  function formatTemp(value) {
    if (value == null || Number.isNaN(Number(value))) return "--°";
    return `${Math.round(Number(value))}°`;
  }

  function shortPlace(location) {
    if (!location) return "CABA · LOCAL";
    const parts = String(location).split(",").map((p) => p.trim());
    if (parts[0].toLowerCase().includes("buenos aires")) {
      return "CABA · AR";
    }
    return parts.slice(0, 2).join(" · ").toUpperCase();
  }

  function renderWeather(data) {
    atmoPanel.dataset.status = "live";
    atmoTemp.textContent = formatTemp(data.temperature_c);
    atmoPlace.textContent = shortPlace(data.location);
    atmoConditions.textContent = data.conditions || "—";
    atmoFeels.textContent = formatTemp(data.feels_like_c);
    atmoHumidity.textContent =
      data.humidity_pct == null ? "--%" : `${Math.round(Number(data.humidity_pct))}%`;
  }

  function renderWeatherError() {
    atmoPanel.dataset.status = "error";
    atmoTemp.textContent = "--°";
    atmoPlace.textContent = "CABA · OFFLINE";
    atmoConditions.textContent = "SIGNAL LOST";
    atmoFeels.textContent = "--°";
    atmoHumidity.textContent = "--%";
  }

  async function fetchWeather() {
    try {
      const res = await fetch("/api/weather", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.error) throw new Error(data.error);
      renderWeather(data);
      pushLog(`ATMO · ${formatTemp(data.temperature_c)} ${data.conditions || ""}`.trim());
    } catch (_) {
      renderWeatherError();
      pushLog("ATMO · UPLINK FAILED");
    }
  }

  function updateCoords() {
    // Decorative local readout — not real GPS.
    const lat = (-34.6 + Math.sin(Date.now() / 90000) * 0.01).toFixed(4);
    const lon = (-58.38 + Math.cos(Date.now() / 110000) * 0.01).toFixed(4);
    const alt = (18 + Math.sin(Date.now() / 40000) * 2).toFixed(1);
    coordsEl.textContent = `LAT ${lat} · LON ${lon} · ALT ${alt}m`;
  }

  function drawWave() {
    const w = waveCanvas.width;
    const h = waveCanvas.height;
    waveCtx.clearRect(0, 0, w, h);

    waveCtx.strokeStyle = "rgba(79,210,255,0.2)";
    waveCtx.beginPath();
    waveCtx.moveTo(0, h / 2);
    waveCtx.lineTo(w, h / 2);
    waveCtx.stroke();

    const active =
      currentState === "speaking" || currentState === "listening";
    const amp = active
      ? currentState === "speaking"
        ? 22
        : 14
      : 4;
    const freq = active ? 0.085 : 0.04;
    const speed = active ? 0.22 : 0.05;

    wavePhase += speed;
    waveCtx.beginPath();
    waveCtx.strokeStyle = active ? "#9aeeff" : "#3a7aa8";
    waveCtx.lineWidth = 1.6;
    waveCtx.shadowColor = "rgba(79,210,255,0.55)";
    waveCtx.shadowBlur = active ? 8 : 0;

    for (let x = 0; x < w; x++) {
      const y =
        h / 2 +
        Math.sin(x * freq + wavePhase) * amp +
        Math.sin(x * freq * 2.3 + wavePhase * 1.4) * (amp * 0.35);
      if (x === 0) waveCtx.moveTo(x, y);
      else waveCtx.lineTo(x, y);
    }
    waveCtx.stroke();
    waveCtx.shadowBlur = 0;

    requestAnimationFrame(drawWave);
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
    if (
      !orbButton.contains(ev.target) &&
      !chat.contains(ev.target) &&
      (ev.target === app ||
        ev.target.classList.contains("grid-bg") ||
        ev.target.classList.contains("vignette") ||
        ev.target.classList.contains("core-stage"))
    ) {
      setExpanded(false);
    }
  });

  setState("idle");
  setExpanded(false);
  pushLog("HUD ONLINE");
  connect();
  fetchWeather();
  tickClock();
  updateCoords();
  setInterval(tickClock, 40);
  setInterval(updateCoords, 1500);
  setInterval(fetchWeather, WEATHER_REFRESH_MS);
  drawWave();
})();
