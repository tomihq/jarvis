"""Interactive model configuration for the active profile."""

from __future__ import annotations

import getpass
import os
import sys
import warnings
from urllib.parse import urlsplit

from agents.llm_keyring import store_key
from jarvis_cli.setup.capabilities import _read_config, _write_config

API_KEY_ENV = "JARVIS_LLM_API_KEY"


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


def configure_model() -> int:
    from config import MODEL, default_models_config

    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("Model setup requires an interactive terminal.", file=sys.stderr)
        return 2

    cfg = _read_config()
    defaults = default_models_config()
    models = cfg.get("models") or defaults
    previous = models.get("coordinator") or defaults["coordinator"]
    current = "2" if previous.get("provider") == "http_chat" else "1"

    try:
        print("\nModel provider\n  1. Local Ollama\n  2. Cloud (compatible chat completions API)")
        choice = input(f"Provider [{current}]: ").strip() or current
        if choice == "1":
            default_model = (previous.get("model") or MODEL) if current == "1" else MODEL
            model = input(f"Ollama model [{default_model}]: ").strip() or default_model
            binding = {"provider": "ollama", "model": model}
        elif choice == "2":
            endpoint = _cloud_endpoint(input("Provider HTTPS API base URL (including its API prefix): "))
            model = input("Provider model ID (must support tool calling): ").strip()
            if not model:
                raise ValueError("Enter a provider model ID.")
            binding = {"provider": "http_chat", "model": model, "base_url": endpoint}
            if os.environ.get(API_KEY_ENV, "").strip():
                prompt = f"API key (Enter to use {API_KEY_ENV}): "
            else:
                prompt = "API key (stored in the Linux keyring): "
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass(prompt).strip()
            if key:
                if not key.isascii() or not key.isprintable() or any(char.isspace() for char in key):
                    raise ValueError("The API key must contain printable ASCII characters without spaces.")
                store_key(endpoint, key)
                binding["api_key_keyring"] = True
            elif os.environ.get(API_KEY_ENV, "").strip():
                binding["api_key_env"] = API_KEY_ENV
            else:
                raise ValueError(f"Enter an API key or supply {API_KEY_ENV}.")
        else:
            raise ValueError("Choose 1 for Ollama or 2 for cloud.")

        specialists = models.setdefault("specialists", {})
        for role, default in defaults["specialists"].items():
            if role not in specialists or specialists[role] in (default, previous):
                specialists[role] = binding.copy()
        models["coordinator"] = binding
        cfg["models"] = models
        _write_config(cfg)
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print("\nModel setup cancelled or secure input unavailable.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Model setup failed: {exc}", file=sys.stderr)
        return 1

    print(f"Model configured: {model}")
    if choice == "1":
        print(f"With Ollama running, ensure the model is downloaded: ollama pull {model}")
    return 0
