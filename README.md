# Jarvis para Ubuntu — Plucky / Python 3.13

Asistente local para Ubuntu controlado por voz:

**`Hey Jarvis` → reconocimiento de voz → verificación de hablante → parser de comandos → acción permitida**

El procesamiento de voz se realiza localmente.

## Instalación

Cloná el proyecto y prepará el entorno:

```bash
make setup
```

Este comando:

- Crea automáticamente el entorno virtual `.venv`.
- Actualiza `pip`.
- Instala las dependencias de `requirements.txt`.

No es necesario activar manualmente el virtualenv.

## Uso

Iniciar Jarvis:

```bash
make start
```

Jarvis queda ejecutándose en segundo plano.

Primero decí:

> **Hey Jarvis**

Cuando Jarvis detecte la wake word, podés ejecutar comandos como:

> **Open Visual Studio Code**

> **Unlock my computer**

> **Shutdown the system**

## Comandos de Make

### Iniciar Jarvis

```bash
make start
```

### Detener Jarvis

```bash
make stop
```

### Reiniciar Jarvis

```bash
make restart
```

### Ver estado

```bash
make status
```

### Ver logs

```bash
make logs
```

### Ejecutar en foreground

Útil para desarrollo y debugging:

```bash
make run
```

### Instalar o actualizar dependencias

Si cambió `requirements.txt`:

```bash
make install
```

### Recrear el entorno

```bash
make clean
make setup
```

## Ejecución

Jarvis se ejecuta utilizando el Python del entorno virtual:

```text
.venv/bin/python
```

El `Makefile` abstrae el manejo del virtualenv, por lo que normalmente no es necesario ejecutar directamente:

```bash
source .venv/bin/activate
```

El flujo inicial es simplemente:

```bash
make setup
make start
```

Después, para el uso cotidiano:

```bash
make start
make stop
make restart
make status
make logs
```

## Interfaz visual

Con Jarvis corriendo, la UI web local queda en `http://127.0.0.1:8765` (WebSocket en `/ws`).

```bash
make start
make ui
```

Muestra un orbe con estados **Waiting / Listening / Thinking / Speaking** (estilo GPT Voice). Tocá el orbe para expandir el historial de la conversación. El micrófono sigue siendo el del demonio: la UI solo visualiza; no captura audio ni envía comandos de voz.

El panel **MEDIA // SPOTIFY** muestra la canción actual, progreso y botones previous / pause / next. Esos botones llaman a la Spotify Web API (no al LLM). Los mismos controles también funcionan por voz (“pause the song”, “next song”, …).

Para mantenerla siempre visible, usá la opción “always on top” de tu window manager.

## Spotify

Jarvis controla playback vía Spotify Web API (Premium requerido).

Por voz puede: qué está sonando, pausar/reanudar, siguiente/anterior, y
**buscar y reproducir** una canción (`spotify_play`, p.ej. “play Instant Crush”).

1. Creá una app en [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
2. Redirect URI: `http://127.0.0.1:8080/callback`
3. Guardá las credenciales:

```bash
mkdir -p ~/.config/jarvis-assistant
cat > ~/.config/jarvis-assistant/spotify-credentials.json <<'EOF'
{
  "client_id": "YOUR_CLIENT_ID",
  "client_secret": "YOUR_CLIENT_SECRET",
  "redirect_uri": "http://127.0.0.1:8080/callback"
}
EOF
```

4. Autorizá una vez:

```bash
make spotify-auth
```

Estado:

```bash
make spotify-status
```

Tiene que haber un dispositivo Spotify activo (app abierta / algo reproduciendo
al menos una vez); si no, la API no puede arrancar playback.
## Wake Word

Jarvis utiliza **openWakeWord 0.4.0** para detectar:

> **Hey Jarvis**

En el entorno utilizado por el proyecto, `pip` resuelve `openwakeword==0.4.0` con Python 3.13.

Esta versión incluye los modelos preentrenados dentro del paquete y utiliza `wakeword_model_paths`, por lo que el proyecto no necesita llamar a `download_models()`.

## Speech-to-Text

Una vez detectada la wake word, Jarvis utiliza **Whisper localmente** para convertir la voz a texto.

La transcripción obtenida se envía al parser de comandos, que intenta asociarla con una acción conocida.

## Acciones disponibles

Para listar las acciones soportadas:

```bash
.venv/bin/python jarvis.py --list-actions
```

Las acciones disponibles están definidas explícitamente por Jarvis y pueden incluir, entre otras:

- Desbloquear la sesión.
- Abrir aplicaciones.
- Silenciar o activar audio.
- Apagar el sistema.
- Finalizar la sesión con Jarvis.

## Logs

Jarvis escribe su salida en:

```text
jarvis.log
```

Podés seguir los logs en tiempo real con:

```bash
make logs
```

## PID

Cuando Jarvis se ejecuta en segundo plano, el proceso se registra en:

```text
.jarvis.pid
```

Esto permite que los comandos:

```bash
make status
make stop
make restart
```

puedan identificar la instancia actualmente en ejecución.

## Seguridad

Whisper, openWakeWord y la verificación de hablante corren localmente.

La transcripción reconocida **nunca se ejecuta directamente como un comando de shell**.

Jarvis únicamente puede ejecutar acciones definidas explícitamente en la allowlist de comandos.

El flujo es:

```text
Micrófono
   ↓
Hey Jarvis
   ↓
openWakeWord
   ↓
Whisper
   ↓
Verificación de hablante
   ↓
Parser de comandos
   ↓
Allowlist
   ↓
Acción
```

Esto evita que una transcripción arbitraria termine convirtiéndose directamente en código ejecutado por el sistema.

### Ejecución en start-up
Buscarlo como `ps aux | grep jarvis`