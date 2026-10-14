---
name: Barge-in Interrupted Memory
overview: "Agregar barge-in cancelable en TTS y alinear SessionMemory con lo realmente escuchado: solo se guardan bloques de habla completados; un bloque cortado a mitad se descarta entero."
todos:
  - id: split-blocks
    content: Helper para partir respuesta TTS en bloques/oraciones
    status: pending
  - id: cancellable-play
    content: Reemplazar playback bloqueante por player cancelable (Popen/terminate) por bloque
    status: pending
  - id: barge-in-listen
    content: Escucha VAD en paralelo durante speaking + señal de interrupt
    status: pending
  - id: memory-on-spoken
    content: Mover remember_assistant/transcript a post-TTS con solo spoken_so_far; event interrupted
    status: pending
  - id: agent-decouple
    content: Desacoplar agent.ask() de persistir assistant antes de hablar
    status: pending
  - id: docs-barge-in
    content: Documentar barge-in + política de memoria en TECHNICAL.md
    status: pending
  - id: tests-memory-blocks
    content: "Tests de memoria: full N bloques = texto completo; interrupt en k descarta bloque k y conserva 1..k-1"
    status: pending
isProject: false
---

# Barge-in + memoria por lo hablado

Plan **separado** del MVP de endpointing adaptativo. Este asume que Jarvis ya escucha bien; acá el foco es **interrumpir al hablar** y que la memoria refleje una conversación real.

## Principio

> Lo que no se escuchó, no se dijo.

Más fino todavía (tu intuición):

> Un bloque a medio decir **no se guarda ni parcial**. Solo cuentan bloques terminados.

```text
Respuesta: [Bloque1] [Bloque2] [Bloque3]

Interrupción a mitad de Bloque1
→ memoria assistant: (vacío / no message)
→ event opcional: tts_interrupted

Interrupción a mitad de Bloque2
→ memoria assistant: solo texto de Bloque1
→ event: tts_interrupted
```

No guardar `"Hoy el clima está me-"` truncado. Eso ensucia el contexto y no tiene sentido conversacional.

## Unidad de “bloque”

**Oraciones** (split por `.?!` + límites razonables), no frames de 80ms ni el WAV entero.

- Piper puede seguir sintetizando por oración (o sintetizar todo y reproducir por segmentos si más adelante conviene).
- MVP de playback: un proceso de audio **cancelable** por bloque (`Popen` + `terminate`, no `subprocess.run` bloqueante como hoy en [`features/audio/tts.py`](features/audio/tts.py)).

## Flujo

```mermaid
flowchart TD
  answer[Agent full answer text] --> split[Split into sentence blocks]
  split --> play[Play block N]
  play --> done{Block finished?}
  done -->|yes| commit[Append block to spoken_so_far]
  commit --> more{More blocks?}
  more -->|yes| play
  more -->|no| remember[remember_assistant spoken_so_far]
  done -->|barge-in mid block| discard[Discard in-flight block]
  discard --> partial{spoken_so_far empty?}
  partial -->|yes| noMsg[No assistant message + event interrupted]
  partial -->|no| rememberPartial[remember_assistant spoken_so_far + event interrupted]
```

## Cambios de memoria (importante)

Hoy [`agents/agent.py`](agents/agent.py) hace `remember_assistant(answer)` **antes** del TTS. Eso hay que romperlo para este feature.

- `agent.ask()` deja de persistir el assistant (o expone un flag / devuelve texto sin side-effect de memoria final).
- Quien confirma lo “dicho” es el path de TTS en [`jarvis.py`](jarvis.py) / un helper `speak_with_barge_in(...)`.
- Al terminar (o al interrumpir):
  - si `spoken_so_far` no vacío → `memory.remember_assistant(spoken_so_far)`
  - siempre que hubo barge-in → `memory.remember_event("tts", "interrupted", ...)`
- UI transcript (`bus.add_transcript`): alinear con lo mismo (no mostrar en historial lo no hablado).

## Barge-in (audio)

Mientras `speaking`:

1. Mic abierto en paralelo (thread o stream).
2. VAD/RMS: voz del usuario por ~150–250ms → señal de interrupt.
3. `stop_playback()` mata el player del bloque actual.
4. No arrancar Bloque N+1.
5. Descartar el bloque en curso; conservar solo bloques ya finalizados.

Cuidado: no confundir eco del parlante con voz real (umbral más alto, o ducking / AEC básico más adelante). MVP: threshold agresivo + opcional “ignorar primeros 200ms del bloque”.

## API propuesta

```python
@dataclass
class SpeakResult:
    spoken_text: str          # solo bloques completos
    interrupted: bool
    planned_text: str         # respuesta original (log/debug, no memoria)

def speak_cancellable(text: str, ..., should_interrupt: Callable[[], bool]) -> SpeakResult
```

`speak()` actual puede quedar como wrapper no-cancelable para enrollment/mensajes cortos, o migrar todo al nuevo path.

## Fuera de scope de este plan

- Cambiar endpointing de entrada (eso es el otro plan).
- CSM/Sesame / streaming de codebooks.
- Guardar el texto completo “por las dudas” en memoria (explícitamente **no**).
- Truncar a nivel carácter/PCM mid-oración (explícitamente **no**).

## Criterios de éxito

- Interrumpís en mitad de la 1ª oración → no queda mensaje assistant en `SessionMemory` (solo event interrupted).
- Interrumpís en la 2ª → memoria = solo la 1ª oración completa.
- Sin interrupción → memoria = respuesta completa (igual que hoy en contenido).
- Historial UI coincide con memoria.
- Siguiente turno del agente no “recuerda” lo no escuchado.

## Tests (requeridos)

La memoria tiene que seguir teniendo sentido en el caso grande (antes era “un saque”; ahora es la suma de bloques). Cubrir al menos:

**1. Completó todos los bloques (regresión del comportamiento viejo)**

```text
planned = Bloque1 + Bloque2 + ... + BloqueN
interrupt = nunca
→ memory.assistant == join(Bloque1..BloqueN)
→ interrupted == false
```

Equivale a lo que hoy guarda `remember_assistant(answer)` de un saque: el contenido final en memoria es el mismo, solo que se committeó bloque a bloque.

**2. Interrupción a mitad del bloque k (1 < k ≤ N)**

```text
completó Bloque1..Bloque(k-1)
cortó durante Bloque k
→ memory.assistant == join(Bloque1..Bloque(k-1))
→ Bloque k y posteriores NO aparecen (ni truncados)
→ interrupted == true + event tts_interrupted
```

**3. Interrupción a mitad del Bloque1**

```text
→ no hay mensaje assistant en memoria
→ interrupted == true + event tts_interrupted
```

Implementación de tests: unitarios con player/mic mockeados (no Piper real). Inyectar `should_interrupt` / fake playback que “completa” o “corta” por índice de bloque. Archivo sugerido: `tests/test_speak_memory_blocks.py` (o junto a tests de session memory existentes).

## Orden sugerido vs el otro plan

1. Primero: adaptive endpointing (escuchar mejor).
2. Después: este barge-in + memoria por bloques.
