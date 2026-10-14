---
name: Daddy is Back Easter Egg
overview: "Easter egg: si Whisper suena a \"Daddy is back\" (similitud por embedding) y después hay un aplauso, disparar Shoot to Thrill en Spotify. Frase por coseno vs prototipo; aplauso por detector acústico post-turno; Spotify como hook stub en este PR."
todos:
  - id: phrase-matcher
    content: PhraseMatcher con prototipo embedding "daddy is back" + threshold coseno; reusar SentenceTransformer del IntentRouter
    status: pending
  - id: clap-detector
    content: features/audio/clap.py — listen_for_clap (onset RMS, burst corto, HF, anti-VAD speech)
    status: pending
  - id: easter-module
    content: features/easter_eggs/daddy_is_back.py — match + clap + trigger stub Spotify
    status: pending
  - id: wire-jarvis
    content: Fast path en process_one_command post-Whisper / pre-router; auth session; config threshold/timeout
    status: pending
  - id: soft-close-phrase
    content: Agregar "daddy is back" a COMPLETE_SHORT_COMMANDS para soft-gap snappy
    status: pending
  - id: tests
    content: Tests unitarios PhraseMatcher (mock encode) + clap sintético onset vs speech-like
    status: pending
  - id: docs
    content: Nota corta en TECHNICAL.md (easter egg + clap window); limitación Whisper/threshold en KNOWN_LIMITATIONS si hace falta
    status: pending
isProject: false
---

# Daddy is Back — frase (embedding) + aplauso

## Objetivo

Si el usuario dice algo que **suena** a *"Daddy is back"* y **después** aplaude, Jarvis dispara el easter egg (Spotify → *Shoot to Thrill*).

**Este plan implementa el trigger (frase + clap).** Spotify se asume conectado después: dejar un hook claro (`play_track` / stub) sin bloquear el detector.

## Principio

```text
Embedding similarity gates the phrase.
Acoustics gate the clap.
Neither goes through the agent.
```

## Flujo

```mermaid
flowchart TD
  whisper[Whisper transcript]
  match{PhraseMatcher score >= threshold?}
  auth{Session auth OK?}
  clap[listen_for_clap 1.5-2s]
  clapOk{clap detected?}
  trigger[trigger stub / Spotify hook]
  normal[Intent router / agent]

  whisper --> match
  match -->|no| normal
  match -->|yes| auth
  auth -->|fail| reject[reject voice]
  auth -->|ok| clap
  clap --> clapOk
  clapOk -->|yes| trigger
  clapOk -->|no| silent[return 0 sin agent]
```

Orden fijo UX: **frase → fin de turno → ventana de aplauso**. No mezclar clap durante el habla.

## Enfoque elegido

### 1. Frase por embedding (no aliases)

Reusar `sentence-transformers/all-MiniLM-L6-v2` ya cargado en [`IntentRouter`](agents/intent_router.py):

- Prototipo único: `"daddy is back"` → vector L2-normalizado al boot.
- Query: `encode(text)` del transcript Whisper.
- Score: `dot(q, prototype)` (cosine).
- Match si `score >= threshold` (arranque **0.82**; tunear con logs).

**No** lista de aliases en runtime. **No** meter el easter egg como intent del allowlist (evita margin/ambiguity del router y no es un comando del sistema).

Exponer el modelo del router (p.ej. `router.model` o factory compartida) para no cargar MiniLM dos veces.

```python
class PhraseMatcher:
    def __init__(self, model, phrase: str = "daddy is back", threshold: float = 0.82): ...
    def score(self, text: str) -> float: ...
    def matches(self, text: str) -> bool: ...
```

Logs: `[easter] phrase_score=0.xxx threshold=0.82 match=true/false`.

Si más adelante el miss rate de Whisper es alto, evolucionar a **matriz de ejemplos → centroid o max-sim** sin pasar a `if text in aliases`.

### 2. Aplauso post-turno

Nuevo [`features/audio/clap.py`](features/audio/clap.py):

`listen_for_clap(timeout_seconds=1.8, ...) -> bool`

Heurística por frames (~10–30 ms @ 16 kHz):

| Señal | Regla |
|--------|--------|
| Onset | RMS pico ≫ ruido reciente (ratio ~6–10×) |
| Duración | burst ~20–120 ms, no sostenido |
| Espectro | energía HF alta (centroid / banda >~2–4 kHz) |
| Anti-voz | si WebRTC VAD `is_speech` → no es clap |
| Decay | si no cae ~150 ms → descartar (golpe / ruido largo) |

Un aplauso basta. Timeout → `False`.

**Por qué separado del recorder:** en [`record_command_adaptive`](features/audio/recording.py) energía sin VAD speech cuenta como silencio; el turno cierra en soft/hard gap sin esperar el gesto. El clap necesita su propia ventana.

### 3. Módulo easter egg + hook Spotify

[`features/easter_eggs/daddy_is_back.py`](features/easter_eggs/daddy_is_back.py) (o equivalente):

- Orquesta `PhraseMatcher` + `listen_for_clap`.
- `trigger_daddy_is_back()` → por ahora log + llamar stub:

```python
# TODO(spotify): play Shoot to Thrill on active device
# spotify.start_playback(uris=["spotify:track:..."])
print("[easter] Daddy is back — trigger fired")
```

Spotify **fuera de scope de implementación completa** en este plan (API/device/URI). Solo el contrato del hook para cablear después en [`tools/spotify.py`](tools/spotify.py).

### 4. Wire en `process_one_command`

Después de transcript (+ goodbye), **antes** de greeting/router/agent:

1. Si `matcher.matches(text)`:
2. Auth: misma regla que el resto (si sesión no autenticada → `verify_current_speaker` sobre el wav de la frase).
3. `listen_for_clap(...)`.
4. Si clap → `trigger_...()`; sin TTS largo (el tema habla solo); `return 0`.
5. Si no clap → `return 0` **sin** mandar la frase al agent (evita que Qwen “converse” el easter egg).

Config en `default_config()`:

- `easter_daddy_enabled`: `True`
- `easter_daddy_threshold`: `0.82`
- `easter_clap_timeout_seconds`: `1.8`

Construir `PhraseMatcher` una vez en `main` (junto al router) y pasarlo a `process_one_command`.

### 5. Endpointing

Agregar `"daddy is back"` a `COMPLETE_SHORT_COMMANDS` en [`features/audio/endpointing.py`](features/audio/endpointing.py) para soft-close rápido cuando Whisper acierta el texto canónico.

Nota: si Whisper deforma la frase, soft-close puede no disparar; hard gap igual cierra y el matcher embedding puede matchear igual. Aceptable.

## Archivos

| Archivo | Cambio |
|---------|--------|
| `features/audio/clap.py` | nuevo — detector + `listen_for_clap` |
| `features/easter_eggs/` | nuevo — matcher + orquestación + trigger stub |
| `agents/intent_router.py` | exponer `model` (si aún no es público) |
| `jarvis.py` | fast path + config + inyección matcher |
| `features/audio/endpointing.py` | soft-close de la frase canónica |
| `tests/test_phrase_matcher.py` | score/threshold con encode mockeado |
| `tests/test_clap.py` | onset sintético vs ruido/speech-like |
| `TECHNICAL.md` | sección corta easter egg |
| `KNOWN_LIMITATIONS.md` | threshold / falsos negativos Whisper si aplica |

## Tests

- **PhraseMatcher:** texto idéntico → match; texto no relacionado → no match; score bajo umbral → no match (mock del `encode`).
- **Clap:** impulso corto broadband → `True`; tono/voz sostenida o silencio → `False` (audio sintético numpy, sin mic).

## Criterios de éxito (manual)

1. Decir *"Daddy is back"* + aplauso &lt;2 s → `[easter] ... trigger fired`.
2. Solo la frase → no trigger.
3. Solo aplauso / ruido → no trigger.
4. Frase larga tipo chat que mencione otra cosa → no match (threshold alto).
5. Whisper aproximado (`daddy's back`, typo leve) → score alto + clap → trigger.

## No hacer en este paso

- Implementar `play` / search de Spotify en la API (solo stub/hook).
- Meter el easter egg en `INTENT_EXAMPLES` / allowlist de comandos.
- Clasificador LLM de la frase.
- Detectar clap *dentro* de `record_command_adaptive`.
- Matriz multi-ejemplo (dejar como follow-up si el prototipo único no alcanza).
- Doble aplauso / coreografía.
- TTS celebratorio (opcional después).
