"""Base / voice dependency installation helpers (event-aware worker)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from jarvis_cli.setup import events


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


def _interesting_line(line: str) -> str | None:
    """Filter noisy pip/apt lines into short status crumbs for the TUI."""
    s = line.strip()
    if not s:
        return None
    low = s.lower()
    # Drop pure progress bars / wheel noise.
    if set(s) <= {"━", "─", "-", "=", " ", "%", "[", "]", ".", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"}:
        return None
    if "using cached" in low:
        return None
    for prefix in (
        "downloading ",
        "installing ",
        "building ",
        "collecting ",
        "requirement already satisfied",
        "successfully installed",
        "get:",
        "setting up ",
        "unpacking ",
    ):
        if low.startswith(prefix) or prefix in low:
            # Keep it short for the UI.
            return s[:120]
    if low.startswith("error") or "failed" in low:
        return s[:160]
    return None


def _run(
    cmd: list[str],
    *,
    phase: str,
    progress_from: float = 0.0,
    progress_to: float = 1.0,
) -> None:
    events.status(" ".join(cmd[:3]) + ("…" if len(cmd) > 3 else ""))
    events.log("Running: " + " ".join(cmd), level="debug")
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        raise SetupError(f"{phase} failed: {exc}", phase=phase) from exc

    assert proc.stdout is not None
    lines = 0
    for raw in proc.stdout:
        lines += 1
        crumb = _interesting_line(raw)
        if crumb:
            events.log(crumb, level="info")
            events.status(crumb)
        # Soft indeterminate progress while subprocess streams.
        if lines % 8 == 0:
            span = progress_to - progress_from
            frac = progress_from + span * min(0.95, 0.15 + (lines / 200.0))
            events.progress(phase, frac)

    code = proc.wait()
    if code != 0:
        raise SetupError(f"{phase} failed (exit {code})", phase=phase)
    events.progress(phase, progress_to)


def ensure_venv(root: Path | None = None) -> Path:
    root = root or repo_root()
    py = venv_python(root)
    if py.is_file():
        events.log("Virtual environment already exists", level="info")
        return py
    events.phase_started("venv", "Virtual environment")
    events.progress("venv", 0.1, "Creating .venv…")
    events.human("[setup] Creating virtual environment…")
    _run(
        [sys.executable, "-m", "venv", str(venv_dir(root))],
        phase="venv",
        progress_from=0.1,
        progress_to=1.0,
    )
    if not py.is_file():
        events.phase_failed("venv", "venv created but python binary missing")
        raise SetupError("venv created but python binary missing", phase="venv")
    events.phase_completed("venv")
    return py


def install_base_deps(root: Path | None = None) -> None:
    root = root or repo_root()
    events.phase_started("base_deps", "Base dependencies")
    events.progress("base_deps", 0.05, "Preparing environment…")
    ensure_venv(root)
    pip = str(venv_pip(root))
    req = requirements_base(root)
    if not req.is_file():
        msg = f"missing {req}"
        events.phase_failed("base_deps", msg)
        raise SetupError(msg, phase="base-deps")

    events.human("[setup] Installing base Python dependencies…")
    events.progress("base_deps", 0.2, "Upgrading pip…")
    _run(
        [pip, "install", "--upgrade", "pip"],
        phase="base-deps",
        progress_from=0.2,
        progress_to=0.35,
    )
    events.progress("base_deps", 0.4, "Installing packages…")
    _run(
        [pip, "install", "--progress-bar", "off", "-r", str(req)],
        phase="base-deps",
        progress_from=0.4,
        progress_to=0.95,
    )
    setup_marker_path(root).write_text("ok\n", encoding="utf-8")
    events.progress("base_deps", 1.0, "Base environment ready")
    events.phase_completed("base_deps")
    events.human("[setup] ✓ Base environment ready")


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


def _portaudio_present() -> bool:
    try:
        r = subprocess.run(
            ["dpkg", "-s", "libportaudio2"],
            check=False,
            capture_output=True,
            text=True,
        )
        return r.returncode == 0
    except OSError:
        return False


def install_portaudio() -> None:
    events.phase_started("portaudio", "Audio support")
    if _portaudio_present():
        events.log("PortAudio already installed", level="info")
        events.progress("portaudio", 1.0)
        events.phase_completed("portaudio")
        return

    events.human("[setup] Installing PortAudio (system)…")
    events.progress("portaudio", 0.2, "Updating apt…")
    # Non-interactive: Go owns the terminal; password prompts are not allowed.
    try:
        _run(
            ["sudo", "-n", "apt-get", "update"],
            phase="portaudio",
            progress_from=0.2,
            progress_to=0.45,
        )
        _run(
            [
                "sudo",
                "-n",
                "apt-get",
                "install",
                "-y",
                "libportaudio2",
                "portaudio19-dev",
            ],
            phase="portaudio",
            progress_from=0.45,
            progress_to=0.95,
        )
    except SetupError as exc:
        msg = (
            "Could not install PortAudio without an interactive sudo password. "
            "Configure passwordless sudo for apt, or run once: make system-deps"
        )
        events.phase_failed("portaudio", msg)
        raise SetupError(msg, phase="portaudio") from exc

    events.progress("portaudio", 1.0)
    events.phase_completed("portaudio")
    events.human("[setup] ✓ PortAudio installed")


def install_voice_deps(root: Path | None = None) -> None:
    root = root or repo_root()
    if not setup_marker_path(root).is_file() or not venv_python(root).is_file():
        raise SetupError(
            "Base environment is not ready. Run: make setup",
            phase="voice-deps",
        )
    install_portaudio()

    events.phase_started("voice_deps", "Voice components")
    pip = str(venv_pip(root))
    req = requirements_voice(root)
    if not req.is_file():
        msg = f"missing {req}"
        events.phase_failed("voice_deps", msg)
        raise SetupError(msg, phase="voice-deps")

    events.human("[setup] Installing voice Python dependencies…")
    events.progress("voice_deps", 0.15, "Installing voice packages…")
    _run(
        [pip, "install", "--progress-bar", "off", "-r", str(req)],
        phase="voice-deps",
        progress_from=0.15,
        progress_to=0.9,
    )

    py = venv_python(root)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    code = (
        "from jarvis_cli.setup.deps import voice_deps_probe; "
        "raise SystemExit(0 if voice_deps_probe() else 1)"
    )
    events.progress("voice_deps", 0.92, "Verifying imports…")
    r = subprocess.run(
        [str(py), "-c", code], check=False, env=env, capture_output=True
    )
    if r.returncode != 0:
        msg = "Voice packages installed but import probe failed"
        events.phase_failed("voice_deps", msg)
        raise SetupError(msg, phase="voice-deps")

    voice_deps_marker_path(root).write_text("ok\n", encoding="utf-8")
    events.progress("voice_deps", 1.0)
    events.phase_completed("voice_deps")
    events.human("[setup] ✓ Voice components installed")
