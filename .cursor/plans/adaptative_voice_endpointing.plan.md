---
name: Adaptive Voice Endpointing
overview: Implementar endpointing adaptativo con soft/hard silence y Whisper parcial sobre el buffer acumulado, cerrando el turno temprano solo cuando la frase parece completa (reglas), sin clasificador LLM ni ejecución especulativa.
todos:
  - id: endpointing-heuristics
    content: Crear features/audio/endpointing.py con seems_complete() (reglas EN, conservador)
    status: completed
  - id: adaptive-recorder
    content: Agregar record_command_adaptive en recording.py (soft/hard gap + partial callback, return audio+text)
    status: completed
  - id: wire-jarvis
    content: "Cablear en jarvis.py: config soft/hard, callback Whisper, reusar partial si ya hay texto"
    status: completed
  - id: keep-enroll
    content: Dejar enrollment con record_command_until_silence fijo
    status: completed
  - id: docs-logs
    content: Logs de endpointing + TECHNICAL.md end-of-speech + crear KNOWN_LIMITATIONS.md (gap síncrono Whisper)
    status: completed
isProject: false
---

# Adaptive Voice Endpointing (MVP)

## Objetivo

Que Jarvis espere si estás pensando mid-sentence, pero conteste rápido cuando la frase ya está cerrada — sin volver lento los comandos cortos.

**Alcance de esta iteración:** soft/hard gap + Whisper partial sobre **audio acumulado** + `seems_complete` por reglas. **Fuera de scope:** clasificador LLM, speculative agent/TTS, barge-in cancelable.

## Enfoque elegido

```mermaid
flowchart TD
  frames[VAD frames] --> speech{speech?}
  speech -->|yes| append[Append to audio buffer]
  append --> reset[Reset silence timers]
  speech -->|no| soft{silence >= soft_gap?}
  soft -->|no| frames
  soft -->|yes| whisper[Whisper on full buffer]
  whisper --> complete{seems_complete?}
  complete -->|yes| done[End turn early]
  complete -->|no| hard{silence >= hard_gap?}
  hard -->|no| frames
  hard -->|yes| doneHard[End turn hard timeout]
```

- **No concatenar textos de segmentos.** Acumular audio y re-transcribir el buffer completo en cada soft gap (mejor calidad, menos cortes tipo `"Fire" + "fox"`).
- **Soft gap (~0.45–0.55s):** primer chequeo semántico.
- **Hard gap (~1.3–1.6s):** cortar igual (persona se quedó pensando demasiado / fin real).
- Si Whisper partial falla o devuelve vacío en soft gap → no cerrar temprano; seguir hasta hard gap.

## Archivos a tocar

- [`features/audio/recording.py`](features/audio/recording.py) — lógica de endpointing
- Nuevo: `features/audio/endpointing.py` — `seems_complete(text)` + constantes/helpers
- [`jarvis.py`](jarvis.py) — cablear Whisper partial + config; evitar doble transcripción al cerrar
- [`features/audio/audio.py`](features/audio/audio.py) — enrollment sigue con silencio fijo simple (sin partial)
- [`TECHNICAL.md`](TECHNICAL.md) — documentar end-of-speech adaptativo (sección 5)

## Diseño concreto

### 1. `seems_complete(text)` (reglas, idioma EN)

En `features/audio/endpointing.py`:

- Normalizar igual que [`normalize()`](jarvis.py) (lowercase, alfanumérico).
- **Incompleto** si:
  - texto vacío / muy corto (< 2 tokens útiles), o
  - termina en trailing incompleto: `and`, `or`, `to`, `for`, `with`, `in`, `on`, `at`, `of`, `the`, `a`, `an`, `my`, `please` (solo), `i`, `i want`, `can you`, `could you`, etc.
- **Completo** si:
  - termina en pregunta/`?`, o
  - tiene ≥2 tokens y no cae en trailing incompleto, o
  - matchea patrones de comando cortos tipicos (`open X`, `mute`, `volume up/down`, greetings).

Empezar conservador: en duda → **incompleto** (mejor esperar de más que cortar mid-thought).

### 2. Evolucionar el recorder

Mantener `record_command_until_silence(...)` para enrollment.

Agregar (o generalizar internamente) algo como:

```python
def record_command_adaptive(
    max_seconds: float,
    soft_silence_seconds: float = 0.5,
    hard_silence_seconds: float = 1.4,
    ...,
    transcribe_partial: Callable[[np.ndarray], str] | None = None,
) -> tuple[np.ndarray, str]:
```

Comportamiento:

1. Mismo VAD/RMS/onset/pre-roll que hoy.
2. Al acumular `soft_silence` **una vez por tramo de silencio** (no spamear Whisper cada frame): copiar buffer → `transcribe_partial(audio)`.
3. Si `seems_complete(partial)` → break y devolver `(audio, partial)`.
4. Si no → seguir; si llega `hard_silence` → break con último partial (puede estar vacío).
5. Si vuelve speech → reset silence + flag “ya chequé soft en este tramo”.

**Latencia de Whisper mid-loop:** en MVP, corrida síncrona en el soft gap (GPU `base.en` suele ser sub-segundo). Aceptable; documentar riesgo leve de overflow del InputStream. No threads todavía.

### 3. Integración en `process_one_command`

Hoy:

```354:378:jarvis.py
audio = record_command_until_silence(cfg["command_seconds"])
...
text = transcribe(whisper, wav, cfg["language"])
```

Nuevo:

- Pasar callback que escribe temp wav + llama `transcribe(...)`.
- Si el recorder ya devolvió `partial` no vacío al cerrar → **reusar ese texto** (cero Whisper extra).
- Si cerró por hard gap sin partial útil → un Whisper final como hoy.

Config nueva en `default_config()`:

- `soft_silence_seconds`: `0.5`
- `hard_silence_seconds`: `1.4`
- (opcional) `endpointing_enabled`: `True` para rollback rápido

Enrollment en [`audio.py`](features/audio/audio.py) **sin cambios de comportamiento** (`silence_seconds=1`).

### 4. Observabilidad

Logs claros para tunear:

- `[endpoint] soft_gap partial='...' complete=true/false`
- `[endpoint] close reason=semantic|hard_silence|max_seconds`
- timing del partial Whisper

### 5. Docs

- Actualizar sección End-of-Speech en [`TECHNICAL.md`](TECHNICAL.md): soft/hard + semantic check; aclarar que Whisper no decide el corte solo, solo alimenta la heurística.
- Crear [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) en la raíz del repo (no existe hoy) con al menos la limitación de abajo.

### Known limitation (documentar en `KNOWN_LIMITATIONS.md`)

**Partial Whisper síncrono en el soft gap**

Durante el soft gap el loop deja de leer el mic mientras corre Whisper + `seems_complete`. Si el usuario retoma el habla en ese intervalo, ese audio puede no entrar al buffer (overflow / frames no leídos).

**Por qué lo aceptamos por ahora**

- Evita la complejidad de threads (sincronizar buffer, races, cancelación) en el MVP.
- Con `base.en` en GPU el bloqueo suele ser de cientos de ms, no segundos.
- El hard gap y el soft gap semántico ya cubren el caso principal (pensar mid-sentence vs comando corto).
- Si en uso real se “come” el arranque de continuaciones, el siguiente paso es Whisper partial en un thread sin pausar el InputStream — no es bloqueante para validar el diseño semántico ahora.

## Criterios de éxito (manual)

- `"open firefox"` → cierra cerca del soft gap, se siente rápido.
- `"open... (1s pause) ...firefox"` → no corta en la pausa; transcribe la frase completa.
- `"I want you to... (pause)"` → espera hasta hard gap o continuación.
- Enrollment de voz sigue funcionando igual.

## No hacer en este PR/paso

- LLM `complete/incomplete`
- Speculative tool/LLM mientras espera
- Streaming Whisper token-a-token
- Cambiar wake word / speaker verification
