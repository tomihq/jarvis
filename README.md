# Jarvis para Ubuntu — Plucky / Python 3.13

Asistente local: **wake word `Hey Jarvis` → Whisper local → parser de comandos → acción permitida**.

## Instalación

```bash
./install.sh
source .venv/bin/activate
python voice_unlock.py --once --dry-run
```

Primero decí **Hey Jarvis**. Cuando aparezca la detección, decí por ejemplo **unlock my computer**.

## Por qué usa openWakeWord 0.4.0

En el entorno reportado, `pip` resuelve `openwakeword==0.4.0` con Python 3.13. Esa versión ya incluye los modelos preentrenados dentro del paquete y usa `wakeword_model_paths`, por lo que este proyecto no llama a `download_models()`.

## Acciones

```bash
python voice_unlock.py --list-actions
```

## Seguridad

Whisper y openWakeWord corren localmente. El parser sólo ejecuta acciones incluidas explícitamente en la allowlist de `COMMANDS`; la transcripción nunca se ejecuta como shell arbitrario.
