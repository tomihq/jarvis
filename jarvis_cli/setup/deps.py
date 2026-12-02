"""Core / voice dependency installation helpers (event-aware worker)."""

from __future__ import annotations

import json
import importlib.util
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from jarvis_cli.setup import events

# PyTorch CPU wheels — keeps Chat/core off the NVIDIA CUDA dependency tree.
_TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"

_DOWNLOADING_RE = re.compile(r"^Downloading\s+(\S+)", re.I)
_INSTALLING_RE = re.compile(r"^Installing\s+(?:collected\s+packages:\s*)?(.+)$", re.I)
_COLLECTING_RE = re.compile(r"^Collecting\s+(\S+)", re.I)
_PERCENT_RE = re.compile(r"(\d{1,3})\s*%")
_SIZE_RE = re.compile(r"\((\d+(?:\.\d+)?)\s*(B|KB|MB|GB)\)", re.I)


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


def requirements_core(root: Path | None = None) -> Path:
    return (root or repo_root()) / "requirements" / "core.txt"


def requirements_base(root: Path | None = None) -> Path:
    """Deprecated alias for requirements_core."""
    return requirements_core(root)


def requirements_voice(root: Path | None = None) -> Path:
    return (root or repo_root()) / "requirements" / "voice.txt"


def _unit_to_bytes(value: float, unit: str) -> int:
    u = unit.upper()
    if u == "B":
        return int(value)
    if u == "KB":
        return int(value * 1024)
    if u == "MB":
        return int(value * 1024 * 1024)
    if u == "GB":
        return int(value * 1024 * 1024 * 1024)
    return int(value)


def _short_pkg(name: str) -> str:
    base = name.split("/")[-1]
    if len(base) <= 42:
        return base
    return base[:41] + "…"


@dataclass
class _PipPlan:
    names: list[str] = field(default_factory=list)
    sizes: dict[str, int] = field(default_factory=dict)  # lowercase name → bytes

    @property
    def total_bytes(self) -> int:
        return sum(self.sizes.values())

    @property
    def total_packages(self) -> int:
        return len(self.names)


@dataclass
class _PipTracker:
    phase: str
    progress_from: float
    progress_to: float
    plan: _PipPlan
    started: float = field(default_factory=time.monotonic)
    done_names: set[str] = field(default_factory=set)
    done_bytes: int = 0
    current: str = ""
    current_size: int = 0
    current_frac: float = 0.0
    errors: list[str] = field(default_factory=list)

    def note_error(self, line: str) -> None:
        s = line.strip()
        if not s:
            return
        self.errors.append(s[:200])
        if len(self.errors) > 8:
            self.errors = self.errors[-8:]

    def failure_message(self, *, prefix: str) -> str:
        hint = ""
        blob = " ".join(self.errors).lower()
        if "incomplete-download" in blob or "not enough bytes" in blob:
            hint = " Network dropped while downloading a large wheel — retry make setup."
        elif self.errors:
            hint = " " + self.errors[-1]
        return f"{prefix}.{hint}".strip()

    def _mapped(self, local: float) -> float:
        span = self.progress_to - self.progress_from
        return self.progress_from + span * max(0.0, min(0.99, local))

    def _overall(self) -> float:
        total_b = self.plan.total_bytes
        if total_b > 0:
            cur = self.done_bytes + int(self.current_size * self.current_frac)
            return min(0.99, cur / total_b)
        total_n = self.plan.total_packages
        if total_n > 0:
            return min(0.99, (len(self.done_names) + self.current_frac) / total_n)
        # Soft fallback when dry-run produced no plan.
        return min(0.95, 0.1 + 0.02 * len(self.done_names))

    def _eta_seconds(self, overall: float) -> float | None:
        if overall < 0.05:
            return None
        elapsed = time.monotonic() - self.started
        if elapsed < 1.0:
            return None
        remaining = elapsed * (1.0 - overall) / overall
        return max(0.0, remaining)

    def emit(self, message: str | None = None) -> None:
        overall = self._overall()
        msg = message if message is not None else self.current
        events.progress(
            self.phase,
            self._mapped(overall),
            msg or None,
            eta_seconds=self._eta_seconds(overall),
        )

    def set_current(self, label: str, size: int = 0) -> None:
        self.current = label
        self.current_size = size
        self.current_frac = 0.0
        self.emit(label)

    def set_percent(self, pct: int) -> None:
        self.current_frac = max(0.0, min(1.0, pct / 100.0))
        self.emit(self.current or f"{pct}%")

    def mark_done(self, name: str) -> None:
        key = name.lower().split("==")[0].split("[")[0].strip()
        if not key or key in self.done_names:
            return
        self.done_names.add(key)
        self.done_bytes += self.plan.sizes.get(key, 0)
        self.current_frac = 0.0
        self.current_size = 0


def parse_pip_line(line: str, tracker: _PipTracker) -> None:
    """Update tracker from one pip stdout line (no package log spam)."""
    s = line.strip()
    if not s:
        return
    # pip / rich sometimes prefixes with glyphs (×, ╰─>).
    plain = s.lstrip("×╰─> ").strip()
    low = plain.lower()
    if (
        low.startswith("error")
        or low.startswith("×")
        or "incomplete-download" in low
        or "download failed" in low
        or ("failed" in low and "failed building wheel" not in low)
    ):
        tracker.note_error(plain)
        events.log(plain[:160], level="error")
        if "incomplete-download" in low or "not enough bytes" in low:
            tracker.set_current("Download interrupted — retrying…")
        return

    if "connection interrupted" in low or "resuming download" in low:
        tracker.set_current("Resuming download…")
        return

    m = _DOWNLOADING_RE.match(plain)
    if m:
        raw = m.group(1)
        size = 0
        sm = _SIZE_RE.search(plain)
        if sm:
            size = _unit_to_bytes(float(sm.group(1)), sm.group(2))
        # Prefer plan size by package stem.
        stem = raw.split("-")[0].lower().replace("_", "-")
        for name, sz in tracker.plan.sizes.items():
            if stem in name or name in stem:
                size = size or sz
                break
        tracker.set_current(f"Downloading {_short_pkg(raw)}", size=size)
        return

    m = _INSTALLING_RE.match(plain)
    if m:
        pkgs = m.group(1).strip()
        first = pkgs.split(",")[0].strip().split()[0]
        tracker.set_current(f"Installing {_short_pkg(first)}")
        return

    m = _COLLECTING_RE.match(plain)
    if m:
        tracker.set_current(f"Resolving {_short_pkg(m.group(1))}")
        return

    if "successfully installed" in low:
        rest = plain.split("Successfully installed", 1)[-1].strip()
        for part in rest.split():
            tracker.mark_done(part)
        tracker.current = ""
        tracker.emit("Finishing…")
        return

    pct_m = _PERCENT_RE.search(plain)
    if pct_m and (
        "━" in plain
        or "─" in plain
        or "|" in plain
        or set(plain) & set("█░")
        or "download" in low
    ):
        tracker.set_percent(int(pct_m.group(1)))


def _resolve_pip_plan(pip: str, req: Path, *, phase: str) -> _PipPlan:
    """Best-effort dry-run report for package count / sizes."""
    plan = _PipPlan()
    cmd = [
        pip,
        "install",
        "--dry-run",
        "--report",
        "-",
        "--progress-bar",
        "off",
        "-r",
        str(req),
    ]
    events.status("Resolving package plan…")
    events.log("Running: " + " ".join(cmd), level="debug")
    try:
        r = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return plan
    if r.returncode != 0:
        events.log("pip dry-run failed; using live progress fallback", level="debug")
        return plan
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        return plan
    for item in data.get("install") or []:
        meta = item.get("metadata") or {}
        name = str(meta.get("name") or "").strip()
        if not name:
            continue
        plan.names.append(name)
        info = item.get("download_info") or {}
        size = info.get("size")
        if isinstance(size, int) and size > 0:
            plan.sizes[name.lower()] = size
    if plan.names:
        events.status(f"Plan: {len(plan.names)} packages")
        events.log(f"pip plan: {len(plan.names)} packages", level="debug")
    return plan


def _run(
    cmd: list[str],
    *,
    phase: str,
    progress_from: float = 0.0,
    progress_to: float = 1.0,
) -> None:
    """Run a short command with soft progress (venv, apt, pip upgrade)."""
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
        s = raw.strip()
        if s and (s.lower().startswith("error") or "failed" in s.lower()):
            events.log(s[:160], level="error")
        if lines % 8 == 0:
            span = progress_to - progress_from
            frac = progress_from + span * min(0.95, 0.15 + (lines / 200.0))
            events.progress(phase, frac)

    code = proc.wait()
    if code != 0:
        raise SetupError(f"{phase} failed (exit {code})", phase=phase)
    events.progress(phase, progress_to)


def _pip_install_requirements(
    pip: str,
    req: Path,
    *,
    phase: str,
    progress_from: float,
    progress_to: float,
    extra_args: list[str] | None = None,
) -> None:
    plan = _resolve_pip_plan(pip, req, phase=phase)
    tracker = _PipTracker(
        phase=phase,
        progress_from=progress_from,
        progress_to=progress_to,
        plan=plan,
    )
    cmd = [
        pip,
        "install",
        "--progress-bar",
        "on",
        "--retries",
        "10",
        "--resume-retries",
        "20",
        "-r",
        str(req),
    ]
    if extra_args:
        cmd[2:2] = extra_args
    events.status("Installing packages…")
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
    for raw in proc.stdout:
        parse_pip_line(raw, tracker)

    code = proc.wait()
    if code != 0:
        raise SetupError(
            tracker.failure_message(prefix=f"{phase} failed (exit {code})"),
            phase=phase,
        )
    events.progress(phase, progress_to, "Complete")


def ensure_venv(root: Path | None = None) -> Path:
    root = root or repo_root()
    py = venv_python(root)
    if py.is_file() and venv_pip(root).is_file():
        events.log("Virtual environment already exists", level="debug")
        return py
    if importlib.util.find_spec("venv") is None or importlib.util.find_spec("ensurepip") is None:
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        raise SetupError(
            f"Python {version} cannot create the virtual environment. "
            f"Install the matching python{version}-venv package, then retry.",
            phase="venv",
        )
    events.phase_started("venv", "Virtual environment")
    events.progress("venv", 0.1, "Creating .venv…")
    events.human("[setup] Creating virtual environment…")
    _run(
        [sys.executable, "-m", "venv", str(venv_dir(root))],
        phase="venv",
        progress_from=0.1,
        progress_to=1.0,
    )
    if not py.is_file() or not venv_pip(root).is_file():
        raise SetupError("Virtual environment is missing Python or pip. Check the Python venv package.", phase="venv")
    events.phase_completed("venv")
    return py


def _install_cpu_torch(pip: str, *, phase: str) -> None:
    """Install torch from the CPU index so core does not pull CUDA nvidia_* wheels."""
    events.progress(phase, 0.36, "Installing torch (CPU)…")
    events.status("Installing torch (CPU)…")
    # Only the PyTorch CPU index — avoids resolving CUDA torch from PyPI.
    # Wheel is ~200MB; bump resume retries (links often drop mid-download).
    cmd = [
        pip,
        "install",
        "--progress-bar",
        "on",
        "--retries",
        "10",
        "--resume-retries",
        "20",
        "--index-url",
        _TORCH_CPU_INDEX,
        "torch",
    ]
    tracker = _PipTracker(
        phase=phase,
        progress_from=0.36,
        progress_to=0.55,
        plan=_PipPlan(names=["torch"]),
    )
    tracker.set_current("Downloading torch (CPU)")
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
    for raw in proc.stdout:
        parse_pip_line(raw, tracker)
    code = proc.wait()
    if code != 0:
        raise SetupError(
            tracker.failure_message(
                prefix=f"{phase} failed installing CPU torch (exit {code})"
            ),
            phase=phase,
        )
    events.progress(phase, 0.55, "torch (CPU) ready")


def install_core_deps(root: Path | None = None) -> None:
    root = root or repo_root()
    events.phase_started("core_deps", "Core dependencies")
    events.progress("core_deps", 0.05, "Preparing environment…")
    ensure_venv(root)
    pip = str(venv_pip(root))
    req = requirements_core(root)
    if not req.is_file():
        msg = f"missing {req}"
        events.phase_failed("core_deps", msg)
        raise SetupError(msg, phase="core-deps")

    events.human("[setup] Installing core Python dependencies…")
    events.progress("core_deps", 0.2, "Upgrading pip…")
    _run(
        [pip, "install", "--upgrade", "pip"],
        phase="core-deps",
        progress_from=0.2,
        progress_to=0.35,
    )
    _install_cpu_torch(pip, phase="core_deps")
    events.progress("core_deps", 0.56, "Installing packages…")
    _pip_install_requirements(
        pip,
        req,
        phase="core_deps",
        progress_from=0.56,
        progress_to=0.95,
    )
    setup_marker_path(root).write_text("ok\n", encoding="utf-8")
    events.progress("core_deps", 1.0, "Core environment ready")
    events.phase_completed("core_deps")
    events.human("[setup] ✓ Core environment ready")


def install_base_deps(root: Path | None = None) -> None:
    """Deprecated alias for install_core_deps."""
    install_core_deps(root)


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
        events.log("PortAudio already installed", level="debug")
        events.progress("portaudio", 1.0)
        events.phase_completed("portaudio")
        return

    events.human("[setup] Installing PortAudio (system)…")
    events.progress("portaudio", 0.2, "Updating apt…")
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
            "Core environment is not ready. Run: make setup",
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
    _pip_install_requirements(
        pip,
        req,
        phase="voice_deps",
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
