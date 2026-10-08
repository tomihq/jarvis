---
name: Setup progress ETA
overview: Matriz clara core/chat/voice (Chat no instala Voice), progreso real con ETA y un solo paquete actual, más cancelación forzada.
todos:
  - id: capability-matrix
    content: Split core vs voice deps; Chat=core+chat, Voice=core+voice, Both=all; pin CPU torch in core
    status: completed
  - id: matrix-tests
    content: Tests for which phases/requirements each choice installs
    status: completed
  - id: pip-plan-progress
    content: "deps.py: dry-run plan + parse install → progress/ETA/current (no package log spam)"
    status: completed
  - id: events-eta
    content: Extend progress event with eta_seconds (Python + Go + test)
    status: completed
  - id: tui-progress-cancel
    content: "progress.go: bar+ETA+one current; stall; hard cancel; fix forwarder"
    status: completed
  - id: worker-cancel
    content: "worker.go: reliable process-group kill on cancel"
    status: completed
isProject: false
---

# Setup: matriz core/chat/voice + progreso real

## Problema
1. Elegís **Chat** y ves `nvidia_*` / torch: parece Voice, pero el wizard de Go ya no llama `voice` — el peso viene de [`requirements/base.txt`](requirements/base.txt) (`sentence-transformers` → torch CUDA).
2. La barra es fake y hay spam de paquetes; no hay ETA ni un “current” claro.
3. Ctrl+C a veces no libera la TUI.

## Matriz de instalación (contrato)

| Choice | Instala |
|--------|---------|
| Chat | core + chat |
| Voice | core + voice |
| Voice + Chat | core + chat + voice |

- **core**: venv + deps compartidas (sin stack de audio / sin wheels NVIDIA de Voice).
- **chat**: hoy solo marca capability ([`chat.py`](jarvis_cli/setup/chat.py)); sin pip extra.
- **voice**: PortAudio + [`requirements/voice.txt`](requirements/voice.txt) + enroll.

```mermaid
flowchart TD
  pick[User choice] --> core[Install core]
  core --> branch{choice}
  branch -->|chat| chatOnly[Configure chat]
  branch -->|voice| voiceOnly[Install voice]
  branch -->|voice+chat| voiceThen[Install voice]
  voiceThen --> chatAfter[Configure chat]
```

## 1. Separar core de voice — requirements + wizard

**Causa real del “Chat baja nvidia”:** `sentence-transformers` en base tira torch CUDA. Eso no es Voice, pero se siente igual.

Cambios:

- Renombrar concepto **base → core** en UI/labels y fase (`Installing core` / phase id `core`). Mantener alias CLI `base` → mismo worker si hace falta para no romper scripts, o renombrar a `core` en Go + Python a la vez.
- [`requirements/base.txt`](requirements/base.txt) → `requirements/core.txt` (o dejar archivo y documentar; preferir `core.txt` + update paths en [`deps.py`](jarvis_cli/setup/deps.py)).
- En **core**, pin de **torch CPU** antes de `sentence-transformers` (index CPU de PyTorch) para que Chat no baje `nvidia_*`. El intent router ([`agents/intent_router.py`](agents/intent_router.py)) sigue funcionando.
- [`requirements/voice.txt`](requirements/voice.txt) sigue siendo el único lugar de audio + CUDA (`nvidia-cublas`, `faster-whisper`, `speechbrain`, etc.). Si Voice necesita torch CUDA, el install de voice puede upgradear torch después de core.
- Wizard en [`main.go`](clients/jarvis-setup/main.go): mismo switch, pero fase core con label claro; **nunca** `RunSetupPhase(..., "voice")` en choice `chat`.

## 2. Tests de la matriz (obligatorio)

Nuevos tests (Python, mock de pip / spy de `install_*`):

- Choice `chat` → llama `install_core_deps` (o base), llama ChatSetup, **no** llama `install_voice_deps` / no lee `voice.txt`.
- Choice `voice` → core + voice, **no** ChatSetup (o chat capability no enabled salvo que el producto lo requiera; hoy Voice-only no corre chat — mantener eso).
- Choice `voice+chat` → core + voice + chat.
- Assert estático: `voice.txt` packages (`sounddevice`, `faster-whisper`, `openwakeword`, `speechbrain`, `piper-tts`, `webrtcvad`, `nvidia-cublas`) **no** aparecen en `core.txt`.
- Assert: core declara torch vía índice CPU (o equivalente) para no resolver CUDA por defecto.

Para el wiring Go, test o smoke mínimo que el switch no invoque voice en path chat (si no hay tests Go de main, cubrir desde Python el contrato de phases + un test de documentación del switch; preferir test Go del routing si es fácil extraer la función de orquestación).

## 3. Progreso real + un solo paquete — [`deps.py`](jarvis_cli/setup/deps.py)

1. **Resolve**: `pip install --dry-run --report - -r <req>`.
2. **Install**: `pip install --progress-bar on -r <req>`; parsear, no dumpear bars.
3. Current = una línea (`Downloading X` / `Installing X`), se reemplaza.
4. `progress`: `value` (bytes o count), `message` (current), `eta_seconds`.
5. Sin `log` info por paquete; solo errores.

## 4. Eventos + TUI + cancel

- `eta_seconds` en [`events.py`](jarvis_cli/setup/events.py) + [`runner/events.go`](clients/jarvis-setup/runner/events.go).
- TUI: barra real, ETA, un current, stall ~15s, footer `esc cancel · Ctrl+C twice force quit`.
- Cancel duro + forwarder siempre manda `workerDoneMsg`; kill process group en [`worker.go`](clients/jarvis-setup/runner/worker.go).

## 5. Verificación manual

- `make setup` → Chat: no phases voice; no download `nvidia_*` de voice/CUDA.
- Voice o Voice+Chat: aparece phase voice; barra + ETA + un paquete; 2× Ctrl+C sale.
