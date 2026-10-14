---
name: N store actions
overview: Unificar el store extractor para que devuelva N acciones ordenadas (list/delete/recall y propose). El host ejecuta en orden; cada propose tiene su propio ciclo confirm/revise/discard. Se elimina el special-case léxico de multi-item.
todos:
  - id: model-prompt
    content: StoreAction + StorePlan.actions; prompt/parser N + legacy single
    status: pending
  - id: runner-remainder
    content: "store_plan_runner: execute immediates, persist remainder, wire Agent.ask"
    status: pending
  - id: advance-no-lexical
    content: Replace _looks_multi_dated_request with plan_remainder advance; update tasks.md
    status: pending
  - id: narrator-tests
    content: Narrator aggregate + regression tests; make test-changed
    status: pending
isProject: false
---

# N acciones ordenadas desde el store extractor

## Problema

Hoy [`prompts/store_extractor.md`](prompts/store_extractor.md) y [`StorePlan`](agents/store_extractor.py) modelan **una** acción. Creates quedan en `general`. Multi-reminder se “parchea” con prompt + `_looks_multi_dated_request` / `continue_after_resolve` en [`agents/tool_grounding.py`](agents/tool_grounding.py) — un caso extra, no un plan host-owned.

## Diseño

```mermaid
flowchart TD
  utterance[User utterance] --> extract[extract_store_intent]
  extract --> plan["StorePlan.actions N ordered"]
  plan --> runner[Host plan runner]
  runner -->|immediate| exec[execute_store_action]
  runner -->|propose| focus[Focus one propose action]
  focus --> agent[Agent propose tools]
  agent --> pending[Pending confirm cycle]
  pending -->|confirm or discard| advance[Pop next from plan_remainder]
  advance -->|immediate| exec
  advance -->|propose| focus
  advance -->|empty| done[Done]
  exec --> runner
```

- **N=1 es lo normal**, no un tipo especial “multi”.
- Intents inmediatos: `list_*`, `delete_*`, `recall_memory` — el host los corre en orden vía store_ops.
- Intents con ciclo: `propose_reminder`, `propose_task` — uno activo a la vez; al resolver, el host avanza al siguiente del plan.
- `general` / plan vacío / parse fallido → fallthrough al agent loop (como hoy).
- Compat: JSON legacy `{"intent": ...}` se normaliza a `actions` de longitud 1.

## Cambios concretos

### 1. Modelo y prompt

[`agents/store_extractor.py`](agents/store_extractor.py) + [`prompts/store_extractor.md`](prompts/store_extractor.md):

- `StoreAction(intent, keep_title, target_title, query, title, when_text)`
- `StorePlan(actions: tuple[StoreAction, ...])` con helpers: `is_store`, `needs_agent` (solo proposes / general), `immediates`, etc.
- Prompt: JSON `{"actions":[...]}`; copiar títulos/`when_text` del usuario; no inventar; varios reminders = varias actions `propose_*` en orden.
- Parser: aceptar `actions` array **o** objeto legacy de un intent.

### 2. Host plan runner + remainder

Nuevo módulo p.ej. [`state/store_plan_runner.py`](state/store_plan_runner.py) (o ampliar [`state/store_ops.py`](state/store_ops.py)):

- `execute_store_action(action, user_text)` — un intent inmediato (refactor de `execute_store_plan`).
- `run_immediate_prefix(plan)` — ejecuta el prefijo de inmediatos; para al primer `propose_*`.
- Persistencia de **resto del plan** en session (junto a pending confirm), p.ej. `session.store_plan_remainder: list[StoreAction]` durable vía el pending store o un snapshot chico — para sobrevivir “yes” / “forget it” entre turns.

Cableado en [`agents/agent.py`](agents/agent.py) `ask()`:

1. Si hay pending → no re-extraer (igual que hoy).
2. Si no hay pending y hay `plan_remainder` → continuar ese plan (no re-extraer la utterance de confirm).
3. Si no → `extract_store_intent` → si hay acciones store, correr runner.
4. Prefijo inmediato → narrar agregado (narrator/host speech) si no hay propose pendiente.
5. Si el head es `propose_*` → guardar `actions[1:]` en remainder, entrar al agent loop con foco en **solo** esa action (`title` + `when_text`); el modelo usa `reminders_propose` / `tasks_propose_deadline` existentes + gates de datetime.

### 3. Avance post-confirm (sin special-case léxico)

En confirm/discard exitoso ([`agents/tool_grounding.py`](agents/tool_grounding.py) / agent post-tool):

- Reemplazar `_looks_multi_dated_request` + gate léxico por: **si `plan_remainder` no está vacío**, nudge/avance host al siguiente ítem.
- Si el siguiente es inmediato → ejecutarlo en host y seguir.
- Si es propose → enfocar el agent en ese ítem.
- Si vacío → no inventar sequel.

Actualizar [`prompts/tools/tasks.md`](prompts/tools/tasks.md): el host posee el resto del plan; el modelo propone solo el ítem enfocado, no “adivina B/C desde history”.

Mantener defensa “un propose activo” en [`tools/task_tools.py`](tools/task_tools.py) (`_ACTIVE_BLOCK_ERROR`). No encolar N proposes pre-resueltos en `ActionCoordinator` (faltan datetimes); el remainder son **stubs** del extractor hasta su turno.

### 4. Narrator

[`agents/store_narrator.py`](agents/store_narrator.py): narrar resultados agregados de N inmediatos (lista de results / actions). Fallback `host_store_speech` sobre el snapshot combinado. Proposes siguen hablando solo el `ask` activo.

### 5. Tests (regresión del failure mode)

- [`tests/agents/test_store_extractor.py`](tests/agents/test_store_extractor.py): parse N actions; legacy single → len 1; multi-reminder → N `propose_reminder` ordenados; campos copiados del utterance.
- [`tests/tasks/test_store_pipeline.py`](tests/tasks/test_store_pipeline.py): dos inmediatos en orden (p.ej. list luego delete_except); after confirm, host avanza al 2º propose **sin** depender de regex multi; single-item “yes” no inventa sequel si remainder vacío.
- Ajustar tests de grounding/coordinator que asuman el special-case léxico ([`tests/tasks/test_action_coordinator.py`](tests/tasks/test_action_coordinator.py) / grounding) al nuevo criterio `plan_remainder`.

Correr `make test-changed` (agents + tasks + session según el path map). No afirmar “all green” sin `make test-all`.

## Fuera de alcance

- No tocar el `IntentRouter` de OS ([`agents/intent_router.py`](agents/intent_router.py)).
- Memory write (`remember that…`) sigue `general` / tools de memory.
- No pre-submit de N confirms en `ActionCoordinator` sin datetime resuelto.