# Jarvis

Jarvis is a local-first assistant for the Linux desktop. Type in the terminal or say **Hey Jarvis** to chat and run supported desktop actions, such as opening Firefox or muting system audio. Speech recognition and the default language model run on your computer.

## Quick start

Start with **Chat** to try Jarvis without configuring a microphone. You can add voice later.

### 1. Check the requirements

| Requirement | What you need |
| --- | --- |
| Desktop | Ubuntu Linux. See [known limitations](KNOWN_LIMITATIONS.md) for desktop and session compatibility. |
| Build tools | Git, GNU Make, and Go **1.24.2 or newer** on your PATH. |
| Python | `python3` should point to Python **3.13** with the `venv` module available. Setup creates and uses `.venv` automatically. |
| Model provider | [Ollama](https://ollama.com) for local inference, or a compatible cloud API. |
| Downloads | Internet access for dependencies and models on the first run. A GPU is optional and speeds up local inference. |

Check the build tools with `git --version`, `make --version`, `go version`, and `python3 --version`. After installing Ollama, run `ollama list` to check that the service responds.

### 2. Install Jarvis

```bash
git clone https://github.com/tomihq/jarvis.git
cd jarvis
make setup
```

Choose **Chat** to type in the terminal, **Voice + Chat** to speak and type, or **Voice** for hands-free use. The voice options guide you through microphone recording and speaker enrollment.

For the local setup, choose **Local Ollama** and accept the default model. With Ollama running, download the model once.

```bash
ollama pull llama3.1:8b
```

If you chose a different local model, run the download command printed by setup. See [model configuration](docs/CONFIGURATION.md#model-provider) for cloud setup or to change providers later.

### 3. Try your first conversation

- **Chat or Voice + Chat** — Run `make chat`. It starts Jarvis if needed, waits for it, and opens the terminal chat. Type **“Hi Jarvis, what can you do?”** and press Enter. The first reply can take longer while the model loads.
- **Voice** — Run `make start` and wait for Jarvis to be ready. Say **“Hey Jarvis”**, then **“What's your name?”** after it starts listening. Run `make ui` if you want to see listening status and the transcript.

Leave terminal chat with `/quit`. Jarvis keeps running in the background until you run `make stop`.

## Everyday use

| I want to… | Run |
| --- | --- |
| Open terminal chat and start Jarvis if needed | `make chat` |
| Start Jarvis in the background | `make start` |
| Open the local HUD after starting Jarvis | `make ui` or visit `http://127.0.0.1:8765` |
| Add voice to a Chat installation | `make voice`, then `make restart` if Jarvis is running |
| Open capability settings | `make config` |
| Check whether Jarvis is running | `make status` |
| Restart or stop Jarvis | `make restart` or `make stop` |
| See what happened during startup | `make logs` |

See [configuration](docs/CONFIGURATION.md) for model providers, separate profiles, Spotify, and Google TV. Those integrations are optional.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| Setup cannot find Go or rejects your Go version | Check `go version`. The installer builds locally and requires Go 1.24.2 or newer. |
| Setup fails while creating `.venv` | Check `python3 --version` and install the matching Ubuntu `venv` package for your Python installation. Rerun `make setup`. |
| Voice setup fails while installing PortAudio | Run `make system-deps` to install the system packages, then retry setup. |
| Ollama is unreachable or the model is missing | Run `ollama list`. If it cannot connect, start your Ollama service, or run `ollama serve` in another terminal if you manage it manually. If the model is missing, run `ollama pull llama3.1:8b` for a fresh profile. For a custom profile, check the configured model with `.venv/bin/python -m jarvis_cli print-config`. |
| Startup takes too long or chat never opens | Check `make logs`. On first launch Jarvis may need to download the intent model, and Voice can take longer to load speech models. If the logs show startup is progressing, retry with `make chat CORE_READY_TIMEOUT=300` or `make start CORE_READY_TIMEOUT=300`. |

## How it works

The voice path runs wake-word detection, speech recognition, and speaker verification locally. Known intents go through an allowlist. Open-ended requests go to the configured model with typed tools. Jarvis passes desktop commands as explicit arguments and keeps transcripts out of the shell.

- [Architecture](TECHNICAL.md)
- [Local inference strategy](INFERENCE_STRATEGY.md)
- [Known limitations](KNOWN_LIMITATIONS.md)

## Contributing

We welcome bug fixes, documentation improvements, and features. To propose a feature, explain **who needs it, what problem they have today, and how we can verify it works**. Every feature pull request must include automated tests for the new behavior and list the checks that passed.

Read [how to contribute](CONTRIBUTING.md), [propose a feature](https://github.com/tomihq/jarvis/issues/new?template=feature.md), or [report a bug](https://github.com/tomihq/jarvis/issues/new?template=bug.md). See [Security](SECURITY.md) for private reports.

## License

Jarvis is available under the [MIT License](LICENSE).
