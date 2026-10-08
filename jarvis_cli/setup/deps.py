"""Base / voice dependency installation helpers."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


class SetupError(Exception):
    """Typed failure for Go Retry/Cancel UX."""

    def __init__(self, message: str, *, phase: str = "") -> None:
        super().__init__(message)
        self.phase = phase
        self.message = message


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def setup_marker_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / ".setup-complete"


def voice_deps_marker_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / ".voice-deps-complete"


def venv_dir(root: Path | None = None) -> Path:
    return (root or repo_root()) / ".venv"


def venv_python(root: Path | None = None) -> Path:
    return venv_dir(root) / "bin" / "python"


def venv_pip(root: Path | None = None) -> Path:
    return venv_dir(root) / "bin" / "pip"


def requirements_base(root: Path | None = None) -> Path:
    return (root or repo_root()) / "requirements" / "base.txt"


def requirements_voice(root: Path | None = None) -> Path:
    return (root or repo_root()) / "requirements" / "voice.txt"


def _run(cmd: list[str], *, phase: str) -> None:
    print(f"[setup] {' '.join(cmd)}", flush=True)
    try:
        subprocess.run(cmd, check=True)
    except (subprocess.CalledProcessError, OSError) as exc:
        raise SetupError(f"{phase} failed: {exc}", phase=phase) from exc


def ensure_venv(root: Path | None = None) -> Path:
    root = root or repo_root()
    py = venv_python(root)
    if py.is_file():
        return py
    print("[setup] Creating virtual environment…", flush=True)
    _run([sys.executable, "-m", "venv", str(venv_dir(root))], phase="venv")
    if not py.is_file():
        raise SetupError("venv created but python binary missing", phase="venv")
    return py


def install_base_deps(root: Path | None = None) -> None:
    root = root or repo_root()
    ensure_venv(root)
    pip = str(venv_pip(root))
    req = requirements_base(root)
    if not req.is_file():
        raise SetupError(f"missing {req}", phase="base-deps")
    print("[setup] Installing base Python dependencies…", flush=True)
    _run([pip, "install", "--upgrade", "pip"], phase="base-deps")
    _run([pip, "install", "-r", str(req)], phase="base-deps")
    setup_marker_path(root).write_text("ok\n", encoding="utf-8")
    print("[setup] ✓ Base environment ready", flush=True)


def voice_deps_probe() -> bool:
    """Return True if critical voice packages import successfully."""
    probes = (
        "sounddevice",
        "soundfile",
        "faster_whisper",
        "openwakeword",
        "speechbrain",
    )
    for name in probes:
        try:
            __import__(name)
        except Exception:
            return False
    return True


def voice_deps_installed(root: Path | None = None) -> bool:
    root = root or repo_root()
    if not voice_deps_marker_path(root).is_file():
        return False
    # Prefer running probe inside the project venv when available.
    py = venv_python(root)
    if py.is_file() and Path(sys.executable).resolve() != py.resolve():
        code = (
            "from jarvis_cli.setup.deps import voice_deps_probe; "
            "raise SystemExit(0 if voice_deps_probe() else 1)"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = str(root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        try:
            r = subprocess.run(
                [str(py), "-c", code],
                check=False,
                env=env,
                capture_output=True,
            )
            return r.returncode == 0
        except OSError:
            return False
    return voice_deps_probe()


def install_portaudio() -> None:
    print("[setup] Installing PortAudio (system)…", flush=True)
    _run(["sudo", "apt-get", "update"], phase="portaudio")
    _run(
        [
            "sudo",
            "apt-get",
            "install",
            "-y",
            "libportaudio2",
            "portaudio19-dev",
        ],
        phase="portaudio",
    )
    print("[setup] ✓ PortAudio installed", flush=True)


def install_voice_deps(root: Path | None = None) -> None:
    root = root or repo_root()
    if not setup_marker_path(root).is_file() or not venv_python(root).is_file():
        raise SetupError(
            "Base environment is not ready. Run: make setup",
            phase="voice-deps",
        )
    install_portaudio()
    pip = str(venv_pip(root))
    req = requirements_voice(root)
    if not req.is_file():
        raise SetupError(f"missing {req}", phase="voice-deps")
    print("[setup] Installing voice Python dependencies…", flush=True)
    _run([pip, "install", "-r", str(req)], phase="voice-deps")
    if not voice_deps_probe():
        # Probe in this process may fail if we are not the venv python.
        py = venv_python(root)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        code = (
            "from jarvis_cli.setup.deps import voice_deps_probe; "
            "raise SystemExit(0 if voice_deps_probe() else 1)"
        )
        r = subprocess.run(
            [str(py), "-c", code], check=False, env=env, capture_output=True
        )
        if r.returncode != 0:
            raise SetupError(
                "Voice packages installed but import probe failed",
                phase="voice-deps",
            )
    voice_deps_marker_path(root).write_text("ok\n", encoding="utf-8")
    print("[setup] ✓ Voice components installed", flush=True)
