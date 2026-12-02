# Jarvis

Jarvis is a local-first assistant for the Linux desktop. Type in the terminal or say **Hey Jarvis** to chat and run supported desktop actions, such as opening Firefox or muting system audio. Speech recognition and the default language model run on your computer.

## Quick start

Start with **Chat** to try Jarvis without configuring a microphone. You can add voice later.

### 1. Check the requirements

| Requirement | What you need |
| --- | --- |
| Desktop | Ubuntu Linux. See [known limitations](KNOWN_LIMITATIONS.md) for desktop and session compatibility. |
| Build tools | GNU Make. If installing from source, also have Git and Go **1.24.2 or newer** on your PATH. |
| Python | `python3` should point to Python **3.13** with the `venv` module available. Setup creates and uses `.venv` automatically. |
| Model provider | [Ollama](https://ollama.com) for local inference, or a compatible cloud API. |
| Downloads | Internet access for dependencies and models on the first run. A GPU is optional and speeds up local inference. |

Choose a provider before you begin.

- **Local Ollama.** Install [Ollama for Linux](https://ollama.com/download/linux) and run `ollama list` to check that its service responds. If you run Ollama manually, start `ollama serve` in a separate terminal. The wizard defaults to `llama3.1:8b` and offers to download it if it is missing.
- **Cloud.** Have an API key and a model ID that supports tool calling. OpenAI and Groq have preset URLs. For another provider, have its HTTPS API base URL ready. On Ubuntu, install `libsecret-tools` and unlock your desktop keyring to save a key. If you provide `JARVIS_LLM_API_KEY` in the terminal environment instead, press Enter at the key prompt and keep it available when starting Jarvis. [Provider setup and privacy details](docs/CONFIGURATION.md#model-provider)

### 2. Install Jarvis

To install from source, run these commands.

```bash
git clone https://github.com/tomihq/jarvis.git
cd jarvis
make setup
```

If you already have a [prebuilt Linux bundle](docs/CONFIGURATION.md#prebuilt-linux-bundle), extract it and run `make setup` from the extracted directory.

1. Choose **Chat** for the shortest setup, **Voice + Chat** to speak and type, or **Voice** for hands-free use.
2. At **Model provider**, select **Local Ollama**, **OpenAI**, **Groq**, or **Cloud (custom HTTPS endpoint)**. The wizard sends a test message before saving the model. For cloud, it asks for consent first and accepts your API key without displaying it. During normal use, the selected cloud provider can receive conversation history, memory context, and tool results.
3. If you chose Voice, follow the prompts to check audio devices and record your voice samples.

If model verification fails, follow the error message and enter `y` to try again. Press Enter to pause. For Voice, choose **Retry** or **Finish later**. To continue a paused setup, rerun `make setup` and select the **Resume** option for your mode. If you selected Voice + Chat, you can use `make chat` while Voice enrollment is pending.

### 3. Try your first conversation

- **Chat or Voice + Chat** — Choose **Open chat** at the end of setup, or run `make chat` later. Type **“Hi Jarvis, what can you do?”** and press Enter. Startup shows the stage it is waiting for, including the intent model that may download on first launch.
- **Voice** — Choose **Start Jarvis** or run `make start` later. Once it is listening, say **“Hey Jarvis”**, then **“What's your name?”** to check microphone input, wake word, and playback. Run `make ui` to see the listening status and transcript.

Leave terminal chat with `/quit`. Jarvis keeps running in the background until you run `make stop`.

To try the setup again in a separate profile, stop the running instance first and run `JARVIS_PROFILE=prueba-setup make setup`. Reuse that prefix when running commands for the test profile, for example `JARVIS_PROFILE=prueba-setup ./bin/jarvis doctor`.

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
| The provider rejects your key | Confirm that the key belongs to the selected provider and has access to the chosen model. Retry from setup or open `./bin/jarvis config model` to replace it. |
| The cloud keyring is unavailable | Check that `libsecret-tools` is installed and that your desktop keyring is unlocked. If you use `JARVIS_LLM_API_KEY`, make sure it is available in the terminal that starts Jarvis. |
| Voice setup fails while installing PortAudio | Run `make system-deps` to install the system packages, then retry setup. |
| The model is unreachable | Run `./bin/jarvis doctor`. Add `--check-model` to send a synthetic message to the configured provider. This can count toward cloud usage. |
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
