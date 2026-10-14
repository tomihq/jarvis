---
name: Latencia por turno Ollama
overview: Eliminar las recargas de modelo por turno (num_ctx inconsistente), hacer cacheable el prefijo del prompt y reducir el trabajo fijo por turno, con métricas reales de prefill/generación para verificar cada paso.
todos:
  - id: unify-num-ctx
    content: "Fase 1: unificar num_ctx a CTX_LENGTH en extractor, narrador y specialist; test que lo asegure"
    status: completed
  - id: timing-metrics
    content: "Fase 2: loguear load/prefill/gen de Ollama en [agent:timing] y en el extractor"
    status: completed
  - id: cacheable-prefix
    content: "Fase 3: ordenar system_content estático→dinámico; evaluar template con tools en system"
    status: completed
  - id: cheap-extractor
    content: "Fase 4a: reemplazar/omitir inferencia 8B del extractor para mensajes sin señal de store"
    status: completed
  - id: tool-fast-path
    content: "Fase 4b: fast path conversacional con pocas/ninguna tool cuando no hay triggers"
    status: cancelled
  - id: ollama-env
    content: "Fase 5: flash attention, KV q8_0, keep_alive largo; verificar 100% GPU"
    status: completed
  - id: verify
    content: Medir antes/después y correr make test-agents / test-memory / test-all según fase
    status: in_progress
isProject: false
---

# Reducir latencia por turno (recargas + prefill)

## Diagnóstico (evidencia en `journalctl -u ollama`)

Para "I'm fine thanks" (~13 s percibidos):

- `extract_store_intent` manda `num_ctx=2048` → Ollama recarga el runner (2.0 s).
- El agente manda `num_ctx=16384` → Ollama recarga otra vez (2.1 s) y el KV cache queda vacío.
- Prefill en frío de 9656 tokens: 5.6 s. Generar la tool call: 0.5 s.
- Segunda ronda (mismo ctx, cache caliente): 0.55 s prefill + 2.3 s generación.

Conclusión: ~10 s del turno son recargas + prefill en frío. El modelo "en caliente" se descarga y recarga dos veces por mensaje.

## Fase 1 — Un solo `num_ctx` para el modelo coordinador (ganancia mayor, cambio trivial)

Unificar a `CTX_LENGTH` en todas las llamadas al mismo modelo:

- [agents/store_extractor.py](agents/store_extractor.py): `EXTRACTOR_CTX = 2048` → `CTX_LENGTH`.
- [agents/store_narrator.py](agents/store_narrator.py): `NARRATOR_CTX = 2048` → `CTX_LENGTH`.
- [agents/specialist.py](agents/specialist.py): `min(CTX_LENGTH, 8192)` → `CTX_LENGTH` (solo cuando el specialist resuelve al mismo modelo que el coordinador; si es otro modelo no importa).
- Centralizar en `config.py` un único valor usado por todos para que no vuelva a divergir, y un test en `tests/agents/` que verifique que todas las llamadas `llm.chat` del coordinador usan el mismo `num_ctx`.

Esperado: desaparecen ~4 s de recargas y el prefijo del system prompt (~5.5k tokens) empieza a cachearse entre turnos.

## Fase 2 — Métricas reales en `[agent:timing]`

En [agents/agent.py](agents/agent.py) `_complete_round` y en el extractor, leer del último chunk de Ollama `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_count`, `eval_duration` y loguear:

```text
[agent:timing] load=0.00s prefill=890tok/0.55s gen=109tok/2.29s total=2.84s
[store:extractor] ... time=0.41s
```

Así se ve cache hit (prefill bajo) vs. frío, y queda visible si algo vuelve a recargar el modelo. Ajustar `LLMClient` en [agents/llm_client.py](agents/llm_client.py) para exponer esos campos sin romper los fakes de tests.

## Fase 3 — Prefijo cacheable (estático primero, dinámico al final)

- En [agents/runtime.py](agents/runtime.py) `system_content()`: mantener system prompt + packs al inicio (ya es así) y mover fecha/hora, `events_context`, pending confirmation y `always_inject_context` al final del bloque system. Hoy la fecha (con segundos) rompe el prefijo justo después del prompt base.
- Tools: el template de `llama3.1` mete el JSON de tools en el último mensaje de usuario, por lo que ~4k tokens se re-procesan cada turno. Opción: Modelfile propio (`FROM llama3.1:8b` + `TEMPLATE` que rinda las tools dentro del bloque system). Evaluar primero con la métrica de Fase 2 cuánto prefill queda tras Fase 1; si sigue > 2k tokens por turno, hacerlo.

## Fase 4 — Menos trabajo fijo por turno

- Extractor: dejar de pagar una inferencia 8B por mensaje. Opciones en orden de preferencia: (a) resolverlo con el router de embeddings MiniLM ya cargado en [agents/intent_router.py](agents/intent_router.py) para descartar rápido mensajes sin señal de memoria/tareas; (b) modelo pequeño residente (0.5–1.5B) solo para el extractor/narrador.
- Tools por turno: en [agents/prompt_builder.py](agents/prompt_builder.py) `CORE_PACK_IDS` manda 29 tools siempre. Agregar un fast path conversacional (sin tools, o solo `memory_*`) cuando ningún pack gatilla y el router no detecta acción. Reduce prefill y los misfires observados (`web_search("Ok")`, `memory_list` en "I'm fine thanks").
- Auditar `prompts/system.txt` + packs core (24.7k chars) y recortar redundancias.

## Fase 5 — Servidor Ollama (opcional, sin tocar código)

- `OLLAMA_FLASH_ATTENTION=1` y `OLLAMA_KV_CACHE_TYPE=q8_0` para bajar VRAM del KV cache (16k ctx).
- `keep_alive` del coordinador más largo que 5m para que no se descargue entre frases.
- Verificar con `ollama ps` que sigue 100% GPU con Whisper medium cargado.

## Verificación

- Antes/después con el mismo mensaje ("I'm fine thanks") usando las métricas de Fase 2 y `journalctl -u ollama`: cero líneas `loading model` entre turnos, `cached n_tokens` > 0 en la primera ronda.
- Objetivo: turno trivial de ~13 s a ~3 s tras Fases 1–3; ~1 s con fast path de Fase 4.
- Tests: `make test-agents` y `make test-memory` tras Fases 1–2; `make test-all` al cerrar Fases 3–4 (tocan `agent.py`/prompts, cross-cutting).