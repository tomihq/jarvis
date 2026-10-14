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

  const mediaPanel = document.querySelector(".media-panel");
  const mediaArt = document.getElementById("media-art");
  const mediaTitle = document.getElementById("media-title");
  const mediaArtists = document.getElementById("media-artists");
  const mediaBarFill = document.getElementById("media-bar-fill");
  const mediaElapsed = document.getElementById("media-elapsed");
  const mediaDuration = document.getElementById("media-duration");
  const mediaPrev = document.getElementById("media-prev");
  const mediaToggle = document.getElementById("media-toggle");
  const mediaNext = document.getElementById("media-next");
  const modeToggle = document.getElementById("mode-toggle");
  const chatComposer = document.getElementById("chat-composer");
  const chatInput = document.getElementById("chat-input");
  const chatSend = document.getElementById("chat-send");
  const chatHint = document.getElementById("chat-hint");

  const WEATHER_REFRESH_MS = 5 * 60 * 1000;
  const MODE_HINT = {
    voice: "MODE · VOICE — SAY “HEY JARVIS”",
    text: "MODE · TEXT — TYPE BELOW (MIC OFF)",
    both: "MODE · BOTH — VOICE OR TYPE · ONE TURN AT A TIME",
  };

  let expanded = false;
  let ws = null;
  let reconnectTimer = null;
  let currentState = "idle";
  let sessionActive = false;
  let logLines = [];
  let wavePhase = 0;
  let inputMode = "both";
  let inputBusy = false;

  let spotifySnap = null;
  let spotifyReceivedAt = 0;
  let mediaBusy = false;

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
    syncComposer();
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
      syncComposer();
      if (inputMode !== "voice" && chatInput && !chatInput.disabled) {
        chatInput.focus();
      }
    }
  }

  function wsSend(payload) {
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(payload));
    return true;
  }

  function syncComposer() {
    const allowsText = inputMode === "text" || inputMode === "both";
    const blocked =
      inputBusy ||
      currentState === "thinking" ||
      currentState === "speaking";
    if (chatComposer) {
      chatComposer.hidden = !allowsText;
    }
    if (chatInput) {
      chatInput.disabled = !allowsText || blocked;
    }
    if (chatSend) {
      chatSend.disabled = !allowsText || blocked;
    }
    if (modeToggle) {
      modeToggle.textContent = String(inputMode || "both").toUpperCase();
    }
    if (chatHint) {
      chatHint.textContent = MODE_HINT[inputMode] || MODE_HINT.both;
    }
    app.dataset.inputMode = inputMode;
  }

  function applyInput(event) {
    const prevMode = inputMode;
    if (event.mode) inputMode = event.mode;
    if (typeof event.busy === "boolean") inputBusy = event.busy;
    syncComposer();
    // Host republishes input every session-loop tick; log only real mode changes.
    if (event.mode && String(inputMode) !== String(prevMode)) {
      pushLog(
        `MODE → ${String(inputMode).toUpperCase()}` +
          (inputBusy ? " · BUSY" : "")
      );
    }
  }

  const streamNodes = new Map();

  function appendMessage(role, text, opts = {}) {
    if (!text && !opts.streaming) return null;
    const wrap = document.createElement("article");
    wrap.className = `msg msg-${role}`;
    if (opts.streaming) wrap.classList.add("msg-streaming");
    if (opts.streamId != null) wrap.dataset.streamId = String(opts.streamId);

    const roleEl = document.createElement("p");
    roleEl.className = "msg-role";
    roleEl.textContent = role === "user" ? "USER" : "JARVIS";

    const textEl = document.createElement("p");
    textEl.className = "msg-text";
    textEl.textContent = text || "";

    wrap.append(roleEl, textEl);
    messagesEl.appendChild(wrap);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return { wrap, textEl };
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
      case "transcript_start": {
        const node = appendMessage(event.role, "", {
          streaming: true,
          streamId: event.id,
        });
        if (node) streamNodes.set(event.id, node);
        pushLog("TX · STREAM");
        break;
      }
      case "transcript_delta": {
        const node = streamNodes.get(event.id);
        if (!node) break;
        node.textEl.textContent += event.delta || "";
        messagesEl.scrollTop = messagesEl.scrollHeight;
        break;
      }
      case "transcript_end": {
        const node = streamNodes.get(event.id);
        if (node) {
          node.textEl.textContent = event.text || "";
          node.wrap.classList.remove("msg-streaming");
          streamNodes.delete(event.id);
        } else {
          appendMessage(event.role || "assistant", event.text || "");
        }
        pushLog(`TX · ${String(event.text || "").slice(0, 42)}`);
        break;
      }
      case "transcript_abandon": {
        const node = streamNodes.get(event.id);
        if (node) {
          node.wrap.remove();
          streamNodes.delete(event.id);
        }
        break;
      }
      case "history":
        streamNodes.clear();
        renderHistory(event.messages);
        break;
      case "input":
      case "input_ack":
        applyInput(event);
        break;
      case "user_text_ack":
        if (!event.ok) {
          pushLog(`TX BLOCKED · ${String(event.error || "?").toUpperCase()}`);
          syncComposer();
        }
        break;
      case "spotify":
        applySpotifySnapshot(event);
        break;
      case "scene":
        if (window.jarvisScene && typeof window.jarvisScene.handleSceneEvent === "function") {
          window.jarvisScene.handleSceneEvent(event);
          pushLog(`SCENE · ${String(event.action || "?").toUpperCase()}`);
        }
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

  function formatMs(ms) {
    const total = Math.max(0, Math.floor(Number(ms) / 1000) || 0);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function currentProgressMs() {
    if (!spotifySnap || !spotifySnap.active) return 0;
    let progress = Number(spotifySnap.progress_ms) || 0;
    if (spotifySnap.is_playing && spotifyReceivedAt) {
      progress += Date.now() - spotifyReceivedAt;
    }
    const duration = Number(spotifySnap.duration_ms) || 0;
    if (duration > 0) progress = Math.min(progress, duration);
    return progress;
  }

  function paintSpotifyProgress() {
    const duration = spotifySnap ? Number(spotifySnap.duration_ms) || 0 : 0;
    const progress = currentProgressMs();
    const pct = duration > 0 ? (progress / duration) * 100 : 0;
    mediaBarFill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    mediaElapsed.textContent = formatMs(progress);
    mediaDuration.textContent = formatMs(duration);
  }

  function applySpotifySnapshot(data) {
    if (!data || data.error) {
      spotifySnap = null;
      spotifyReceivedAt = 0;
      mediaPanel.dataset.status = "error";
      mediaTitle.textContent = "OFFLINE";
      mediaArtists.textContent = data && data.error ? String(data.error).slice(0, 48) : "—";
      mediaArt.hidden = true;
      mediaArt.removeAttribute("src");
      mediaToggle.textContent = "❚❚";
      mediaToggle.setAttribute("aria-label", "Pause");
      mediaToggle.title = "Pause";
      paintSpotifyProgress();
      return;
    }

    const { type: _type, ...snap } = data;
    spotifySnap = snap;
    spotifyReceivedAt = Date.now();

    if (!snap.active) {
      mediaPanel.dataset.status = "idle";
      mediaTitle.textContent = "NO SIGNAL";
      mediaArtists.textContent = "—";
      mediaArt.hidden = true;
      mediaArt.removeAttribute("src");
    } else {
      mediaPanel.dataset.status = "live";
      mediaTitle.textContent = snap.title || "UNKNOWN TRACK";
      mediaArtists.textContent = snap.artists || "—";
      if (snap.album_art_url) {
        mediaArt.src = snap.album_art_url;
        mediaArt.hidden = false;
      } else {
        mediaArt.hidden = true;
        mediaArt.removeAttribute("src");
      }
    }

    if (snap.is_playing) {
      mediaToggle.textContent = "❚❚";
      mediaToggle.setAttribute("aria-label", "Pause");
      mediaToggle.title = "Pause";
    } else {
      mediaToggle.textContent = "▶";
      mediaToggle.setAttribute("aria-label", "Play");
      mediaToggle.title = "Play";
    }
    paintSpotifyProgress();
  }

  async function spotifyAction(action) {
    if (mediaBusy) return;
    mediaBusy = true;
    mediaPrev.disabled = true;
    mediaToggle.disabled = true;
    mediaNext.disabled = true;
    try {
      const res = await fetch(`/api/spotify/${action}`, {
        method: "GET",
        cache: "no-store",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.error) {
        pushLog(`MEDIA · ${action.toUpperCase()} FAIL`);
        if (data.error) applySpotifySnapshot({ error: data.error });
      } else {
        applySpotifySnapshot(data);
        pushLog(`MEDIA · ${action.toUpperCase()}`);
      }
    } catch (_) {
      pushLog(`MEDIA · ${action.toUpperCase()} FAIL`);
    } finally {
      mediaBusy = false;
      mediaPrev.disabled = false;
      mediaToggle.disabled = false;
      mediaNext.disabled = false;
    }
  }

  async function fetchSpotify() {
    try {
      const res = await fetch("/api/spotify/now", { cache: "no-store" });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
      applySpotifySnapshot(data);
      if (data.active && data.title) {
        pushLog(`MEDIA · ${String(data.title).slice(0, 28)}`);
      }
    } catch (_) {
      applySpotifySnapshot({ error: "UPLINK FAILED" });
      pushLog("MEDIA · UPLINK FAILED");
    }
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

  if (modeToggle) {
    modeToggle.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (!wsSend({ type: "cycle_mode" })) {
        pushLog("MODE · WS OFFLINE");
      }
    });
  }

  if (chatComposer) {
    chatComposer.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const text = (chatInput && chatInput.value) || "";
      if (!text.trim()) return;
      if (!wsSend({ type: "user_text", text })) {
        pushLog("TX · WS OFFLINE");
        return;
      }
      chatInput.value = "";
      if (!expanded) setExpanded(true);
      // Optimistic busy until host acks / state changes.
      inputBusy = true;
      syncComposer();
    });
  }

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

  mediaPrev.addEventListener("click", () => spotifyAction("previous"));
  mediaNext.addEventListener("click", () => spotifyAction("next"));
  mediaToggle.addEventListener("click", () => {
    const playing = spotifySnap && spotifySnap.is_playing;
    spotifyAction(playing ? "pause" : "resume");
  });

  setState("idle");
  setExpanded(false);
  syncComposer();
  pushLog("HUD ONLINE");
  connect();
  fetchWeather();
  fetchSpotify();
  tickClock();
  updateCoords();
  setInterval(tickClock, 40);
  setInterval(updateCoords, 1500);
  setInterval(fetchWeather, WEATHER_REFRESH_MS);
  setInterval(paintSpotifyProgress, 250);
  drawWave();
})();
