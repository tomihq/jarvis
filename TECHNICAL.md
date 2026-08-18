# Jarvis — Technical Documentation

Este documento describe la arquitectura interna de Jarvis, incluyendo procesamiento de audio, wake-word detection, speech-to-text, speaker verification, perfiles de voz y ejecución segura de acciones.

---

# 1. Arquitectura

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
Audio recording
    │
    ├───────────────┐
    ▼               ▼
Whisper          ECAPA-TDNN
    │               │
    ▼               ▼
Transcription    Speaker embedding
    │               │
    │               ▼
    │          Voice verification
    │               │
    └───────┬───────┘
            ▼
      Command parser
            │
            ▼
         Allowlist
            │
            ▼
      Action executor
```

El sistema separa deliberadamente:

1. reconocimiento de contenido;
2. reconocimiento de identidad;
3. interpretación del comando;
4. autorización;
5. ejecución.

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

La duración de la grabación de comandos se determina dinámicamente mediante detección de silencio.

Se calcula la energía RMS de bloques pequeños:

\[
RMS =
\sqrt{
\frac{1}{N}
\sum_{i=1}^{N}x_i^2
}
\]

Cuando la energía permanece debajo del threshold durante un intervalo determinado, Jarvis considera terminada la frase.

---

# 3. Wake Word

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

---

# 4. Speech-to-Text

Después de la activación, el audio se procesa utilizando `faster-whisper`.

Whisper transforma:

\[
Audio \rightarrow Text
\]

Ejemplo:

```text
audio waveform
      ↓
Whisper
      ↓
"open visual studio code"
```

El modelo se ejecuta localmente.

---

# 5. Speaker Recognition

Jarvis utiliza un modelo ECAPA-TDNN mediante SpeechBrain para obtener representaciones numéricas de la identidad vocal.

En lugar de comparar directamente archivos WAV, cada grabación se transforma en un **speaker embedding**.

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

---

# 6. Voice Enrollment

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

# 7. Normalización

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

# 8. Voice Centroid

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

# 9. Cosine Similarity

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

# 10. Speaker Verification

Cuando llega un nuevo comando:

```text
new audio
    ↓
ECAPA-TDNN
    ↓
embedding x
```

se calcula su similitud contra el perfil.

Primero contra el centroide:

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

# 11. Verification Threshold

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

Por ejemplo, un score `0.80` **no significa 80% de probabilidad de que sea el usuario**.

Es una medida geométrica de similitud entre embeddings.

El threshold debe calibrarse experimentalmente utilizando muestras positivas y negativas.

---

# 12. Enrollment Quality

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

# 13. Voice Profile Storage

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

Los valores mostrados son ilustrativos; el threshold real debe calibrarse.

---

# 14. Command Parsing

Una vez que:

1. Whisper produjo una transcripción;
2. speaker verification aceptó la identidad;

la transcripción pasa al parser.

El parser intenta primero coincidencias exactas o parciales y posteriormente fuzzy matching.

Ejemplo:

```text
"open visual studio code"
           ↓
         vscode
```

El parser produce una intención interna, no un comando shell.

---

# 15. Action Allowlist

Las acciones disponibles se encuentran definidas explícitamente.

Conceptualmente:

```python
COMMANDS = {
    "vscode": {...},
    "terminal": {...},
    "volume_up": {...}
}
```

El texto generado por Whisper nunca se interpola directamente dentro de un shell.

Esto evita una arquitectura insegura como:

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

---

# 16. Process Management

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

---

# 17. Makefile Lifecycle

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

---

# 18. Security Model

La arquitectura aplica varias capas independientes:

```text
                Audio
                  │
                  ▼
          Wake-word detection
                  │
                  ▼
               Whisper
                  │
                  ▼
        Speaker verification
                  │
                  ▼
          Command parsing
                  │
                  ▼
             Allowlist
                  │
                  ▼
          Action execution
```

Speaker verification reduce la posibilidad de aceptar comandos de otras personas, pero **no debe considerarse un mecanismo criptográfico de autenticación**.

Una grabación, voice cloning u otros ataques pueden requerir defensas adicionales.

Las operaciones sensibles deberían poder exigir mecanismos adicionales de confirmación.

---

# 19. Current Stack

```text
Audio capture        sounddevice
Audio files          soundfile
Wake word            openWakeWord
Speech-to-text       faster-whisper
Speaker recognition  SpeechBrain / ECAPA-TDNN
Numerical operations NumPy
Process execution    subprocess
Orchestration        Python / Make
```

---

# 20. Future Architecture

La arquitectura permite agregar posteriormente herramientas y un agente local sin modificar las capas inferiores:

```text
                     ┌── Google Calendar
                     ├── Gmail
                     ├── Files
                     ├── System
                     └── Other tools
                            ▲
                            │
Audio → STT → Identity → Agent
                            │
                            ▼
                       Tool Registry
                            │
                            ▼
                         Actions
```

Un LLM local podría utilizarse para interpretar lenguaje natural y seleccionar herramientas.

La autorización y ejecución de esas herramientas debería continuar estando controlada por código determinístico, no directamente por el modelo.