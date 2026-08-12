#!/usr/bin/env bash
set -euo pipefail

# Ubuntu Plucky usa el Python del sistema. No forzamos python3.12.
sudo apt update || true
sudo apt install -y python3 python3-venv python3-pip libportaudio2 portaudio19-dev libsndfile1 ffmpeg

PYTHON="$(command -v python3)"
echo "[install] Usando: $($PYTHON --version)"

# Si existe un entorno roto/incompatible, lo recreamos con el Python del sistema.
if [[ -d .venv ]]; then
  VENV_PY="$(.venv/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
  SYS_PY="$($PYTHON -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  if [[ "$VENV_PY" != "$SYS_PY" ]]; then
    echo "[install] .venv usa Python $VENV_PY; recreando con Python $SYS_PY..."
    rm -rf .venv
  fi
fi

if [[ ! -d .venv ]]; then
  "$PYTHON" -m venv .venv
fi

source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt

python - <<'PY'
import os
import sys
import openwakeword
from openwakeword.model import Model

print('[ok] Python:', sys.version.split()[0])
print('[ok] openWakeWord importado desde:', openwakeword.__file__)
models = getattr(openwakeword, 'models', {})
jarvis = models.get('hey_jarvis', {}) if isinstance(models, dict) else {}
path = jarvis.get('model_path') if isinstance(jarvis, dict) else None
if not path or not os.path.exists(path):
    raise SystemExit('[error] No encontré el modelo preentrenado hey_jarvis dentro de openWakeWord.')
print('[ok] Modelo hey_jarvis:', path)
# Smoke test de construcción con la API 0.4.x
Model(wakeword_model_paths=[path])
print('[ok] Wake-word model cargó correctamente.')
PY

cat <<'TXT'

Listo.

  source .venv/bin/activate
  python voice_unlock.py --once --dry-run

Decí "Hey Jarvis", esperá que detecte el wake word y después:
  "unlock my computer"

Para escuchar continuamente sin ejecutar acciones:
  python voice_unlock.py --loop --dry-run
TXT
