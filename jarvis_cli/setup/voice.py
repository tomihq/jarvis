"""Voice capability setup: deps → enroll → enable (phased commits)."""

from __future__ import annotations

import os
import subprocess
import sys

from jarvis_cli.setup import events
from jarvis_cli.setup.capabilities import (
    load_capabilities,
    update_capability,
    voice_installed,
)
from jarvis_cli.setup.deps import (
    SetupError,
    install_voice_deps,
    repo_root,
    venv_python,
    voice_deps_installed,
)


def check_audio_devices() -> None:
    from config import SAMPLE_RATE

    try:
        import sounddevice as sd
    except (ImportError, OSError):
        raise RuntimeError("Audio components are unavailable. Run make voice.") from None
    try:
        sd.check_input_settings(channels=1, samplerate=SAMPLE_RATE)
    except (ValueError, sd.PortAudioError):
        raise RuntimeError(
            "No usable microphone. Check the input device in Ubuntu Sound settings."
        ) from None
    try:
        sd.check_output_settings(channels=1)
    except (ValueError, sd.PortAudioError):
        raise RuntimeError(
            "No usable output. Check the output device in Ubuntu Sound settings."
        ) from None


class VoiceSetup:
    """Composable Voice setup used by wizard and `jarvis config voice`."""

    def run(self, *, install: bool | None = None, enroll: bool = True) -> int:
        need_install = voice_deps_installed() is False or not voice_installed()
        if install is True:
            need_install = True
        elif install is False:
            need_install = False

        if need_install:
            try:
                install_voice_deps()
            except SetupError as exc:
                events.phase_failed(exc.phase or "voice_deps", exc.message)
                events.human(f"✗ Voice installation failed: {exc.message}")
                events.human("")
                events.human("Your existing Chat configuration was not modified.")
                events.done(False, exc.message)
                return 1
            update_capability("voice", installed=True, enabled=False)
            events.log("Voice components installed", level="info")
            events.human("✓ Voice components installed")
        elif not voice_installed():
            update_capability("voice", installed=True, enabled=False)

        if not enroll:
            events.done(True, "Voice components installed")
            return 0

        try:
            self._enroll()
        except SetupError as exc:
            events.phase_failed("enroll", exc.message)
            events.human(f"✗ Voice configuration failed: {exc.message}")
            events.human("")
            events.human("Your existing Chat configuration was not modified.")
            caps = load_capabilities()
            if caps["voice"].installed and caps["voice"].enabled:
                update_capability("voice", enabled=False)
            events.done(False, exc.message)
            return 1

        update_capability("voice", installed=True, enabled=True)
        events.human("")
        events.human("✓ Voice enabled")
        events.done(True, "Voice enabled")
        return 0

    def _enroll(self) -> None:
        root = repo_root()
        py = venv_python(root)
        if not py.is_file():
            raise SetupError("venv python missing", phase="enroll")
        try:
            check_audio_devices()
        except RuntimeError as exc:
            raise SetupError(str(exc), phase="enroll") from None
        app = root / "jarvis.py"
        events.phase_started("enroll", "Voice enrollment")
        events.progress("enroll", 0.05, "Starting enrollment…")
        events.status("Speak when prompted — listen for each phrase")
        events.human("[setup] Starting voice enrollment…")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        # Enrollment needs the mic, not the terminal. Capture its prints as events.
        try:
            proc = subprocess.Popen(
                [str(py), str(app), "--enroll"],
                cwd=str(root),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise SetupError(f"enrollment failed: {exc}", phase="enroll") from exc

        assert proc.stdout is not None
        n = 0
        for raw in proc.stdout:
            line = raw.rstrip()
            if not line:
                continue
            n += 1
            events.log(line, level="info")
            events.status(line[:100])
            events.progress("enroll", min(0.9, 0.1 + n * 0.05))

        code = proc.wait()
        if code != 0:
            raise SetupError(f"enrollment failed (exit {code})", phase="enroll")

        from config import VOICE_EMBEDDINGS, VOICE_PROFILE

        if not VOICE_PROFILE.exists() or not VOICE_EMBEDDINGS.exists():
            raise SetupError(
                "enrollment finished without voice profile artifacts",
                phase="enroll",
            )
        events.progress("enroll", 1.0)
        events.phase_completed("enroll")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    install: bool | None = None
    enroll = True
    if "--install-only" in args:
        enroll = False
        install = True
    if "--enroll-only" in args:
        install = False
        enroll = True
    if "--force-install" in args:
        install = True
    return VoiceSetup().run(install=install, enroll=enroll)


if __name__ == "__main__":
    raise SystemExit(main())
