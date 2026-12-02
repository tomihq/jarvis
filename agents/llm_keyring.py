"""Store provider credentials in the Linux desktop keyring."""

import subprocess


def _run(action: str, endpoint: str, *, key: str | None = None) -> str:
    from config import DATA_DIR

    command = ["secret-tool", action]
    if action == "store":
        command.append("--label=JARVIS model API key")
    command.extend((
        "application", "jarvis-assistant",
        "profile", str(DATA_DIR),
        "endpoint", endpoint,
    ))
    try:
        result = subprocess.run(
            command, input=key or "", text=True, capture_output=True, timeout=30,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(
            "Cannot access the Linux keyring. Check that secret-tool and an "
            "unlocked Secret Service are available, or use JARVIS_LLM_API_KEY."
        ) from None
    return result.stdout.strip()


def store_key(endpoint: str, key: str) -> None:
    _run("store", endpoint, key=key)


def load_key(endpoint: str) -> str:
    key = _run("lookup", endpoint)
    if not key:
        raise RuntimeError("Model API key missing. Run jarvis config model again.")
    return key
