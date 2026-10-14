---
name: HUD Scene Interaction
overview: "Scene DOM en el HUD (rectángulos) como fuente de verdad. Entrega incremental: cada paso es una feature testeable y commiteable por separado (Scene → HandInput → grab → move → HUD wire → Python tools)."
todos:
  - id: step-1-scene
    content: "Step 1: Scene + SceneObject.render + factory cube + node tests (spawn/remove/update/get)"
    status: completed
  - id: step-2-hand-input
    content: "Step 2: HandInput contrato + FakeHandInput.emit/play + node tests de eventos 2D"
    status: completed
  - id: step-3-grab
    content: "Step 3: InteractionEngine pinch.start/end + hit test + GrabState sticky + node tests"
    status: completed
  - id: step-4-move
    content: "Step 4: hand.move aplica delta al grabbed object + render + node tests"
    status: completed
  - id: step-5-hud
    content: "Step 5: #scene-root + CSS + bootstrap; app.js despacha scene events (smoke visual)"
    status: completed
  - id: step-6-python
    content: "Step 6: bus + tools spawn/remove/update + pytest shape WS + prompt pack"
    status: completed
isProject: false
---

# HUD Scene + Hand Interaction (vanilla JS / DOM)

## Decisiones fijadas

- **No es una API 3D.** Objetos = rectángulos DOM. El modelo puede crecer después sin cambiar el flujo Scene → render.
- **Runtime:** vanilla JS + HTML/CSS. Sin Three.js ni TypeScript.
- **Fuente de verdad:** `Scene` / `SceneObject` en el HUD. Python no guarda el grafo.
- **HandEvent es 2D.** La proyección 3D→2D vive en el adapter de hand tracking (`hand-geometry`), no en el HUD.
- **Rotación: fuera del MVP.** El contrato puede mencionar `hand.rotate` para el futuro; el engine MVP no la implementa.
- **Render único:** nadie modifica el DOM directo. Flujo: mutar `SceneObject` → `render()` → DOM.
- **Entrega incremental:** cada step = una feature + tests + commitable por sí sola.

## Ownership (explícito)

| Actor | Puede | No puede |
|-------|--------|----------|
| **Jarvis / Python** | `spawn`, `remove`, `update` (metadata) | grab, move, rotate, release; tocar DOM |
| **Hand / InteractionEngine** | grab, move, (rotate post-MVP), release | spawn/remove/update metadata; tocar DOM |
| **SceneObject** | `render()` sincroniza estado → DOM | — |

```mermaid
flowchart TB
  subgraph producers [Producers]
    Jarvis["Jarvis spawn remove update"]
    Hand["HandInput 2D events"]
  end
  subgraph hud [HUD]
    WS["WebSocket → descriptor"]
    Scene["Scene"]
    Obj["SceneObject model"]
    Engine["InteractionEngine"]
    Render["object.render"]
    DOM["DOM rectangle"]
  end
  Jarvis -->|"scene action + descriptor"| WS
  WS -->|"scene.spawn descriptor"| Scene
  Scene --> Obj
  Hand -->|"pinch move end"| Engine
  Engine -->|"grab move release"| Obj
  Obj --> Render
  Render --> DOM
```

## Entrega incremental (una feature por commit)

Cada step debe poder mergearse solo: código + test verde. No acumular steps sin testear.

### Step 1 — Scene core (modelo + render headless)

**Scope:** `scene_object.js`, `object_factory.js`, `objects/cube.js`, `scene.js`

- `SceneObject`: `id`, `position {x,y}`, `interactive`, metadata; `render()` actualiza un elemento DOM (en tests: stub/`jsdom`-free — usar un mock element `{ style }` o crear elemento solo si `document` existe; en Node, pasar `root`/`createElement` inyectable).
- `Scene.spawn(descriptor)`, `remove(id)`, `update(id, metadata)`, `get(id)`, `interactiveObjects()`.
- Factory: `type: "cube"` → rectángulo.

**Test (`node --test`):** spawn → get; update metadata; remove; `interactiveObjects` filtra; `render()` setea `style.transform` / left-top según position.

**Commit sugerido:** `feat(scene): add Scene spawn/remove/update with cube rectangle`

---

### Step 2 — HandInput 2D + FakeHandInput

**Scope:** `hand_input.js` (JSDoc), `fake_hand_input.js`

- Contrato: `onEvent(cb) → unsubscribe`.
- Eventos: `pinch.start` / `pinch.end` / `hand.move` (y documentar `hand.rotate` sin usarlo).
- `FakeHandInput.emit(event)` y `play(script[])`.

**Test:** suscriptor recibe eventos en orden; unsubscribe deja de recibir; shape de `hand.move` incluye `position` + `delta`.

**Commit sugerido:** `feat(scene): add FakeHandInput for 2D hand events`

---

### Step 3 — Grab (hit test + sticky GrabState)

**Scope:** `interaction_engine.js` (solo pinch.start / pinch.end)

- Hit test geométrico (centro/bounds del rect vs `position`).
- Miss → no-op. Hit → `GrabState { handId, objectId }`, `onGrab?`.
- `pinch.end` → release, `onRelease?`. Sticky: no cambiar objeto hasta end.

**Test:** pinch sobre cubo → grabbed; pinch lejos → no grab; pinch.end → released; segundo move sin grab no aplica (si move aún no existe, assert solo grabState).

**Commit sugerido:** `feat(scene): grab/release interactive objects via pinch`

---

### Step 4 — Move

**Scope:** extender `interaction_engine.js` con `hand.move`

- Con grab: `position += delta`, `onMove?`, `render()`.
- Sin grab / otra mano: no-op.
- Ignorar `hand.rotate` (no-op documentado).

**Test:** grab + move → position cambia; move sin grab → no cambia; grab sticky si el delta sale del hit box.

**Commit sugerido:** `feat(scene): move grabbed objects on hand.move`

---

### Step 5 — HUD wire (visible)

**Scope:** `#scene-root`, `scene.css`, `bootstrap.js`, cable en `index.html` + `app.js`

- Bootstrap: Scene + Engine + FakeHandInput; `handleSceneEvent(msg)` → `spawn`/`remove`/`update` con descriptor.
- `app.js` reenvía `type === "scene"` (sin lógica de gestos).
- Opcional demo: teclas o botón de test que dispare FakeHandInput (documentado, no obligatorio).

**Verificación:** abrir HUD, inyectar evento WS manual o helper; rectángulo aparece. Tests previos siguen verdes.

**Commit sugerido:** `feat(ui): mount scene root and wire WebSocket scene events`

---

### Step 6 — Jarvis Python tools

**Scope:** `events.py` helper, tools `scene_spawn` / `scene_remove` / `scene_update`, `TOOLS` + prompt pack

- Solo spawn / remove / update metadata (nunca position de interacción).
- Descriptor unificado: `{ type: "scene", action, id?, type/objectType, interactive?, ... }` → HUD `scene.spawn(descriptor)`.

**Test (`pytest`):** tool emite shape esperada en el bus.

**Commit sugerido:** `feat(agent): add scene_spawn/remove/update tools`

---

## HandEvent (2D)

```js
{ type: "pinch.start" | "pinch.end", handId: "right", position: { x, y } }
{ type: "hand.move", handId: "right", position: { x, y }, delta: { x, y } }
// Post-MVP: { type: "hand.rotate", handId: "right", deltaRotation: 0.12 }
```

## Scene.spawn(descriptor)

```js
scene.spawn({ type: "cube", id: "...", interactive: true });
// WS: { type: "scene", action: "spawn", ...mismo descriptor }
```

Campo de tipo unificado: **`type`** en el descriptor (`cube`). El envelope WS usa `action`; el resto se pasa a Scene.

## Layout de módulos

Bajo [`features/ui/static/scene/`](features/ui/static/scene/):

| Archivo | Step |
|---------|------|
| `scene_object.js`, `object_factory.js`, `objects/cube.js`, `scene.js`, `scene.test.js` | 1 |
| `hand_input.js`, `fake_hand_input.js`, `fake_hand_input.test.js` | 2 |
| `interaction_engine.js`, `interaction_engine.test.js` (grab) | 3 |
| mismos + casos move | 4 |
| `bootstrap.js`, `scene.css`, HTML/app.js | 5 |
| Python tools + `tests/test_scene_tools.py` | 6 |

## Fuera de alcance (MVP)

Rotación, dos manos, múltiples grabs, scale, physics, LLM en el loop de gestos, Three.js, objetos weather/calendar/earth reales, proyección 3D en el HUD.

## Criterio de done (al cerrar Step 6)

1. Jarvis puede spawn/remove/update metadata vía tools.
2. Objeto interactive → `render()` → DOM.
3–6. FakeHandInput: grab → move → release con hit test sticky.
7. LLM fuera del loop de interacción.
8. Input real = otro `HandInput` 2D; engine no cambia.
