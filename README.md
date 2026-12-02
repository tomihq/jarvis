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

If you have a [prebuilt Linux bundle](docs/CONFIGURATION.md#prebuilt-linux-bundle), you can use it with Make and Python without building Go clients.

### 2. Install Jarvis

```bash
git clone https://github.com/tomihq/jarvis.git
cd jarvis
make setup
```

1. Choose **Chat** for the shortest setup, **Voice + Chat** to speak and type, or **Voice** for hands-free use.
2. Choose a model provider. **Local Ollama** checks the service and offers to download the model if needed. **OpenAI**, **Groq**, and **Custom cloud** use an API key and check the model with a synthetic request. See [model configuration](docs/CONFIGURATION.md#model-provider).
3. For Voice, check your input and output devices, then follow the prompts to enroll your voice.

If you stop midway, run `make setup` again and choose **Resume**. If you selected Voice + Chat, Chat is available even if you leave Voice enrollment for later.

### 3. Try your first conversation

- **Chat or Voice + Chat** — Choose **Open chat** at the end of setup, or run `make chat` later. Type **“Hi Jarvis, what can you do?”** and press Enter. Startup shows the stage it is waiting for, including the intent model that may download on first launch.
- **Voice** — Choose **Start Jarvis** or run `make start` later. Once it is listening, say **“Hey Jarvis”**, then **“What's your name?”** to check microphone input, wake word, and playback. Run `make ui` to see the listening status and transcript.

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
| Diagnose setup, model access, or audio | `./bin/jarvis doctor` |
| Restart or stop Jarvis | `make restart` or `make stop` |
| See what happened during startup | `make logs` |

See [configuration](docs/CONFIGURATION.md) for model providers, separate profiles, Spotify, and Google TV. Those integrations are optional.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| Setup cannot find Go or rejects your Go version | Check `go version`. The installer builds locally and requires Go 1.24.2 or newer. |
| Setup fails while creating `.venv` | Check `python3 --version` and install the matching Ubuntu `venv` package for your Python installation. Rerun `make setup`. |
| Voice setup fails while installing PortAudio | Run `make system-deps` to install the system packages, then retry setup. |
| The model is unreachable | Run `./bin/jarvis doctor`. Use `--check-model` to send a synthetic message to the configured provider. If you need to change providers or model settings, use `./bin/jarvis config model`. |
| Startup takes too long or chat never opens | Check the reported startup stage and run `make logs`. If startup is still progressing, retry with `make chat CORE_READY_TIMEOUT=300` or `make start CORE_READY_TIMEOUT=300`. |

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
