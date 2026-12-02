PYTHON := .venv/bin/python
PIP := .venv/bin/pip
APP := jarvis.py
PIDFILE := .jarvis.pid
LOGFILE := jarvis.log

SETUP_MARKER := .setup-complete

# Repo root on PYTHONPATH so `python -c "from config import …"` works from make.
export PYTHONPATH := $(CURDIR)$(if $(PYTHONPATH),:$(PYTHONPATH),)

# JARVIS_PROFILE selects isolated data under
# ~/.local/share/jarvis-assistant/profiles/<id>/
# Default profile id: default
# Example: JARVIS_PROFILE=alice make start
# Onboard: python -m jarvis_cli onboard --non-interactive --name …
JARVIS_PROFILE ?= default
export JARVIS_PROFILE

# Resolve voice paths from the active profile (honors JARVIS_PROFILE /
# JARVIS_DATA_ROOT). Falls back to the conventional default layout.
VOICE_DIR := $(shell JARVIS_PROFILE="$(JARVIS_PROFILE)" $(PYTHON) -c "from config import VOICE_DIR; print(VOICE_DIR)" 2>/dev/null || echo "$(HOME)/.local/share/jarvis-assistant/profiles/$(JARVIS_PROFILE)/voice")
VOICE_PROFILE := $(VOICE_DIR)/profile.json
VOICE_EMBEDDINGS := $(VOICE_DIR)/embeddings.npy

CALENDAR_CREDENTIALS := $(shell JARVIS_PROFILE="$(JARVIS_PROFILE)" $(PYTHON) -c "from config import GOOGLE_CREDENTIALS; print(GOOGLE_CREDENTIALS)" 2>/dev/null || echo "$(HOME)/.config/jarvis-assistant/profiles/$(JARVIS_PROFILE)/google-credentials.json")
CALENDAR_TOKEN := $(shell JARVIS_PROFILE="$(JARVIS_PROFILE)" $(PYTHON) -c "from config import GOOGLE_CALENDAR_TOKEN; print(GOOGLE_CALENDAR_TOKEN)" 2>/dev/null || echo "$(HOME)/.config/jarvis-assistant/profiles/$(JARVIS_PROFILE)/google-calendar-token.json")
SPOTIFY_CREDENTIALS := $(shell JARVIS_PROFILE="$(JARVIS_PROFILE)" $(PYTHON) -c "from config import SPOTIFY_CREDENTIALS; print(SPOTIFY_CREDENTIALS)" 2>/dev/null || echo "$(HOME)/.config/jarvis-assistant/profiles/$(JARVIS_PROFILE)/spotify-credentials.json")
SPOTIFY_TOKEN := $(shell JARVIS_PROFILE="$(JARVIS_PROFILE)" $(PYTHON) -c "from config import SPOTIFY_TOKEN_CACHE; print(SPOTIFY_TOKEN_CACHE)" 2>/dev/null || echo "$(HOME)/.config/jarvis-assistant/profiles/$(JARVIS_PROFILE)/.spotify-token-cache")
TV_CONFIG := $(shell JARVIS_PROFILE="$(JARVIS_PROFILE)" $(PYTHON) -c "from config import TV_CONFIG; print(TV_CONFIG)" 2>/dev/null || echo "$(HOME)/.config/jarvis-assistant/profiles/$(JARVIS_PROFILE)/tv.json")
TV_CERT := $(shell JARVIS_PROFILE="$(JARVIS_PROFILE)" $(PYTHON) -c "from config import TV_CERT; print(TV_CERT)" 2>/dev/null || echo "$(HOME)/.config/jarvis-assistant/profiles/$(JARVIS_PROFILE)/tv-cert.pem")

NVIDIA_LIBS := $(shell $(PYTHON) -c "import os, nvidia.cublas.lib, nvidia.cudnn.lib; print(os.path.dirname(nvidia.cublas.lib.__file__) + ':' + os.path.dirname(nvidia.cudnn.lib.__file__))" 2>/dev/null)

export LD_LIBRARY_PATH := $(NVIDIA_LIBS):$(LD_LIBRARY_PATH)

UI_URL := http://127.0.0.1:8765
CORE_READY_URL := $(UI_URL)/api/ready
# Voice model load can take a while on cold start.
CORE_READY_TIMEOUT ?= 120

.PHONY: setup jarvis-build bundle config system-deps install install-voice check-setup check-voice-if-enabled voice voice-status voice-reset check-voice calendar-auth calendar-status spotify-auth spotify-status tv-pair tv-status start wait-core stop restart status logs run ui chat chat-go chat-go-build clean test test-changed test-all test-memory test-tasks test-computer test-agents test-session test-integrations test-system test-audio test-profiles test-stress smoke-phase-0 smoke-phase-1 smoke-phase-2 smoke-phase-3 smoke-phase-4


# ─────────────────────────────────────────────
# Setup
# ─────────────────────────────────────────────

# Product CLI (Bubble Tea) — setup wizard + jarvis config.
jarvis-build:
ifeq ($(wildcard .jarvis-bundle),)
	@mkdir -p bin
	cd clients/jarvis-setup && GOTOOLCHAIN=local go build -o ../../bin/jarvis .
else
	@test -x bin/jarvis
endif

bundle:
	bash scripts/build_linux_bundle.sh

setup: jarvis-build
	@./bin/jarvis setup

config: jarvis-build check-setup
	@./bin/jarvis config

# PortAudio — Voice only (also invoked by VoiceSetup).
system-deps:
	@echo "🐧 Installing PortAudio (voice)..."
	@sudo apt-get update
	@sudo apt-get install -y \
		libportaudio2 \
		portaudio19-dev
	@echo "✓ PortAudio installed"

check-setup:
	@if [ ! -f "$(SETUP_MARKER)" ] || [ ! -x "$(PYTHON)" ]; then \
		echo ""; \
		echo "🤖 Jarvis todavía no está instalado."; \
		echo ""; \
		echo "   Primero ejecutá:"; \
		echo ""; \
		echo "       make setup"; \
		echo ""; \
		exit 1; \
	fi


install: check-setup
	@echo "📦 Installing base dependencies..."
	@$(PIP) install -r requirements/base.txt
	@echo "✓ Base dependencies installed"
	@echo "  Voice stack: jarvis config voice  (or: make install-voice)"

install-voice: check-setup
	@echo "📦 Installing voice dependencies..."
	@$(MAKE) system-deps
	@$(PIP) install -r requirements/voice.txt
	@touch .voice-deps-complete
	@echo "✓ Voice dependencies installed"


# ─────────────────────────────────────────────
# Voice identity
# ─────────────────────────────────────────────

voice: check-setup jarvis-build
	@./bin/jarvis config voice


check-voice: check-setup
	@if [ ! -f "$(VOICE_PROFILE)" ] || [ ! -f "$(VOICE_EMBEDDINGS)" ]; then \
		echo ""; \
		echo "🤖 Jarvis: No sé quién sos todavía."; \
		echo "   Primero configurá tu voz ejecutando:"; \
		echo ""; \
		echo "       make voice"; \
		echo "       # or: jarvis config voice"; \
		echo ""; \
		exit 1; \
	fi

# Require voice enrollment only when voice capability is enabled.
check-voice-if-enabled: check-setup
	@if $(PYTHON) -c "from jarvis_cli.setup.capabilities import voice_enabled; raise SystemExit(0 if voice_enabled() else 1)"; then \
		$(MAKE) check-voice; \
	fi


voice-status: check-setup
	@if [ -f "$(VOICE_PROFILE)" ] && [ -f "$(VOICE_EMBEDDINGS)" ]; then \
		echo "✓ Perfil de voz configurado"; \
		echo "  $(VOICE_PROFILE)"; \
	else \
		echo "○ Perfil de voz no configurado"; \
		echo "  Ejecutá: make voice"; \
	fi


voice-reset: check-setup
	@echo "🗑️  Eliminando perfil de voz..."
	@rm -rf "$(VOICE_DIR)"
	@echo "✓ Perfil eliminado"
	@echo "  Ejecutá 'make voice' para volver a configurarlo."


# ─────────────────────────────────────────────
# Google Calendar
# ─────────────────────────────────────────────

calendar-auth: check-setup
	@echo "📅 Conectando Google Calendar..."
	@$(PYTHON) $(APP) --calendar-auth


calendar-status: check-setup
	@if [ -f "$(CALENDAR_TOKEN)" ]; then \
		echo "✓ Google Calendar conectado"; \
		echo "  $(CALENDAR_TOKEN)"; \
	elif [ -f "$(CALENDAR_CREDENTIALS)" ]; then \
		echo "○ Credenciales encontradas, falta autorizar"; \
		echo "  Ejecutá: make calendar-auth"; \
	else \
		echo "○ Google Calendar no configurado"; \
		echo "  1. Creá credenciales OAuth en Google Cloud Console"; \
		echo "  2. Guardalas en: $(CALENDAR_CREDENTIALS)"; \
		echo "  3. Ejecutá: make calendar-auth"; \
	fi


spotify-auth: check-setup
	@echo "🎵 Conectando Spotify..."
	@echo "  Si no tenés credenciales, te las va a pedir y después abre el browser."
	@$(PYTHON) $(APP) --spotify-auth


spotify-status: check-setup
	@if [ -f "$(SPOTIFY_TOKEN)" ]; then \
		echo "✓ Spotify conectado"; \
		echo "  $(SPOTIFY_TOKEN)"; \
	elif [ -f "$(SPOTIFY_CREDENTIALS)" ]; then \
		echo "○ Credenciales encontradas, falta autorizar"; \
		echo "  Ejecutá: make spotify-auth"; \
	else \
		echo "○ Spotify no configurado"; \
		echo "  1. Creá una app en https://developer.spotify.com/dashboard"; \
		echo "  2. Redirect URI: http://127.0.0.1:8080/callback"; \
		echo "  3. Guardá client_id/secret en: $(SPOTIFY_CREDENTIALS)"; \
		echo '     {"client_id":"...","client_secret":"..."}'; \
		echo "  4. Ejecutá: make spotify-auth"; \
		echo "  (Requiere Spotify Premium para controlar playback)"; \
	fi


tv-pair: check-setup
	@echo "📺 Emparejando Google TV..."
	@echo "  PC y tele en la misma LAN (Ethernet o Wi‑Fi da igual)."
	@$(PYTHON) $(APP) --tv-pair $(HOST)


tv-status: check-setup
	@$(PYTHON) -c "from tools.tv import print_status; print_status()"


# ─────────────────────────────────────────────
# Jarvis
# ─────────────────────────────────────────────

start: check-setup check-voice-if-enabled
	@if [ -f $(PIDFILE) ] && kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
		echo "🤖 Jarvis ya está corriendo (PID $$(cat $(PIDFILE)))"; \
	else \
		rm -f $(PIDFILE); \
		echo "🤖 Iniciando Jarvis..."; \
		nohup $(PYTHON) -u $(APP) --loop >> $(LOGFILE) 2>&1 & echo $$! > $(PIDFILE); \
		sleep 1; \
		if kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
			echo "✓ Proceso iniciado (PID $$(cat $(PIDFILE))) — esperando core…"; \
		else \
			echo "✗ Jarvis falló al iniciar. Mirá: make logs"; \
			rm -f $(PIDFILE); \
			exit 1; \
		fi \
	fi
	@$(MAKE) wait-core


# Block until GET /api/ready returns 200 (core past startup init).
wait-core: check-setup
	@echo "⏳ Esperando que el core esté listo…"
	@$(PYTHON) scripts/wait_core.py \
		--url "$(CORE_READY_URL)" \
		--timeout $(CORE_READY_TIMEOUT) \
		--pidfile "$(PIDFILE)" \
		--profile "$(JARVIS_PROFILE)"
	@echo "✓ Core listo  UI: $(UI_URL)  →  make ui"


run: check-setup check-voice-if-enabled
	$(PYTHON) -u $(APP) --loop


ui:
	@echo "🪟 Abriendo interfaz Jarvis ($(UI_URL))..."
	@echo "   Requiere Jarvis corriendo (make start / make run)."
	@if command -v google-chrome >/dev/null 2>&1; then \
		google-chrome --app=$(UI_URL) >/dev/null 2>&1 & \
	elif command -v chromium-browser >/dev/null 2>&1; then \
		chromium-browser --app=$(UI_URL) >/dev/null 2>&1 & \
	elif command -v chromium >/dev/null 2>&1; then \
		chromium --app=$(UI_URL) >/dev/null 2>&1 & \
	elif command -v xdg-open >/dev/null 2>&1; then \
		xdg-open $(UI_URL) >/dev/null 2>&1 & \
	else \
		echo "No encontré un browser. Abrí manualmente: $(UI_URL)"; \
		exit 1; \
	fi


# Go TUI → same daemon core as voice (Python is brain only).
# Always bring the core up and wait until /api/ready — chat is useless without it.
chat-go-build:
ifeq ($(wildcard .jarvis-bundle),)
	@mkdir -p bin
	cd clients/jarvis-chat && go build -o ../../bin/jarvis-chat .
else
	@test -x bin/jarvis-chat
endif

chat-go chat: chat-go-build start
	@echo "→ bin/jarvis-chat"
	@echo "  Same Agent/InputChannel as mic. One turn at a time."
	./bin/jarvis-chat


stop: check-setup
	@if [ -f $(PIDFILE) ]; then \
		PID=$$(cat $(PIDFILE)); \
		if kill -0 $$PID 2>/dev/null; then \
			echo "🛑 Deteniendo Jarvis (PID $$PID)..."; \
			kill $$PID; \
		else \
			echo "Jarvis no estaba corriendo."; \
		fi; \
		rm -f $(PIDFILE); \
	else \
		echo "Jarvis no está corriendo."; \
	fi


restart: check-setup stop
	@sleep 1
	@$(MAKE) start


status: check-setup
	@if [ -f $(PIDFILE) ] && kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
		echo "✓ Jarvis corriendo (PID $$(cat $(PIDFILE)))"; \
	else \
		echo "○ Jarvis detenido"; \
	fi


logs: check-setup
	@touch $(LOGFILE)
	@tail -f $(LOGFILE)


# ─────────────────────────────────────────────
# Tests / smoke
# ─────────────────────────────────────────────

# Daily: only domains touched by the current git diff (see scripts/test_domains.py).
test test-changed: check-setup
	$(PYTHON) scripts/test_domains.py run

# Full suite including stress (pre-merge / cross-cutting changes).
test-all: check-setup
	$(PYTHON) scripts/test_domains.py all

test-memory test-tasks test-computer test-agents test-session \
test-integrations test-system test-audio test-profiles test-stress: check-setup
	$(PYTHON) scripts/test_domains.py run $(subst test-,,$@)

# Phase 0: two isolated profiles under a temp data root (does not touch
# your real ~/.local/share/jarvis-assistant).
smoke-phase-0: check-setup
	@set -e; \
	tmpdir=$$(mktemp -d); \
	export JARVIS_DATA_ROOT="$$tmpdir/data"; \
	export JARVIS_CONFIG_ROOT="$$tmpdir/config"; \
	echo "smoke-phase-0 using $$tmpdir"; \
	JARVIS_PROFILE=alice $(PYTHON) -m jarvis_cli onboard --non-interactive \
		--name Alice --city "Buenos Aires" --timezone America/Argentina/Buenos_Aires; \
	JARVIS_PROFILE=bob $(PYTHON) -m jarvis_cli onboard --non-interactive \
		--name Bob --city Madrid --timezone Europe/Madrid; \
	alice_cfg=$$(JARVIS_PROFILE=alice $(PYTHON) -m jarvis_cli print-config); \
	bob_cfg=$$(JARVIS_PROFILE=bob $(PYTHON) -m jarvis_cli print-config); \
	echo "$$alice_cfg" | grep -q '"user_name": "Alice"'; \
	echo "$$bob_cfg" | grep -q '"user_name": "Bob"'; \
	alice_dir=$$(echo "$$alice_cfg" | $(PYTHON) -c "import sys,json; print(json.load(sys.stdin)['paths']['DATA_DIR'])"); \
	bob_dir=$$(echo "$$bob_cfg" | $(PYTHON) -c "import sys,json; print(json.load(sys.stdin)['paths']['DATA_DIR'])"); \
	test "$$alice_dir" != "$$bob_dir"; \
	echo "$$alice_dir" | grep -q '/profiles/alice'; \
	echo "$$bob_dir" | grep -q '/profiles/bob'; \
	echo "✓ smoke-phase-0 OK (Alice/Bob isolated)"

# Phase 1: delivery ledger + orphan confirm (tmp data root, no voice).
smoke-phase-1: check-setup
	@$(PYTHON) scripts/smoke_phase_1.py

# Phase 2: USER/MEMORY scopes + session_search FTS (tmp profile, no voice).
smoke-phase-2: check-setup
	@$(PYTHON) scripts/smoke_phase_2.py

# Phase 3: web_search citations + knowledge honesty + LLMClient (no skills).
smoke-phase-3: check-setup
	@$(PYTHON) scripts/smoke_phase_3.py

# Phase 4: ModelRouter + ask_specialist/run_job + plans (tmp profile, no voice).
smoke-phase-4: check-setup
	@$(PYTHON) scripts/smoke_phase_4.py


# ─────────────────────────────────────────────
# Cleanup
# ─────────────────────────────────────────────

clean:
	@echo "🧹 Eliminando entorno virtual..."
	@rm -rf .venv
	@rm -f $(SETUP_MARKER)
	@rm -f .voice-deps-complete
	@rm -f $(PIDFILE)
	@echo "✓ Entorno eliminado"
