"""Voice capability setup: deps → enroll → enable (phased commits)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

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


class VoiceSetup:
    """Composable Voice setup used by wizard and `jarvis config voice`."""

    def run(self, *, install: bool | None = None, enroll: bool = True) -> int:
        """
        Run Voice setup phases.

        - install: None = auto if not installed; True force; False skip
        - enroll: run enrollment when True
        """
        need_install = voice_deps_installed() is False or not voice_installed()
        if install is True:
            need_install = True
        elif install is False:
            need_install = False

        if need_install:
            try:
                install_voice_deps()
            except SetupError as exc:
                print(f"✗ Voice installation failed: {exc.message}", flush=True)
                print("", flush=True)
                print("Your existing Chat configuration was not modified.", flush=True)
                return 1
            # Commit installed only after successful deps. Keep enabled=false
            # until enrollment succeeds.
            update_capability("voice", installed=True, enabled=False)
            print("✓ Voice components installed", flush=True)
        elif not voice_installed():
            # Marker/probe say packages exist but capability flag not set yet.
            update_capability("voice", installed=True, enabled=False)

        if not enroll:
            return 0

        try:
            self._enroll()
        except SetupError as exc:
            print(f"✗ Voice configuration failed: {exc.message}", flush=True)
            print("", flush=True)
            print("Your existing Chat configuration was not modified.", flush=True)
            # Leave installed=true, enabled=false if deps were already committed.
            caps = load_capabilities()
            if caps["voice"].installed and caps["voice"].enabled:
                update_capability("voice", enabled=False)
            return 1

        update_capability("voice", installed=True, enabled=True)
        print("", flush=True)
        print("✓ Voice enabled", flush=True)
        return 0

    def _enroll(self) -> None:
        root = repo_root()
        py = venv_python(root)
        if not py.is_file():
            raise SetupError("venv python missing", phase="enroll")
        app = root / "jarvis.py"
        print("[setup] Starting voice enrollment…", flush=True)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        try:
            subprocess.run(
                [str(py), str(app), "--enroll"],
                check=True,
                cwd=str(root),
                env=env,
            )
        except (subprocess.CalledProcessError, OSError) as exc:
            raise SetupError(f"enrollment failed: {exc}", phase="enroll") from exc

        from config import VOICE_EMBEDDINGS, VOICE_PROFILE

        if not VOICE_PROFILE.exists() or not VOICE_EMBEDDINGS.exists():
            raise SetupError(
                "enrollment finished without voice profile artifacts",
                phase="enroll",
            )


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
