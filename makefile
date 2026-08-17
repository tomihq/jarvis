PYTHON := .venv/bin/python
PIP := .venv/bin/pip
APP := jarvis.py
PIDFILE := .jarvis.pid
LOGFILE := jarvis.log

.PHONY: setup install start stop restart status logs run clean

start:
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

run:
	$(PYTHON) -u $(APP) --loop


setup:
	@echo "🐍 Creando entorno virtual..."
	@python3 -m venv .venv
	@echo "📦 Instalando dependencias..."
	@$(PIP) install --upgrade pip
	@$(PIP) install -r requirements.txt
	@echo "✓ Entorno listo"

install:
	@$(PIP) install -r requirements.txt

clean:
	@echo "🧹 Eliminando entorno virtual..."
	@rm -rf .venv
	@echo "✓ Entorno eliminado"