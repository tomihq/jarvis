PYTHON := .venv/bin/python
PIP := .venv/bin/pip
APP := jarvis.py
PIDFILE := .jarvis.pid
LOGFILE := jarvis.log

SETUP_MARKER := .setup-complete

VOICE_DIR := $(HOME)/.local/share/jarvis-assistant/voice
VOICE_PROFILE := $(VOICE_DIR)/profile.json
VOICE_EMBEDDINGS := $(VOICE_DIR)/embeddings.npy

NVIDIA_LIBS := $(shell $(PYTHON) -c "import os, nvidia.cublas.lib, nvidia.cudnn.lib; print(os.path.dirname(nvidia.cublas.lib.__file__) + ':' + os.path.dirname(nvidia.cudnn.lib.__file__))" 2>/dev/null)

export LD_LIBRARY_PATH := $(NVIDIA_LIBS):$(LD_LIBRARY_PATH)

UI_URL := http://127.0.0.1:8765

.PHONY: setup system-deps install check-setup voice voice-status voice-reset check-voice calendar-auth calendar-status spotify-auth spotify-status tv-pair tv-status start stop restart status logs run ui clean


# ─────────────────────────────────────────────
# Setup
# ─────────────────────────────────────────────


system-deps:
	@echo "🐧 Instalando dependencias del sistema..."
	@sudo apt-get update
	@sudo apt-get install -y \
		libportaudio2 \
		portaudio19-dev
	@echo "✓ Dependencias del sistema instaladas"


setup: system-deps
	@echo "🐍 Creando entorno virtual..."
	@python3 -m venv .venv
	@echo "📦 Instalando dependencias de Python..."
	@$(PIP) install --upgrade pip
	@$(PIP) install -r requirements.txt
	@touch $(SETUP_MARKER)
	@echo ""
	@echo "✓ Entorno listo"
	@echo ""
	@echo "🎙️  Ahora Jarvis necesita conocerte."
	@echo "   Ejecutá: make voice"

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
	@echo "📦 Instalando dependencias..."
	@$(PIP) install -r requirements.txt
	@echo "✓ Dependencias instaladas"


# ─────────────────────────────────────────────
# Voice identity
# ─────────────────────────────────────────────

voice: check-setup
	@echo "🎙️  Iniciando configuración de voz..."
	@$(PYTHON) $(APP) --enroll


check-voice: check-setup
	@if [ ! -f "$(VOICE_PROFILE)" ] || [ ! -f "$(VOICE_EMBEDDINGS)" ]; then \
		echo ""; \
		echo "🤖 Jarvis: No sé quién sos todavía."; \
		echo "   Primero configurá tu voz ejecutando:"; \
		echo ""; \
		echo "       make voice"; \
		echo ""; \
		exit 1; \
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

CALENDAR_CREDENTIALS := $(HOME)/.config/jarvis-assistant/google-credentials.json
CALENDAR_TOKEN := $(HOME)/.config/jarvis-assistant/google-calendar-token.json
SPOTIFY_CREDENTIALS := $(HOME)/.config/jarvis-assistant/spotify-credentials.json
SPOTIFY_TOKEN := $(HOME)/.config/jarvis-assistant/.spotify-token-cache
TV_CONFIG := $(HOME)/.config/jarvis-assistant/tv.json
TV_CERT := $(HOME)/.config/jarvis-assistant/tv-cert.pem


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

start: check-setup check-voice
	@if [ -f $(PIDFILE) ] && kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
		echo "🤖 Jarvis ya está corriendo (PID $$(cat $(PIDFILE)))"; \
	else \
		rm -f $(PIDFILE); \
		echo "🤖 Iniciando Jarvis..."; \
		nohup $(PYTHON) -u $(APP) --loop >> $(LOGFILE) 2>&1 & echo $$! > $(PIDFILE); \
		sleep 1; \
		if kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
			echo "✓ Jarvis iniciado (PID $$(cat $(PIDFILE)))"; \
			echo "  UI: $(UI_URL)  →  make ui"; \
		else \
			echo "✗ Jarvis falló al iniciar. Mirá: make logs"; \
			rm -f $(PIDFILE); \
			exit 1; \
		fi \
	fi


run: check-setup check-voice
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
# Cleanup
# ─────────────────────────────────────────────

clean:
	@echo "🧹 Eliminando entorno virtual..."
	@rm -rf .venv
	@rm -f $(SETUP_MARKER)
	@rm -f $(PIDFILE)
	@echo "✓ Entorno eliminado"