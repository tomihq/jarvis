"""Interactive model configuration for the active profile."""

from __future__ import annotations

import getpass
import os
import shlex
import shutil
import subprocess
import sys
import warnings
from http.client import HTTPException
from urllib.parse import urlsplit

from agents.http_chat import HttpChatClient, HttpChatStatusError
from agents.llm_client import LLMClient, ModelCredentialsError
from agents.llm_keyring import store_key
from jarvis_cli.setup.capabilities import _read_config, _write_config

API_KEY_ENV = "JARVIS_LLM_API_KEY"
CLOUD_PRESETS = {
    "3": ("OpenAI", "https://api.openai.com/v1"),
    "4": ("Groq", "https://api.groq.com/openai/v1"),
}
TEST_MESSAGE = [{"role": "user", "content": "Reply with OK. No tool is needed."}]
TEST_TOOLS = [{
    "type": "function",
    "function": {
        "name": "setup_check",
        "description": "An unused tool to check whether the model accepts tool definitions.",
        "parameters": {"type": "object", "properties": {}},
    },
}]


def _cloud_endpoint(value: str) -> str:
    endpoint = value.strip().rstrip("/")
    url = urlsplit(endpoint)
    if (
        url.scheme != "https" or not url.hostname
        or url.username is not None or url.password is not None
        or "?" in endpoint or "#" in endpoint
        or any(char.isspace() for char in endpoint)
    ):
        raise ValueError("Use the provider's HTTPS API base URL, without credentials or query parameters.")
    return endpoint


def _verify_response(client: LLMClient, model: str) -> None:
    response = client.chat(TEST_MESSAGE, model=model, tools=TEST_TOOLS)
    if not response.message.content.strip():
        raise ValueError("Empty chat response")


def _verify_cloud_model(endpoint: str, model: str, key: str | None) -> None:
    client = HttpChatClient(base_url=endpoint, api_key=key, timeout=60.0)
    try:
        _verify_response(client, model)
    except ModelCredentialsError as exc:
        if exc.status == 403:
            raise RuntimeError(
                "The provider returned HTTP 403. Check your API project permissions "
                "and access to this model."
            ) from None
        raise RuntimeError(
            "The provider rejected the API key (HTTP 401). Check your credentials."
        ) from None
    except HttpChatStatusError as exc:
        hint = {
            400: "Check the model ID and whether it supports tool calls on this endpoint.",
            404: "Check the provider URL, model ID, and whether your project can use it.",
            429: "Check your API billing, available credits, and rate limits before retrying.",
        }.get(exc.status, "Check the provider status and retry.")
        raise RuntimeError(f"The provider returned HTTP {exc.status}. {hint}") from None
    except TimeoutError:
        raise RuntimeError("The model verification request timed out. Check your connection and retry.") from None
    except (OSError, HTTPException, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        raise RuntimeError(
            "Could not verify the model. Check the provider URL, model ID, "
            "connection, and tool-calling support."
        ) from None


def _ollama_model_available(model: str) -> bool:
    import httpx
    import ollama

    try:
        ollama.Client(timeout=5.0).show(model)
    except ollama.ResponseError as exc:
        if exc.status_code == 404:
            return False
        hint = "Check the model name and Ollama service configuration."
        raise RuntimeError(hint) from None
    except (ConnectionError, httpx.RequestError):
        hint = ("Start the service with ollama serve, then retry."
                if shutil.which("ollama")
                else "Install Ollama from https://ollama.com/download/linux and start its service.")
        raise RuntimeError(f"Could not reach Ollama. {hint}") from None
    return True


def _verify_local_model(model: str, *, offer_download: bool = False, check_response: bool = True) -> None:
    import httpx
    import ollama

    if not model or model.startswith("-") or any(char.isspace() for char in model):
        raise ValueError("Enter a valid Ollama model name.")
    if not _ollama_model_available(model):
        command = ["ollama", "pull", model]
        if not offer_download or not shutil.which("ollama") or not _confirm(
            f"Download {model} now? Model downloads can be several GB."
        ):
            raise RuntimeError(f"Model is missing. Run {shlex.join(command)} and retry.")
        try:
            subprocess.run(command, check=True)
        except (OSError, subprocess.CalledProcessError):
            raise RuntimeError("Ollama download failed. Check the model name, network, and disk space.") from None
    if check_response:
        from config import CTX_LENGTH, MODEL_KEEP_ALIVE

        print("Checking Ollama. The first model load can take a minute…")
        try:
            response = ollama.Client(timeout=120.0).chat(
                model=model, messages=TEST_MESSAGE, tools=TEST_TOOLS,
                options={"num_ctx": CTX_LENGTH}, keep_alive=MODEL_KEEP_ALIVE,
            )
            if not response.message.content.strip():
                raise ValueError("Empty chat response")
        except (ConnectionError, httpx.RequestError, ollama.ResponseError, ValueError, AttributeError):
            raise RuntimeError(
                "Ollama could not complete the test. Check that the model supports tools "
                "and can load with the available memory."
            ) from None


def _confirm(prompt: str) -> bool:
    return input(f"{prompt} [y/N]: ").strip().lower() in ("y", "yes")


def configure_model() -> int:
    from config import MODEL, default_models_config

    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("Model setup requires an interactive terminal.", file=sys.stderr)
        return 2

    cfg = _read_config()
    defaults = default_models_config()
    models = cfg.get("models") or defaults
    previous = models.get("coordinator") or defaults["coordinator"]
    previous_url = previous.get("base_url")
    current = "1"
    if previous.get("provider") == "http_chat":
        current = next(
            (choice for choice, (_, url) in CLOUD_PRESETS.items() if url == previous_url),
            "2",
        )

    try:
        print("\nModel provider\n  1. Local Ollama (no API key)\n  2. Cloud (custom HTTPS endpoint)")
        for choice, (label, _) in CLOUD_PRESETS.items():
            print(f"  {choice}. {label} (cloud)")
        choice = input(f"Provider [{current}]: ").strip() or current
        if choice == "1":
            default_model = (previous.get("model") or MODEL) if current == "1" else MODEL
            model = input(f"Ollama model [{default_model}]: ").strip() or default_model
            binding = {"provider": "ollama", "model": model}
            _verify_local_model(model, offer_download=True)
        elif choice == "2" or choice in CLOUD_PRESETS:
            print(
                "Cloud sends conversation messages, history, profile and memory context, "
                "and tool results to your chosen provider. This setup sends one synthetic "
                "message to verify the connection."
            )
            if not _confirm("Continue with cloud setup?"):
                print("Cloud setup cancelled.")
                return 1
            if choice in CLOUD_PRESETS:
                _, endpoint = CLOUD_PRESETS[choice]
                print(f"API endpoint: {endpoint}")
            else:
                endpoint = _cloud_endpoint(input("Provider HTTPS API base URL (including its API prefix): "))
            previous_model = previous.get("model") if endpoint == previous_url else None
            suggested = f" [{previous_model}]" if previous_model else ""
            model = input(f"Provider model ID with tool support{suggested}: ").strip() or previous_model
            if not model:
                raise ValueError("Enter a provider model ID.")
            binding = {"provider": "http_chat", "model": model, "base_url": endpoint}
            env_key = os.environ.get(API_KEY_ENV, "").strip()
            if env_key:
                prompt = f"API key (Enter to use {API_KEY_ENV}): "
            else:
                prompt = "API key (stored in the Linux keyring): "
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass(prompt).strip()
            if key:
                if not key.isascii() or not key.isprintable() or any(char.isspace() for char in key):
                    raise ValueError("The API key must contain printable ASCII characters without spaces.")
                binding["api_key_keyring"] = True
            elif env_key:
                binding["api_key_env"] = API_KEY_ENV
            else:
                raise ValueError(f"Enter an API key or supply {API_KEY_ENV}.")
            print("Checking the cloud model with a synthetic message (up to 60 seconds)…")
            if key and shutil.which("secret-tool") is None:
                raise RuntimeError("Install libsecret-tools or use JARVIS_LLM_API_KEY.")
            _verify_cloud_model(endpoint, model, key or env_key)
            if key:
                store_key(endpoint, key)
        else:
            raise ValueError("Choose a provider from the list.")

        specialists = models.setdefault("specialists", {})
        for role, default in defaults["specialists"].items():
            if role not in specialists or specialists[role] in (default, previous):
                specialists[role] = binding.copy()
        models["coordinator"] = binding
        cfg["models"] = models
        if pending := cfg.get("initial_setup"):
            pending["model_verified"] = True
        _write_config(cfg)
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print("\nModel setup cancelled or secure input unavailable.", file=sys.stderr)
        return 1
    except ImportError:
        print("Model setup cannot find its dependencies. Run ./bin/jarvis doctor.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Model setup failed: {exc}", file=sys.stderr)
        return 1

    print(f"Model verified and saved: {model}")
    return 0
