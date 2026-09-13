# Jarvis — Technical Documentation

Jarvis es un **asistente personal local**, pensado para correr en tu máquina y adaptarse a cómo trabajás vos.

El objetivo de diseño es simple:

```text
Local by default.
Customizable by anyone.
Useful for many kinds of tasks.
```

No es un chatbot en la nube con permisos mágicos sobre el sistema. Es un pipeline por capas donde cada etapa tiene un rol claro: escuchar, entender, autorizar, decidir, actuar y responder — siempre con límites explícitos en código.

Este documento describe esa arquitectura: audio, wake-word, VAD, speech-to-text, speaker verification, routing semántico, agente local, tools (información + control de escritorio), sesiones, TTS y el modelo de seguridad.

Si querés reutilizar Jarvis para otro usuario, otro set de comandos o otras tools, la idea es que puedas hacerlo cambiando configuración, prompts y el registry — no reescribiendo el pipeline.

---

# 1. Arquitectura

Jarvis utiliza una arquitectura por capas.

El pipeline principal es:

```text
Microphone
    │
    ▼
openWakeWord
    │
    ▼
Wake-word detection
    │
    ▼
Session active
    │
    ▼
RMS / Noise Floor
    │
    ▼
WebRTC VAD
    │
    ▼
Speech detected
    │
    ▼
Command recording
    │
    ├──────────────────────┐
    │                      │
    ▼                      ▼
Whisper                ECAPA-TDNN
    │                      │
    ▼                      ▼
Transcription         Speaker embedding
    │                      │
    │                      ▼
    │                Voice verification
    │                      │
    │                      ▼
    │                Auth session
    │                      │
    └──────────┬───────────┘
               │
               ▼
      Semantic Intent Router
               │
        ┌──────┴───────┐
        │              │
      MATCH          NO MATCH
        │              │
        ▼              ▼
     Allowlist      Local Agent
        │           Ollama / Qwen
        ▼              │
 Action Executor       │
                       ▼
                  Tool Calling
                       │
                       ▼
                  Tool Registry
           ┌───────┼────────┬──────────┐
           │       │        │          │
           ▼       ▼        ▼          ▼
        Weather Calendar Web search  Computer
                                       │
                           ┌───────────┴───────────┐
                           ▼                       ▼
                     Accessibility              Vision
                     / UI actions             (screenshot)
                           │                       │
                           └───────────┬───────────┘
                                       ▼
                                  Tool Result
                                       │
                                       ▼
                                  Local Agent
                                       │
                                       ▼
                                   Response
                                       │
                                       ▼
                                  TTS / Piper
                                       │
                                       ▼
                                    Speaker
```

El sistema separa deliberadamente:

1. detección de activación;
2. detección de habla humana;
3. reconocimiento del contenido;
4. reconocimiento de identidad;
5. sesión autenticada (evitar re-verificar en cada frase);
6. interpretación determinística / semántica rápida;
7. interpretación mediante LLM;
8. selección controlada de tools;
9. autorización y ejecución;
10. generación de respuesta;
11. síntesis de voz.

Esta separación permite que cada capa tenga una responsabilidad específica, y que alguien pueda extender Jarvis (nuevos comandos, nuevas tools, otra personalidad) sin mezclar voz, identidad y ejecución.

---

# 2. Audio

Jarvis captura audio mono a:

```text
16 kHz
```

El audio se representa como una secuencia discreta de muestras:

\[
x = (x_1,x_2,\ldots,x_n)
\]

Las muestras se procesan en bloques pequeños para permitir detección de actividad en tiempo real.

Durante la captura se calcula la energía RMS:

\[
RMS =
\sqrt{
\frac{1}{N}
\sum_{i=1}^{N}x_i^2
}
\]

El RMS permite estimar cuánta energía acústica existe en un bloque.

Sin embargo:

```text
high RMS ≠ human speech
```

Un teclado, un golpe sobre el escritorio o ruido ambiente pueden producir valores altos.

Por este motivo, RMS se utiliza únicamente como un filtro acústico inicial.

---

# 3. Adaptive Noise Floor

Antes de escuchar un comando, Jarvis toma una pequeña muestra del ambiente.

A partir de esos bloques calcula aproximadamente:

```text
noise_floor = median(RMS samples)
```

Luego construye dinámicamente un threshold:

```text
threshold = max(
    noise_floor * noise_multiplier,
    noise_floor + minimum_margin,
    absolute_minimum
)
```

Esto permite adaptar la sensibilidad del micrófono al ambiente actual.

Conceptualmente:

```text
Quiet room
    ↓
Low noise floor
    ↓
Lower threshold

Noisy room
    ↓
Higher noise floor
    ↓
Higher threshold
```

Este threshold no determina por sí mismo que exista habla.

Solamente determina si existe suficiente energía como para consultar la siguiente capa.

---

# 4. Voice Activity Detection

Jarvis utiliza WebRTC VAD para distinguir habla humana de otros sonidos.

El pipeline es:

```text
Audio frame
    │
    ▼
RMS
    │
    ├── below threshold ──→ ignore
    │
    ▼
WebRTC VAD
    │
    ├── non-speech ───────→ ignore
    │
    ▼
speech
```

WebRTC VAD procesa pequeños frames de audio PCM.

Actualmente Jarvis utiliza frames compatibles con WebRTC VAD, por ejemplo:

```text
30 ms
```

Para considerar que comenzó una frase no alcanza con detectar un único frame positivo.

Jarvis requiere varios frames consecutivos clasificados como habla.

Por ejemplo, con:

```text
onset_seconds = 0.15
frame = 0.03 s
```

se necesitan aproximadamente:

\[
\frac{0.15}{0.03}=5
\]

frames consecutivos.

Conceptualmente:

```text
Keyboard:

speech
non-speech
non-speech

→ ignored


Human speech:

speech
speech
speech
speech
speech

→ speech started
```

Esto reduce considerablemente activaciones accidentales producidas por teclado, golpes u otros sonidos.

---

# 5. End-of-Speech Detection

Una vez iniciada una frase, Jarvis continúa analizando frames con WebRTC VAD.

## Adaptive endpointing (default)

Con `endpointing_enabled: true` (default), la grabación usa dos umbrales de silencio más un chequeo semántico:

```text
soft_silence_seconds   (~0.9s)  → Whisper partial sobre el buffer acumulado
                                   → seems_complete(text)?
                                        yes → end turn early (semantic)
                                        no  → keep listening

hard_silence_seconds   (~2.2s)  → end turn anyway (hard timeout)
```

`seems_complete()` es **conservador**: solo cierra en soft gap ante señales fuertes (comandos cortos / preguntas claras). Habla conversacional o con duda (`...`, fillers) espera el hard gap.

Conceptualmente:

```text
speech
speech
speech
silence ... soft gap
    │
    ▼
Whisper(partial buffer) → "open firefox"
    │
    ▼
seems_complete = true
    │
    ▼
End of speech (fast path)
```

```text
speech
speech
silence ... soft gap
    │
    ▼
Whisper(partial) → "I want you to"
    │
    ▼
seems_complete = false
    │
    ▼
keep listening / wait for more speech or hard gap
```

El audio se acumula en un solo buffer. En cada soft gap se re-transcribe el buffer completo (no se concatenan textos de segmentos).

Si el cierre semántico ya produjo un partial útil, Jarvis reutiliza ese texto y evita un segundo Whisper.

## Fixed silence (enrollment / fallback)

Enrollment de voz y `endpointing_enabled: false` siguen usando silencio fijo:

```text
minimum speech duration reached
AND
silence duration >= silence_seconds
```

Esto permite capturar frases completas sin utilizar una duración fija de grabación, pero sin chequeo semántico.

---

# 6. Wake Word

Jarvis utiliza `openWakeWord` para detectar:

```text
Hey Jarvis
```

El micrófono se procesa continuamente en pequeños bloques.

El modelo produce un score de activación:

\[
s_{wake}\in[0,1]
\]

Cuando:

\[
s_{wake}\geq\tau_{wake}
\]

Jarvis inicia una sesión activa.

Conceptualmente:

```text
Idle
  │
  │ "Hey Jarvis"
  ▼
Wake-word detected
  │
  ▼
Session active
```

Durante una sesión activa no es necesario repetir constantemente la wake word.

---

# 7. Speech-to-Text

Después de detectar habla válida, Jarvis utiliza `faster-whisper`.

Whisper transforma:

\[
Audio \rightarrow Text
\]

Ejemplo:

```text
audio waveform
      ↓
faster-whisper
      ↓
"open visual studio code"
```

El modelo se ejecuta localmente.

La transcripción resultante no se ejecuta directamente.

Primero atraviesa las capas de identidad e interpretación.

---

# 8. Speaker Recognition

Jarvis utiliza un modelo ECAPA-TDNN mediante SpeechBrain para obtener representaciones numéricas de identidad vocal.

En lugar de comparar directamente archivos WAV, cada grabación se transforma en un:

```text
speaker embedding
```

Formalmente:

\[
f(x)=v
\]

donde:

\[
v\in\mathbb{R}^{d}
\]

y `d` es la dimensión del embedding producido por el modelo.

Dos grabaciones de la misma persona deberían producir embeddings similares aunque el contenido hablado sea diferente.

Esto separa dos problemas:

```text
Whisper
"What was said?"

ECAPA
"Who said it?"
```

---

# 9. Voice Enrollment

Jarvis no utiliza una única grabación como identidad.

Durante:

```bash
make voice
```

se capturan múltiples muestras:

```text
sample_01.wav
sample_02.wav
sample_03.wav
...
sample_n.wav
```

Las frases utilizadas durante enrollment son diferentes para evitar construir el perfil alrededor de una única pronunciación.

Cada muestra genera un embedding:

\[
v_1,v_2,\ldots,v_n
\]

Estos vectores se apilan formando una matriz:

\[
E=
\begin{pmatrix}
v_1^T\\
v_2^T\\
\vdots\\
v_n^T
\end{pmatrix}
\]

por lo tanto:

\[
E\in\mathbb{R}^{n\times d}
\]

Cada fila representa una observación independiente de la voz registrada.

---

# 10. Embedding Normalization

Los embeddings se normalizan utilizando norma L2:

\[
\hat v =
\frac{v}{\|v\|_2}
\]

donde:

\[
\|v\|_2 =
\sqrt{
\sum_{i=1}^{d}v_i^2
}
\]

Después de normalizar:

\[
\|\hat v\|_2=1
\]

Esto permite comparar embeddings principalmente por su orientación en el espacio vectorial.

---

# 11. Voice Centroid

A partir de los embeddings registrados se calcula un centroide:

\[
c=
\frac{1}{n}
\sum_{i=1}^{n}v_i
\]

El centroide también se normaliza:

\[
\hat c=
\frac{c}{\|c\|}
\]

Este vector funciona como representación central del perfil vocal.

Conceptualmente:

```text
              v₂

        v₁          v₅

             ★ c

        v₄          v₃
```

Las muestras forman un cluster y `c` representa su centro.

---

# 12. Cosine Similarity

La similitud entre dos embeddings se mide mediante cosine similarity:

\[
similarity(a,b)=
\frac{a\cdot b}
{\|a\|\|b\|}
\]

Como los embeddings están normalizados:

\[
\|a\|=\|b\|=1
\]

entonces:

\[
similarity(a,b)=a\cdot b
\]

Por lo tanto, computacionalmente la comparación puede reducirse a un producto interno.

---

# 13. Speaker Verification

Cuando llega un nuevo comando:

```text
new audio
    ↓
ECAPA-TDNN
    ↓
embedding x
```

se calcula su similitud contra el perfil.

Primero puede compararse contra el centroide:

\[
s_c =
similarity(x,c)
\]

También pueden calcularse las similitudes contra cada muestra:

\[
s_i =
similarity(x,v_i)
\]

obteniendo:

\[
S=
(s_1,s_2,\ldots,s_n)
\]

A partir de estos valores pueden obtenerse:

\[
\mu =
\frac{1}{n}
\sum_{i=1}^{n}s_i
\]

y:

\[
\sigma =
\sqrt{
\frac{1}{n}
\sum_{i=1}^{n}(s_i-\mu)^2
}
\]

Estas métricas permiten observar qué tan consistentemente una nueva muestra se parece al perfil completo.

---

# 14. Verification Threshold

La decisión final utiliza un threshold:

\[
\tau
\]

Simplificadamente:

\[
similarity(x,c)\geq\tau
\Rightarrow ACCEPT
\]

\[
similarity(x,c)<\tau
\Rightarrow REJECT
\]

El threshold no representa una probabilidad.

Por ejemplo:

```text
score = 0.80
```

no significa:

```text
80% probability that this is the user
```

Es una medida geométrica de similitud entre embeddings.

El threshold debe calibrarse experimentalmente utilizando muestras positivas y negativas.

---

# 15. Enrollment Quality

Durante enrollment se analiza la consistencia interna del perfil.

Para cada embedding registrado:

\[
s_i =
similarity(v_i,c)
\]

Se calculan:

- similitud media;
- similitud mínima;
- similitud máxima;
- desviación estándar.

Un perfil consistente debería presentar embeddings relativamente próximos entre sí en el espacio vectorial.

La barra de progreso del enrollment puede utilizar tanto cantidad de muestras como estabilidad del perfil.

Por lo tanto:

```text
100% enrollment
```

no debería interpretarse simplemente como:

```text
10 / 10 WAV files
```

sino como la obtención de una cantidad suficiente de muestras con una consistencia aceptable.

---

# 16. Voice Profile Storage

El perfil se almacena en:

```text
~/.local/share/jarvis-assistant/voice/
```

Estructura:

```text
voice/
├── samples/
│   ├── 001.wav
│   ├── 002.wav
│   ├── 003.wav
│   └── ...
├── embeddings.npy
└── profile.json
```

`embeddings.npy` contiene la matriz:

\[
E\in\mathbb{R}^{n\times d}
\]

`profile.json` contiene metadata del perfil, por ejemplo:

```json
{
  "version": 1,
  "samples": 10,
  "mean_similarity": 0.82,
  "std_similarity": 0.04,
  "min_similarity": 0.74,
  "threshold": 0.65
}
```

Los valores mostrados son ilustrativos.

---

# 17. Semantic Intent Routing

Una vez que Whisper produjo una transcripción (y la identidad / sesión lo permiten), el texto pasa primero por un **router semántico**, no por el LLM.

Implementación actual:

```text
sentence-transformers/all-MiniLM-L6-v2
```

Cada intent conocido tiene ejemplos de frases. Jarvis calcula el embedding de la transcripción, lo compara con el centroide de cada intent (similaridad coseno) y solo acepta un match si:

1. el score supera un umbral (`INTENT_THRESHOLD`);
2. el margen respecto del segundo mejor intent es suficiente (`INTENT_MARGIN`).

Conceptualmente:

```text
"can you lock my computer"
          ↓
    IntentRouter.detect()
          ↓
         lock
```

Si la similitud es baja o ambigua, no hay match:

```text
"what about you bro?"
          ↓
    no local action
          ↓
      agent path
```

La regla de diseño es:

```text
Only bypass the LLM when confidence
in a known system command is high.
```

Esto evita interpretar conversación casual como comandos del sistema, y mantiene los intents rápidos / predecibles fuera del agente.

Los intents se definen en código (`INTENT_EXAMPLES` + `COMMANDS`). Agregar un comando nuevo para otro usuario o flujo de trabajo es, en la práctica:

1. ejemplos de frases en el router;
2. entrada en la allowlist (`argv` fijo);
3. respuesta TTS opcional.

---

# 18. Fast Path

Los comandos conocidos utilizan un fast path.

```text
Transcription
      ↓
Semantic Intent Router
      ↓
Known action
      ↓
Allowlist
      ↓
Action executor (subprocess)
```

Ejemplos actuales:

```text
lock / unlock computer
open terminal
open firefox
volume up / down
mute
help
```

Estos comandos no necesitan pasar por el LLM.

Esto reduce:

- latencia;
- consumo energético;
- uso de GPU;
- comportamiento no determinístico.

El LLM funciona como fallback para lenguaje abierto, preguntas y tareas que requieren tools — no como primera capa para cada interacción.

---

# 19. Action Allowlist

Las acciones disponibles se encuentran definidas explícitamente.

Conceptualmente:

```python
COMMANDS = {
    "unlock": {"argv": ["loginctl", "unlock-session"], "dangerous": True},
    "lock": {"argv": ["loginctl", "lock-session"], "dangerous": True},
    "terminal": {"argv": ["gnome-terminal"], "background": True},
    "firefox": {"argv": ["firefox"], "background": True},
    "volume_up": {"argv": ["wpctl", "set-volume", ...]},
    # ...
}
```

El texto generado por Whisper nunca se interpola directamente dentro de un shell.

Jarvis evita una arquitectura insegura como:

```text
Whisper
   ↓
"rm -rf ..."
   ↓
shell
```

En cambio:

```text
Whisper
   ↓
Intent Router
   ↓
Known intent
   ↓
Allowlist
   ↓
Known argv
   ↓
subprocess
```

El router produce una intención interna, no un comando shell arbitrario.

---

# 20. Local Agent

Cuando el Intent Router no encuentra un comando con suficiente confianza, Jarvis delega la interpretación a un agente local.

Actualmente el agente utiliza:

```text
Ollama
   +
qwen3:4b-instruct
```

El modelo **no** controla directamente la computadora ni el shell.

Sus responsabilidades incluyen:

- conversación natural;
- interpretación de lenguaje natural;
- resolución de referencias en la sesión;
- selección de tools;
- estructuración de argumentos;
- interpretación de resultados;
- generación de respuestas naturales.

Conceptualmente:

```text
User
 │
 ▼
"What is the weather in Buenos Aires?"
 │
 ▼
Qwen
 │
 ▼
weather(city="Buenos Aires")
```

O, para una tarea de escritorio:

```text
User
 │
 ▼
"Click the Spotify icon"
 │
 ▼
Qwen
 │
 ▼
computer_click_visual(...)
```

El modelo selecciona una capacidad conocida. La ejecución real continúa estando controlada por funciones Python registradas.

---

# 21. Agent Prompts

El comportamiento del agente se define mediante prompts externos.

Ejemplo:

```text
prompts/
├── system.txt
└── personality.txt
```

`system.txt` define:

- identidad del agente;
- reglas generales;
- uso de tools;
- comportamiento conversacional;
- restricciones.

`personality.txt` define:

- tono;
- estilo conversacional;
- humor;
- nivel de formalidad;
- forma de responder.

Los prompts se mantienen separados del código para permitir modificar el comportamiento del agente sin cambiar la lógica Python.

---

# 22. Tool Calling

El agente puede solicitar la ejecución de tools.

Una tool representa una capacidad externa controlada.

Ejemplo:

```text
User
 │
 ▼
"What's the weather in Buenos Aires?"
 │
 ▼
Qwen
 │
 ▼
{
    tool: "weather",
    city: "Buenos Aires"
}
```

Jarvis recibe la solicitud estructurada y busca la función correspondiente en el Tool Registry.

El modelo no ejecuta directamente la función.

---

# 23. Tool Registry

Las tools disponibles están registradas explícitamente.

Conceptualmente (resumen del registry actual):

```python
TOOLS = {
    # Information
    "weather": weather,
    "calendar_events": calendar_events,
    "web_search": web_search,

    # Desktop control
    "computer_find": computer_find,
    "computer_click": computer_click,
    "computer_type": computer_type,
    "computer_press": computer_press,
    "computer_scroll": computer_scroll,
    "computer_hotkey": computer_hotkey,
    "computer_click_visual": computer_click_visual,
    "computer_type_focused": computer_type_focused,
}
```

El flujo es:

```text
LLM
 │
 ▼
Structured tool call
 │
 ▼
Tool Registry
 │
 ▼
Known Python function
 │
 ▼
External service / desktop action
```

Esto evita permitir:

```text
LLM
 ↓
arbitrary Python
```

o:

```text
LLM
 ↓
arbitrary shell
```

Las capacidades del agente están delimitadas por las funciones registradas. Extender Jarvis para más tareas = agregar una función ahí (y documentarla en el prompt / metadata), no abrirle el sistema al modelo.

---

# 24. Weather Tool

La tool de clima consulta Open-Meteo (sin API key).

Conceptualmente:

```text
Qwen
 │
 │ weather(city="Buenos Aires")
 ▼
Weather Tool
 │
 ├── Geocoding API
 │
 ▼
Coordinates
 │
 ▼
Forecast API
 │
 ▼
Weather data
```

La respuesta estructurada vuelve al agente.

Ejemplo:

```text
{
    temperature: 10,
    conditions: "overcast",
    location: "Buenos Aires"
}
```

Luego Qwen transforma el resultado en una respuesta natural:

```text
"It's currently 10 degrees in Buenos Aires and overcast."
```

La tool obtiene los datos.

El modelo decide cómo expresarlos.

---

# 25. Calendar Tool

Jarvis puede integrar información proveniente de Google Calendar (OAuth, scope readonly).

Conceptualmente:

```text
User
 │
 ▼
"What do I have tomorrow?"
 │
 ▼
Qwen
 │
 ▼
Calendar Tool
 │
 ▼
Google Calendar
 │
 ▼
Events
 │
 ▼
Qwen
 │
 ▼
Natural response
```

El agente puede interpretar expresiones naturales como:

```text
today
tomorrow
next meeting
this afternoon
next Monday
```

y convertirlas en argumentos estructurados (`start` / `end` en ISO 8601) para la tool.

La interpretación lingüística pertenece al agente.

La consulta real al calendario pertenece a la tool.

---

# 26. Web Search Tool

Para información actual o desconocida, el agente puede usar búsqueda web.

Implementación actual:

```text
DuckDuckGo (ddgs)
```

Conceptualmente:

```text
User
 │
 ▼
"What's Emma Stone doing lately?"
 │
 ▼
Qwen
 │
 ▼
web_search(query="...")
 │
 ▼
title / url / snippet results
 │
 ▼
Qwen
 │
 ▼
Natural response
```

La tool no navega el escritorio ni ejecuta acciones: solo recupera resultados. El modelo resume y responde.

Esto complementa weather/calendar cuando la pregunta no cabe en una API fija.

---

# 27. Computer Control

Además de información, Jarvis puede actuar sobre el escritorio a través de tools de computer control.

La idea es cubrir tareas del día a día: abrir apps, clickear UI, tipear, scrollear, atajos — sin darle al LLM acceso libre al sistema.

## Capas

```text
Agent tool call
      │
      ▼
DesktopController
      │
      ├──────────────┐
      ▼              ▼
Accessibility    Vision (VLM)
(UI tree)        screenshot + locate
      │              │
      └──────┬───────┘
             ▼
        Mouse / keyboard
         (PyAutoGUI)
```

1. **Accessibility-first** — `computer_find` busca elementos por rol/nombre en el árbol de UI. Si encuentra un ID, `computer_click` / `computer_type` operan sobre ese elemento.
2. **Visual fallback** — cuando el árbol no alcanza (íconos del dock, UI sin a11y útil), `computer_click_visual` usa un modelo de visión local (`qwen3-vl`) sobre un screenshot para localizar y clickear.
3. **Input helpers** — `computer_press`, `computer_scroll`, `computer_hotkey`, `computer_type_focused` cubren teclado y foco sin reinventar cada interacción.

## Preferencia del prompt

El system prompt empuja este orden:

```text
Prefer computer_find → computer_click / computer_type

If not found and the target is visual:
  computer_click_visual(...)
```

Para un click visual simple no se espera que el modelo arme manualmente `locate` + `click_at`: `computer_click_visual` encapsula ese flujo.

## Por qué existe esta capa

El fast path (Intent Router + allowlist) es ideal para acciones fijas y seguras (`lock`, volumen, abrir terminal).

El computer control es para el resto: interactuar con apps concretas, UI dinámica y flujos multi-paso que no caben en un `argv` estático — manteniendo la ejecución detrás del registry.

---

# 28. Tool Result Loop

Una llamada a una tool normalmente requiere dos inferencias.

Primera inferencia:

```text
User
 ↓
Qwen
 ↓
Tool selection
```

Luego:

```text
Tool
 ↓
Result
```

Finalmente:

```text
Result
 ↓
Qwen
 ↓
Natural response
```

Pipeline completo:

```text
User
 │
 ▼
Qwen
 │
 ▼
Tool Call
 │
 ▼
Tool Registry
 │
 ▼
Tool
 │
 ▼
External API
 │
 ▼
Tool Result
 │
 ▼
Qwen
 │
 ▼
Final response
```

---

# 29. Conversation Sessions

Jarvis funciona mediante sesiones de conversación después del wake word.

Conceptualmente:

```text
"Hey Jarvis"
      ↓
Session starts
      ↓
command
      ↓
command
      ↓
conversation
      ↓
tool
      ↓
conversation
      ↓
"Goodbye Jarvis"
      ↓
Session ends
```

Además de la sesión conversacional, existe una **AuthSession** basada en speaker verification:

```text
First accepted voice check
      ↓
AuthSession refreshed
      ↓
Later turns in the timeout window
      ↓
Skip re-verification (unless dangerous)
```

- Timeout típico: unos minutos de inactividad.
- Acciones marcadas como `dangerous` (p. ej. unlock/lock) pueden forzar una re-verificación de voz aunque la sesión siga abierta.
- Decir goodbye cierra la sesión conversacional.

La arquitectura permite mantener estado conversacional durante una sesión.

Esto permite resolver referencias como:

```text
User:
"What's the weather in Buenos Aires?"

Jarvis:
"It's 10 degrees."

User:
"And tomorrow?"
```

El segundo mensaje puede interpretarse utilizando el contexto del primero.

La memoria de sesión es diferente de una memoria persistente.

```text
Session memory
    ↓
temporary conversational context
(+ recent actions / events)

Persistent memory
    ↓
information stored between sessions
```

Hoy la memoria útil es de sesión (sliding window de mensajes + eventos recientes). La memoria persistente entre sesiones no es el foco actual.

---

# 30. Conversation Context

El contexto conversacional puede representarse como una secuencia de mensajes:

```text
SYSTEM
USER
ASSISTANT
USER
ASSISTANT
...
```

Ejemplo:

```text
USER:
I'm tired today.

ASSISTANT:
Long day?

USER:
What did I tell you before?

ASSISTANT:
You said you were tired today.
```

El historial no debería crecer indefinidamente.

Una estrategia posible es mantener solamente los últimos `N` mensajes:

```text
Sliding Window
```

Por ejemplo:

```text
last 6-10 interactions
```

Para conversaciones más largas puede utilizarse posteriormente:

```text
summary
+
recent messages
```

Esto limita el tamaño del contexto enviado al modelo.

---

# 31. Text-to-Speech

Las respuestas de Jarvis se sintetizan utilizando Piper.

Pipeline:

```text
Response text
      ↓
TTS sanitization
      ↓
Piper
      ↓
Audio
      ↓
Speaker
```

El TTS se ejecuta localmente.

Esto permite que el agente responda verbalmente sin utilizar servicios externos de síntesis de voz.

---

# 32. TTS Sanitization

El texto generado por un LLM puede contener elementos que no deberían pronunciarse:

```text
emoji
Markdown
formatting symbols
```

Ejemplo:

```text
"I'm fine! 😊"
```

La interfaz puede conservar la respuesta original:

```text
[jarvis] I'm fine! 😊
```

mientras Piper recibe:

```text
I'm fine!
```

La sanitización pertenece a la capa TTS.

No debería modificar la respuesta original almacenada por el agente.

Conceptualmente:

```text
Agent response
      │
      ├──────────────→ logs / conversation
      │
      ▼
sanitize_for_tts()
      │
      ▼
Piper
```

---

# 33. Process Management

Jarvis puede ejecutarse en background mediante:

```bash
make start
```

El PID se almacena en:

```text
.jarvis.pid
```

Esto permite implementar:

```bash
make status
make stop
make restart
```

sin buscar arbitrariamente procesos del sistema.

Los logs se almacenan en:

```text
jarvis.log
```

y pueden observarse mediante:

```bash
make logs
```

---

# 34. Makefile Lifecycle

El Makefile define el lifecycle del proyecto.

```text
                 make setup
                     │
                     ▼
                 Environment
                     │
                     ▼
                  make voice
                     │
                     ▼
                Voice profile
                     │
                     ▼
                  make start
                     │
                     ▼
                    Jarvis
```

`check-setup` impide ejecutar comandos que requieren el entorno antes de completar la instalación.

`check-voice` impide iniciar Jarvis sin una identidad configurada.

Esto permite que el usuario normalmente no necesite manejar manualmente el virtualenv.

---

# 35. Security Model

Jarvis utiliza múltiples capas independientes.

```text
                    Audio
                      │
                      ▼
               Wake-word detection
                      │
                      ▼
                  RMS filter
                      │
                      ▼
                 WebRTC VAD
                      │
                      ▼
                   Whisper
                      │
                      ▼
             Speaker verification
             (+ AuthSession)
                      │
                      ▼
            Semantic Intent Router
                      │
              ┌───────┴────────┐
              │                │
              ▼                ▼
        Known command      Unknown input
              │                │
              ▼                ▼
          Allowlist         Local LLM
              │                │
              ▼                ▼
          subprocess       Tool Registry
                               │
                               ▼
                    Known functions
                    (APIs / computer)
```

La arquitectura mantiene una propiedad importante:

```text
Whisper does not control the shell.

Qwen does not control the shell.
Qwen does not move the mouse directly.
```

Los modelos producen información o intenciones estructuradas.

El código determinístico (allowlist + tool registry) controla qué operaciones pueden ejecutarse.

---

# 36. Security Boundaries

Existen diferentes niveles de confianza:

```text
Audio
  ↓
Untrusted

Whisper transcription
  ↓
Untrusted text

LLM output
  ↓
Untrusted structured intent

Tool Registry / Allowlist
  ↓
Trusted boundary

Known implementation
  ↓
Execution
```

Esto significa que una salida del modelo nunca debería interpretarse automáticamente como código ejecutable.

Ejemplo inseguro:

```text
LLM
 ↓
"sudo ..."
 ↓
shell
```

Ejemplo esperado:

```text
LLM
 ↓
tool="weather"
 ↓
Registry
 ↓
known weather()
```

---

# 37. Speaker Verification Security

Speaker verification reduce la posibilidad de aceptar comandos de otras personas.

Sin embargo, no debe considerarse un mecanismo criptográfico de autenticación.

Ataques posibles incluyen:

- grabaciones;
- reproducción de audio;
- voice cloning;
- modelos generativos de voz.

Por este motivo, operaciones especialmente sensibles pueden requerir mecanismos adicionales.

Conceptualmente:

```text
normal action
     ↓
speaker verification
     ↓
execute


sensitive action
     ↓
speaker verification
     ↓
additional confirmation
     ↓
execute
```

---

# 38. Performance Strategy

Jarvis intenta evitar utilizar modelos pesados cuando no son necesarios.

El pipeline utiliza capas progresivamente más costosas.

```text
RMS
 ↓
very cheap

WebRTC VAD
 ↓
cheap

Whisper
 ↓
more expensive

ECAPA
 ↓
more expensive (often skipped inside AuthSession)

Semantic Intent Router (MiniLM)
 ↓
cheap relative to LLM

Qwen
 ↓
expensive relative to router

Vision (computer locate)
 ↓
expensive, only when needed

External tools
 ↓
network dependent
```

Esto permite evitar inferencias innecesarias.

Ejemplo:

```text
keyboard noise
    ↓
VAD rejects
    ↓
STOP
```

No se ejecutan:

```text
Whisper
ECAPA
Qwen
```

Para un comando conocido:

```text
"lock my computer"
     ↓
Whisper
     ↓
ECAPA (if needed)
     ↓
Intent Router
     ↓
Allowlist action
```

Qwen tampoco es necesario.

---

# 39. Fast Path vs Slow Path

Jarvis tiene dos caminos principales.

## Fast Path

```text
Speech
 ↓
Whisper
 ↓
Identity / AuthSession
 ↓
Semantic Intent Router
 ↓
Allowlist action
```

Características:

```text
deterministic
fast
cheap
predictable
```

## Slow Path

```text
Speech
 ↓
Whisper
 ↓
Identity / AuthSession
 ↓
No intent match
 ↓
Qwen
 ↓
Conversation / Tools
 (weather, calendar, search, computer)
 ↓
Response
```

Características:

```text
flexible
natural language
tool capable
more computationally expensive
```

Esta separación permite utilizar un LLM local como última capa de interpretación sin depender de él para todas las acciones.

---

# 40. Current Stack

```text
Audio capture          sounddevice / soundfile
Wake word              openWakeWord
Voice activity         WebRTC VAD
Speech-to-text         faster-whisper
Speaker recognition    SpeechBrain / ECAPA-TDNN
Intent routing         sentence-transformers (MiniLM)
Local LLM              Ollama / qwen3:4b-instruct
Local vision           Ollama / qwen3-vl (computer locate)
Text-to-speech         Piper
Weather                Open-Meteo
Web search             DuckDuckGo (ddgs)
Calendar               Google Calendar API (optional)
Desktop input          PyAutoGUI
Numerical ops          NumPy
Process execution      subprocess (allowlist only)
Orchestration          Python / Make
```

---

# 41. Current Architecture Summary

La arquitectura actual puede resumirse como:

```text
                         ┌───────────────┐
                         │  Microphone   │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │ openWakeWord  │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │ RMS + WebRTC  │
                         │      VAD      │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │    Whisper    │
                         └───────┬───────┘
                                 │
                                 ▼
                         ┌───────────────┐
                         │ ECAPA + Auth  │
                         │    Session    │
                         └───────┬───────┘
                                 │
                                 ▼
                     ┌───────────────────────┐
                     │ Semantic Intent Router│
                     └───────────┬───────────┘
                                 │
                      ┌──────────┴──────────┐
                      │                     │
                      ▼                     ▼
               ┌─────────────┐       ┌─────────────┐
               │ Known Action│       │ Ollama/Qwen │
               └──────┬──────┘       └──────┬──────┘
                      │                     │
                      ▼                     ▼
               ┌─────────────┐       ┌─────────────┐
               │  Allowlist  │       │Tool Registry│
               └──────┬──────┘       └──────┬──────┘
                      │                     │
                      ▼              ┌──────┴───────┐
               ┌─────────────┐       │              │
               │   System    │       ▼              ▼
               │   Action    │   Info APIs     Computer
               └─────────────┘   (weather /    (a11y /
                                  calendar /    vision)
                                  search)
                                        │
                                        ▼
                                  ┌─────────────┐
                                  │    Qwen     │
                                  │  Response   │
                                  └──────┬──────┘
                                         │
                                         ▼
                                  ┌─────────────┐
                                  │    Piper    │
                                  │     TTS     │
                                  └─────────────┘
```

---

# 42. Customization

Jarvis está pensado para que otra persona lo haga propio sin rearmar el pipeline.

Los puntos de extensión naturales:

```text
config.json
  → nombre, ciudad, umbrales, voz TTS, modelo Whisper, timezone

prompts/system.txt + personality.txt
  → comportamiento, estilo, reglas de tools

INTENT_EXAMPLES + COMMANDS
  → comandos rápidos del sistema (allowlist)

TOOLS registry
  → nuevas capacidades del agente

Voice enrollment
  → identidad del usuario dueño
```

Ejemplos de personalización típica:

- cambiar personalidad / idioma de respuesta;
- agregar un comando fijo (`open my IDE`) al fast path;
- registrar una tool nueva (notas, home automation, API propia);
- ajustar umbrales de wake word / speaker / intent a tu ambiente;
- conectar (o no) Google Calendar.

La regla que se mantiene al customizar:

```text
New capability → explicit registry / allowlist entry
Never → free-form shell or arbitrary code from the model
```

---

# 43. Design Principle

La idea central de Jarvis es:

```text
Use the cheapest deterministic layer capable of solving the request.

Escalate to intelligence only when necessary.
```

Por lo tanto:

```text
Noise
→ VAD

Known system command
→ semantic intent router + allowlist

Natural language / ambiguity
→ local LLM

External information
→ tool (weather / calendar / search)

Desktop interaction
→ computer tools (a11y, then vision)

Natural response
→ local LLM

Speech output
→ Piper
```

El LLM funciona como una capa de razonamiento e interpretación.

No reemplaza las capas determinísticas de seguridad, autorización y ejecución.

Esto permite mantener Jarvis:

- local;
- personal;
- customizable;
- útil para muchas tareas;
- relativamente eficiente;
- controlado;
- conversacional.


# 44. Tests Execution
python3 -m tests.[file]