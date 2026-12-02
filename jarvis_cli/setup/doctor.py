"""Checks for the runtime, configured model, and enabled capabilities."""

from importlib.util import find_spec
import sys

from agents.llm_client import coordinator_model_ref
from agents.model_router import _load_api_key
from jarvis_cli.setup.capabilities import _read_config
from jarvis_cli.setup.model import _verify_cloud_model, _verify_local_model
from jarvis_cli.setup.progress import setup_progress
from jarvis_cli.setup.voice import check_audio_devices


def run_doctor(*, check_model: bool = False) -> int:
    from config import MODEL, PROFILE_ID, VOICE_EMBEDDINGS, VOICE_PROFILE

    print(f"Jarvis doctor · profile {PROFILE_ID}")
    progress = setup_progress()
    missing = [name for name in ("ollama", "sentence_transformers", "websockets") if not find_spec(name)]
    if not progress["core_ready"]:
        print("✗ Core setup is incomplete. Run make setup.")
        return 1
    if missing:
        print("✗ Core packages are missing. Run .venv/bin/python -m jarvis_cli setup core.")
        return 1
    print("✓ Core is installed")

    ok = True
    if progress["mode"]:
        print("○ Setup is paused. Run make setup to resume.")
        ok = False
    for mode in ("chat", "voice"):
        label = mode.capitalize()
        print(f"{label}: {'enabled' if progress[f'{mode}_enabled'] else 'disabled'}")
    if not any(progress[f"{mode}_enabled"] for mode in ("chat", "voice")):
        print("✗ Enable Chat or Voice with make setup.")
        ok = False

    ref = coordinator_model_ref(_read_config(), fallback=MODEL)
    try:
        if ref.provider == "ollama":
            _verify_local_model(ref.model, check_response=check_model)
            print("✓ Ollama responded" if check_model else "✓ Ollama is reachable and the model is installed")
        elif ref.provider == "http_chat" and ref.base_url:
            if not (ref.api_key_keyring or ref.api_key_env):
                # Explicit HTTP endpoints without credentials are supported by the runtime.
                key = None
            else:
                key = _load_api_key(ref, ref.base_url)
            if check_model:
                _verify_cloud_model(ref.base_url, ref.model, key)
                print("✓ Configured HTTP model responded")
            else:
                print("✓ HTTP model configuration available. Use --check-model for a live request.")
        else:
            raise ValueError("Choose a provider in jarvis config model.")
    except (ImportError, RuntimeError, ValueError) as exc:
        print(f"✗ Model: {exc}", file=sys.stderr)
        ok = False

    if progress["voice_enabled"]:
        try:
            check_audio_devices()
            if not VOICE_PROFILE.is_file() or not VOICE_EMBEDDINGS.is_file():
                raise RuntimeError("Voice profile missing. Run make voice.")
            print("✓ Default audio devices and voice profile are available")
        except RuntimeError as exc:
            print(f"✗ Voice: {exc}", file=sys.stderr)
            ok = False
    return 0 if ok else 1
