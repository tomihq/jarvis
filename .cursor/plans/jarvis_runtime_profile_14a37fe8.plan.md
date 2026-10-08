---
name: Jarvis Runtime Profile
overview: "Runtime separado de capabilities: make jarvis = arranque según enabled; make chat/voice = override temporal. Tres estados (installed/enabled/active). Switch Chat↔Voice en el mismo proceso sin tocar config.json."
todos:
  - id: runtime-profile
    content: Add RuntimeProfile + resolve_runtime (jarvis/chat/voice) with resolution tests from enabled caps
    status: pending
  - id: runtime-init
    content: Wire --runtime into jarvis.py; init only active channels; gate TTS; no-init Voice tests
    status: pending
  - id: runtime-manager
    content: Implement RuntimeManager.current/switch_to with atomic prepare-then-swap
    status: pending
  - id: runtime-switch-tests
    content: Tests for Chat↔Voice transitions, rollback, config.json untouched
    status: pending
  - id: runtime-ui
    content: Hook HUD set_mode/cycle_mode and /mode chat alias through RuntimeManager
    status: pending
  - id: runtime-make-docs
    content: Add make jarvis; remap make chat/voice; alias make start; voice-setup; update docs
    status: pending
isProject: false
---

# Runtime dinámico de Jarvis

## Estado actual (baseline)

- **Capabilities** en [`jarvis_cli/setup/capabilities.py`](jarvis_cli/setup/capabilities.py) (`installed` / `enabled`).
- El daemon [`jarvis.py`](jarvis.py) usa `voice_enabled()` como gate de init (~L677–696).
- [`InputChannel`](features/session/input_channel.py) tiene modos `voice|text|both`; HUD y `/mode` solo cambian el canal, **sin** init/teardown de Voice.
- Make hoy: `start` = daemon; `chat` = TUI Go; `voice` = enrollment.

## Tres estados (regla de oro)

```text
INSTALLED  ¿Existe?                         → capability.installed
ENABLED    ¿Forma parte del comportamiento  → capability.enabled
           normal de Jarvis?
ACTIVE     ¿Está funcionando en este        → RuntimeProfile / RuntimeManager
           runtime?
```

Ejemplo válido tras `make chat` con Voice instalado y enabled:

```text
Voice: installed=true, enabled=true, active=false
```

`make jarvis` al día siguiente vuelve a activar lo **enabled** (no lo meramente installed).

## UX de arranque

| Comando | Significado |
|---------|-------------|
| `make jarvis` | Arranque **normal**: Runtime inicial derivado de capabilities **enabled** |
| `make chat` | Override temporal: forzar Chat en esta ejecución |
| `make voice` | Override temporal: forzar Voice en esta ejecución |
| `jarvis config` | Cambiar configuración persistente (installed/enabled) |

`make start` queda como **alias** de `make jarvis` (compatibilidad con docs/hábitos actuales).

Enrollment se mueve a `make voice-setup` → `./bin/jarvis config voice`.  
TUI Go permanece en `make chat-go`.

### Qué significa “normal” (`make jarvis`)

Derivado **solo de `enabled`**, nunca de “todo lo instalado”:

| chat.enabled | voice.enabled | Runtime inicial |
|--------------|---------------|-----------------|
| true | true | `RuntimeProfile(chat=True, voice=True)` |
| true | false | `RuntimeProfile(chat=True, voice=False)` |
| false | true | `RuntimeProfile(chat=False, voice=True)` |
| false | false | error limpio (nada habilitado) |

`make chat` / `make voice` **no** escriben `config.json`; solo fijan el Runtime de esta ejecución.

```mermaid
flowchart TD
  startChoice["¿Cómo arrancar?"]
  startChoice --> makeJarvis["make jarvis"]
  startChoice --> makeOverride["make chat / make voice"]
  makeJarvis --> enabledCaps["capabilities.enabled"]
  makeOverride --> forceProfile["override temporal"]
  enabledCaps --> resolve["resolve_runtime"]
  forceProfile --> resolve
  resolve --> profile["RuntimeProfile inicial"]
  profile --> running["Jarvis ejecutándose"]
  running --> switch["switch Chat ↔ Voice"]
  switch --> running
```

## Decisiones concretas

1. **Runtime ≠ Capability ≠ InputChannel**  
   - Capability = installed/enabled en `config.json`.  
   - `RuntimeProfile` = qué canales están **active** ahora.  
   - `InputChannel` = mutex por turno; el RuntimeManager lo sincroniza.

2. **`make jarvis` no significa “todo lo instalado”**  
   Solo lo **enabled**. Calendar/Telegram/etc. no entran en RuntimeProfile.

3. **Runtime sigue siendo necesario**  
   `make jarvis|chat|voice` solo eligen el perfil **inicial**; luego `switch_to` cambia active sin reiniciar ni persistir.

4. **UI de switch**  
   Reutilizar `/mode` + HUD. Aliases: `chat` ≡ `text`.  
   `voice` / `chat|text` → `RuntimeManager.switch_to`.  
   `both`: permitido solo si Voice ya está active (p.ej. tras `make jarvis` con ambos enabled); desde chat-only, rechazar (no install dinámico).

## Diseño de código

### Nuevo módulo [`features/session/runtime.py`](features/session/runtime.py)

```python
@dataclass(frozen=True)
class RuntimeProfile:
    chat: bool
    voice: bool  # ambos True es válido (make jarvis con ambos enabled)

RequestedRuntime = Literal["jarvis", "chat", "voice"]  # jarvis = normal/configurado

def voice_runtime_available(caps) -> bool: ...
# installed+enabled + artifacts de enrollment (para poder activar Voice)

def resolve_runtime(requested: RequestedRuntime, caps) -> RuntimeProfile: ...

class RuntimeManager:
    def current(self) -> RuntimeProfile: ...
    def switch_to(self, name: Literal["chat", "voice"]) -> RuntimeProfile: ...
    # NO escribe config.json
```

**Resolución**

| requested | resultado |
|-----------|-----------|
| `chat` | `(True, False)` siempre (override; Voice enabled no importa) |
| `voice` | `(False, True)` si Voice disponible; else `RuntimeUnavailableError` |
| `jarvis` | según tabla enabled arriba; Voice solo si `voice_runtime_available` |

**Atomicidad:** `switch_to("voice")` prepara recursos en locals → swap solo si OK; si falla, el canal active anterior permanece. Guard si `channel.busy`.

### Init en [`jarvis.py`](jarvis.py)

- `--runtime {jarvis,chat,voice}` (default `jarvis`).
- Reemplazar gate `voice_enabled()` por `RuntimeProfile` resuelto una vez al start.
- Init Voice **solo** si `profile.voice`; sync `InputChannel` (`text` / `voice` / `both`).
- Main loop lee handles del RuntimeManager cada iteración.
- TTS/Piper: no cargar si `profile.voice is False`.

### Wire UI

- [`features/ui/server.py`](features/ui/server.py): `set_mode` / `cycle_mode` → RuntimeManager.
- Go TUI: `/mode chat` alias en [`builtins.go`](clients/jarvis-chat/addons/builtins.go).
- `jarvis-chat` al conectar: no forzar `both` a ciegas; respetar runtime actual del host (o `set_mode` solo si el host ya tiene Voice active).

### Make ([`makefile`](makefile))

```make
jarvis start: check-setup
	# background daemon + --runtime jarvis
	# check-voice-if-enabled solo si voice.enabled (igual espíritu actual)

chat: check-setup
	$(PYTHON) -u $(APP) --loop --runtime chat

voice: check-setup
	$(PYTHON) -u $(APP) --loop --runtime voice

voice-setup: check-setup jarvis-build
	@./bin/jarvis config voice

chat-go: ...  # TUI sin cambios de semántica
```

Lógica de runtime solo en Python; Make = thin wrappers.

## Tests

Nuevo [`tests/session/test_runtime.py`](tests/session/test_runtime.py); fixture estilo `profile_env`; **sin bootear `run()`** completo.

1. Resolve `jarvis` / `chat` / `voice` desde enabled (installed solo no activa).
2. Voice enabled + `make chat` → Voice no se inicializa.
3. Spies: runtime chat no instancia mic/wake/Whisper/verifier/TTS/audio backend.
4. Switch Chat→Voice, Voice→Chat, round-trip; fail → rollback; `config.json` intacto.
5. Tras override, un “restart” con `jarvis` vuelve a derivar de enabled.

## Commits

1. RuntimeProfile + resolve_runtime + tests  
2. Init runtime-aware + no-init Voice  
3. RuntimeManager  
4. Transiciones atómicas + rollback  
5. UI `/mode` + HUD  
6. Make (`jarvis`/`start`/`chat`/`voice`/`voice-setup`)  
7. Docs mínimas (README, jarvis-chat README, TECHNICAL donde ya documentan make)

## Fuera de alcance

Install dinámico de Voice; `both` como comando CLI (`--runtime both`); event bus nuevo; refactor Agent/Memory/Tools; persistir runtime; sync multi-device; “prendé todo lo installed”.
