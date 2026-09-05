# Jarvis — Technical Documentation

Este documento describe la arquitectura interna de Jarvis, incluyendo procesamiento de audio, wake-word detection, voice activity detection, speech-to-text, speaker verification, perfiles de voz, routing determinístico, agente local, tools, text-to-speech y ejecución segura de acciones.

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
    └──────────┬───────────┘
               │
               ▼
      Deterministic Router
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
                  ┌────┼─────┐
                  │    │     │
                  ▼    ▼     ▼
               Weather Calendar ...
                  │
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
5. interpretación determinística;
6. interpretación mediante LLM;
7. selección controlada de tools;
8. autorización;
9. ejecución;
10. generación de respuesta;
11. síntesis de voz.

Esta separación permite que cada capa tenga una responsabilidad específica.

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

Una vez iniciada una frase, Jarvis continúa analizando frames.

La grabación termina cuando se cumplen dos condiciones:

```text
minimum speech duration reached

AND

silence duration >= silence_seconds
```

El silencio se interpreta utilizando las señales acústicas y el resultado del VAD.

Conceptualmente:

```text
speech
speech
speech
speech
silence
silence
silence
...
    │
    ▼
silence_seconds reached
    │
    ▼
End of speech
```

Esto permite capturar frases completas sin utilizar una duración fija.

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

# 17. Deterministic Routing

Una vez que:

1. Whisper produjo una transcripción;
2. speaker verification aceptó la identidad;

la transcripción pasa primero por el router determinístico.

Conceptualmente:

```text
"open visual studio code"
          ↓
    parse_command()
          ↓
       vscode
```

El parser intenta asociar la transcripción con acciones conocidas.

Puede utilizar:

- coincidencias exactas;
- aliases;
- fuzzy matching.

Sin embargo, desde la incorporación del agente local, el fuzzy matching tiene una función más conservadora.

Antes:

```text
Try to understand almost anything
using fuzzy matching.
```

Ahora:

```text
Only bypass the LLM when confidence
in a deterministic command is high.
```

Por ejemplo:

```text
"open visual studio code"

→ vscode
→ high confidence
→ deterministic path
```

Mientras que:

```text
"what about you bro?"

→ low confidence
→ agent path
```

Esto evita interpretar conversación casual como comandos del sistema.

---

# 18. Fast Path

Los comandos conocidos utilizan un fast path.

```text
Transcription
      ↓
Deterministic parser
      ↓
Known action
      ↓
Allowlist
      ↓
Action executor
```

Ejemplos:

```text
open vscode
lock computer
volume up
mute
open terminal
```

Estos comandos no necesitan pasar por el LLM.

Esto reduce:

- latencia;
- consumo energético;
- uso de GPU;
- comportamiento no determinístico.

El LLM funciona como fallback, no como primera capa para cada interacción.

---

# 19. Action Allowlist

Las acciones disponibles se encuentran definidas explícitamente.

Conceptualmente:

```python
COMMANDS = {
    "vscode": {...},
    "terminal": {...},
    "volume_up": {...},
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
Parser
   ↓
Known intent
   ↓
Allowlist
   ↓
Known argv
   ↓
subprocess
```

El parser produce una intención interna, no un comando shell arbitrario.

---

# 20. Local Agent

Cuando el router determinístico no encuentra un comando con suficiente confianza, Jarvis delega la interpretación a un agente local.

Actualmente el agente utiliza:

```text
Ollama
   +
Qwen3 0.6B
```

El objetivo del modelo no es controlar directamente la computadora.

Sus responsabilidades incluyen:

- conversación natural;
- interpretación de lenguaje natural;
- resolución de referencias;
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

El modelo selecciona una capacidad conocida, pero la ejecución real continúa estando controlada por código Python.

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

Conceptualmente:

```python
TOOLS = {
    "weather": weather,
    "calendar_events": calendar_events,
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
External service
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

Las capacidades del agente están delimitadas por las funciones registradas.

---

# 24. Weather Tool

La tool de clima consulta Open-Meteo.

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

Jarvis puede integrar información proveniente de Google Calendar.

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

y convertirlas en argumentos estructurados para la tool.

La interpretación lingüística pertenece al agente.

La consulta real al calendario pertenece a la tool.

---

# 26. Tool Result Loop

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

# 27. Conversation Sessions

Jarvis funciona mediante sesiones.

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

Persistent memory
    ↓
information stored between sessions
```

La memoria persistente no es necesaria para mantener una conversación dentro de una única sesión.

---

# 28. Conversation Context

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

# 29. Text-to-Speech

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

# 30. TTS Sanitization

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

# 31. Process Management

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

# 32. Makefile Lifecycle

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

# 33. Security Model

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
                      │
                      ▼
            Deterministic router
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
```

La arquitectura mantiene una propiedad importante:

```text
Whisper does not control the shell.

Qwen does not control the shell.
```

Los modelos producen información o intenciones.

El código determinístico controla qué operaciones pueden ejecutarse.

---

# 34. Security Boundaries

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

# 35. Speaker Verification Security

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

# 36. Performance Strategy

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
more expensive

Deterministic parser
 ↓
very cheap

Qwen
 ↓
expensive relative to parser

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
"open vscode"
     ↓
Whisper
     ↓
ECAPA
     ↓
Parser
     ↓
Action
```

Qwen tampoco es necesario.

---

# 37. Fast Path vs Slow Path

Jarvis tiene dos caminos principales.

## Fast Path

```text
Speech
 ↓
Whisper
 ↓
Identity
 ↓
Known command
 ↓
Action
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
Identity
 ↓
No deterministic match
 ↓
Qwen
 ↓
Conversation / Tool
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

Esta separación permite utilizar un LLM pequeño como última capa de interpretación sin depender de él para todas las acciones.

---

# 38. Current Stack

```text
Audio capture          sounddevice
Audio files            soundfile
Wake word              openWakeWord
Voice activity         WebRTC VAD
Speech-to-text         faster-whisper
Speaker recognition    SpeechBrain / ECAPA-TDNN
Local LLM              Ollama / Qwen3 0.6B
Text-to-speech         Piper
Weather                 Open-Meteo
Numerical operations   NumPy
Process execution      subprocess
Orchestration          Python / Make
```

---

# 39. Current Architecture Summary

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
                         │     ECAPA     │
                         │   Identity    │
                         └───────┬───────┘
                                 │
                                 ▼
                     ┌───────────────────────┐
                     │ Deterministic Router  │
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
                      ▼                     ▼
               ┌─────────────┐       ┌─────────────┐
               │   System    │       │External APIs│
               │   Action    │       └──────┬──────┘
               └─────────────┘              │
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

# 40. Design Principle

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
→ deterministic parser

Natural language / ambiguity
→ local LLM

External information
→ tool

Natural response
→ local LLM

Speech output
→ Piper
```

El LLM funciona como una capa de razonamiento e interpretación.

No reemplaza las capas determinísticas de seguridad, autorización y ejecución.

Esto permite mantener Jarvis:

- local;
- rápido;
- extensible;
- relativamente eficiente;
- controlado;
- conversacional.


# 41. Tests Execution
python3 -m tests.[file]