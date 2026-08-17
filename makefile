PYTHON := .venv/bin/python
PIP := .venv/bin/pip
APP := jarvis.py
PIDFILE := .jarvis.pid
LOGFILE := jarvis.log

VOICE_FILE := $(HOME)/.local/share/jarvis-assistant/reference.wav

.PHONY: setup install voice check-voice start stop restart status logs run clean


# ─────────────────────────────────────────────
# Setup
# ─────────────────────────────────────────────

setup:
	@echo "🐍 Creando entorno virtual..."
	@python3 -m venv .venv
	@echo "📦 Instalando dependencias..."
	@$(PIP) install --upgrade pip
	@$(PIP) install -r requirements.txt
	@echo ""
	@echo "✓ Entorno listo"
	@echo ""
	@echo "🎙️  Ahora Jarvis necesita conocerte."
	@echo "   Ejecutá: make voice"


install:
	@$(PIP) install -r requirements.txt


# ─────────────────────────────────────────────
# Voice identity
# ─────────────────────────────────────────────

voice:
	@echo "🎙️  Configurando identidad de voz..."
	@echo ""
	@$(PYTHON) $(APP) --enroll
	@echo ""
	@echo "✓ Voz configurada."


check-voice:
	@if [ ! -f "$(VOICE_FILE)" ]; then \
		echo ""; \
		echo "🤖 Jarvis: No sé quién sos todavía."; \
		echo "   Primero necesito aprender tu voz."; \
		echo ""; \
		echo "   Ejecutá:"; \
		echo ""; \
		echo "       make voice"; \
		echo ""; \
		exit 1; \
	fi


# ─────────────────────────────────────────────
# Jarvis
# ─────────────────────────────────────────────

start: check-voice
	@if [ -f $(PIDFILE) ] && kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
		echo "🤖 Jarvis ya está corriendo (PID $$(cat $(PIDFILE)))"; \
	else \
		rm -f $(PIDFILE); \
		echo "🤖 Iniciando Jarvis..."; \
		nohup $(PYTHON) -u $(APP) --loop >> $(LOGFILE) 2>&1 & echo $$! > $(PIDFILE); \
		sleep 1; \
		if kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
			echo "✓ Jarvis iniciado (PID $$(cat $(PIDFILE)))"; \
		else \
			echo "✗ Jarvis falló al iniciar. Mirá: make logs"; \
			rm -f $(PIDFILE); \
			exit 1; \
		fi \
	fi


run: check-voice
	$(PYTHON) -u $(APP) --loop


stop:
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


restart: stop
	@sleep 1
	@$(MAKE) start


status:
	@if [ -f $(PIDFILE) ] && kill -0 $$(cat $(PIDFILE)) 2>/dev/null; then \
		echo "✓ Jarvis corriendo (PID $$(cat $(PIDFILE)))"; \
	else \
		echo "○ Jarvis detenido"; \
	fi


logs:
	@touch $(LOGFILE)
	@tail -f $(LOGFILE)


clean:
	@echo "🧹 Eliminando entorno virtual..."
	@rm -rf .venv
	@echo "✓ Entorno eliminado"