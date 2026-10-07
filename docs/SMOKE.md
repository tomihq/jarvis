# Smoke tests AL TOQUE (por fase)

Cada fase del roadmap deja algo que **vos** podés probar en minutos, sin leer el código.
Más abajo: checklist humano. Donde hay `make smoke-phase-N`, también hay un check automático.

---

## Text channel — Go TUI + HUD

Python = cerebro (daemon). Chat de terminal = Go.

```bash
make start          # daemon (voz + agent + WS)
make chat           # o make chat-go — TUI Go → mismo core
```

En el TUI: Enter envía; streaming en la shell. `/mode both|text|voice`. Esc sale.
HUD opcional (`make ui`): MODE + composer en el FEED. Un turno a la vez.

---

## Fase 0 — Portable / perfiles

**Qué probás:** dos dueños no se mezclan.

```bash
make smoke-phase-0
# o a mano:
JARVIS_PROFILE=alice python -m jarvis_cli onboard --non-interactive \
  --name Alice --city "Buenos Aires" --timezone America/Argentina/Buenos_Aires
JARVIS_PROFILE=bob python -m jarvis_cli onboard --non-interactive \
  --name Bob --city Madrid --timezone Europe/Madrid
JARVIS_PROFILE=alice python -m jarvis_cli print-config   # user_name=Alice
JARVIS_PROFILE=bob python -m jarvis_cli print-config     # user_name=Bob
# paths distintos bajo ~/.local/share/jarvis-assistant/profiles/{alice,bob}/
```

**AL TOQUE (voz, opcional):** `JARVIS_PROFILE=alice make start` → te llama Alice; stop; `JARVIS_PROFILE=bob make start` → Bob. Voice embeddings no se comparten.

---

## Fase 1 — Encargarle cosas

**Qué probás:** propose → confirm → reminder sobrevive restart.

```bash
make smoke-phase-1
```

**AL TOQUE (voz):**  
1. “Hey Jarvis, recordame en dos minutos tomar agua” → propone → “sí”.  
2. `make stop && make start`.  
3. A los ~2 min (o overdue brief) te habla **con tu nombre de config**, no un Tom hardcodeado.  
4. Mid-propose + “goodbye” sin confirmar → no queda tarea fantasma / te avisa que se canceló.

---

## Fase 2 — Que te conozca

**Qué probás:** memoria USER/MEMORY por perfil + historial searchable.

```bash
make smoke-phase-2
```

Deberías ver: `USER remember OK` → `always_inject prefers USER OK` → `session_search OK` → `profile isolation OK` → `✓ smoke-phase-2 OK`.

**AL TOQUE (voz, opcional):**  
1. “Acordate que prefiero respuestas cortas” → `memory_remember(scope=user)`.  
2. Nueva sesión → esa preferencia sigue en contexto.  
3. “¿Qué hablamos de preferencias?” → `session_search` encuentra el turno.  
4. Otro `JARVIS_PROFILE` no ve esa memoria ni ese historial.

---

## Fase 3 — Saber o no inventar (buscar, no skills)

**Qué probás:** Jarvis busca en internet; no inventa; sin sistema de skills.

```bash
make smoke-phase-3
```

Deberías ver: `core packs: search, no skills OK` → `web_search citations` → `knowledge grounding nudge` → `LLMClient` → `✓ smoke-phase-3 OK`.

**AL TOQUE (voz, opcional):**  
1. Pregunta de mundo real (“quién ganó…”, “qué película…”) → debería usar `web_search`.  
2. Si afirma “según la docs…” sin buscar → el host lo nudgea a buscar o admitir.  
3. Trabajo muy especializado → por ahora busca o dice el límite; en Fase 4 podrá llamar a otro agente.

---

## Fase 4 — Coordinador + otro modelo por rol

**Qué probás:** specialist sandbox + model binding (fake/Anthropic fallback).

```bash
make smoke-phase-4
```

Deberías ver: `coordinator packs OK` → `sandbox allowlist OK` → `anthropic no-key fallback` → `ask_specialist code→fake` → `run_job queued` → `plan_create` → `✓ smoke-phase-4 OK`.

**AL TOQUE (voz, opcional):**  
1. En `config.json` del perfil: `"specialists": {"code": {"provider": "fake"|"ollama"|"anthropic", "model": "…"}}`.  
2. Pedile algo de code al “coding agent” → `ask_specialist`.  
3. Mute / reminder → no usa el modelo del specialist.  
4. Sin API key de Anthropic → fallback a Ollama (log/note).  
5. “Investigá X y avisame” → `run_job` async.

---

## Tips

- Siempre podés aislar: `JARVIS_PROFILE=smoke-test` para no tocar tu perfil real.  
- `make test` = suite CI. Estos smokes = confianza de producto en tu máquina.
