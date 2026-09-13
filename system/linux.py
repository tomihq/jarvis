"""Linux implementation of OperatingSystem primitives."""

from __future__ import annotations

import platform
import subprocess
from pathlib import Path

from .models import ProcessInfo, SystemInfo
from .provider import OperatingSystem
from .security import (
    READONLY_TIMEOUT_SEC,
    CommandValidationError,
    parse_command,
    truncate_output,
    validate_launch_argv,
    validate_readonly_argv,
)

_OS_RELEASE = Path("/etc/os-release")
_PROC = Path("/proc")


def _parse_os_release(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        result[key] = value
    return result


def read_system_info(
    os_release_text: str | None = None,
    uname_system: str | None = None,
    uname_machine: str | None = None,
) -> dict:
    """Build system_info dict; injectable for tests."""
    if os_release_text is None:
        try:
            os_release_text = _OS_RELEASE.read_text(encoding="utf-8")
        except OSError:
            os_release_text = ""
    fields = _parse_os_release(os_release_text)
    info = SystemInfo(
        os=(uname_system or platform.system()).lower() or "linux",
        distribution=fields.get("NAME") or fields.get("ID") or "",
        version=fields.get("VERSION_ID") or fields.get("VERSION") or "",
        architecture=uname_machine or platform.machine() or "",
    )
    return info.to_dict()


def list_processes_from_proc(
    proc_root: Path | None = None,
    name_contains: str | None = None,
) -> dict:
    """Enumerate processes via /proc; injectable root for tests."""
    root = proc_root or _PROC
    needle = (name_contains or "").lower()
    processes: list[dict] = []

    try:
        entries = list(root.iterdir())
    except OSError as exc:
        return {"error": f"Cannot read processes: {exc}", "processes": []}

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        name = _process_name(entry)
        if name is None:
            continue
        if needle and needle not in name.lower():
            # Also match against cmdline when filtering.
            cmdline = _process_cmdline(entry)
            haystack = f"{name} {cmdline}".lower()
            if needle not in haystack:
                continue
        processes.append(ProcessInfo(pid=pid, name=name).to_dict())

    processes.sort(key=lambda p: p["pid"])
    return {"processes": processes}


def _process_name(proc_dir: Path) -> str | None:
    try:
        status = (proc_dir / "status").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in status.splitlines():
        if line.startswith("Name:"):
            return line.split(":", 1)[1].strip()
    return None


def _process_cmdline(proc_dir: Path) -> str:
    try:
        raw = (proc_dir / "cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()


class LinuxOperatingSystem(OperatingSystem):
    def system_info(self) -> dict:
        return read_system_info()

    def execute_readonly(self, command: str) -> dict:
        try:
            argv = validate_readonly_argv(parse_command(command))
        except CommandValidationError as exc:
            return {"error": str(exc), "ok": False}

        try:
            proc = subprocess.run(
                argv,
                text=True,
                capture_output=True,
                timeout=READONLY_TIMEOUT_SEC,
                shell=False,
            )
        except FileNotFoundError:
            return {
                "ok": False,
                "error": f"Command not found: {argv[0]}",
                "argv": argv,
            }
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "error": f"Command timed out after {READONLY_TIMEOUT_SEC}s",
                "argv": argv,
            }
        except OSError as exc:
            return {"ok": False, "error": str(exc), "argv": argv}

        return {
            "ok": True,
            "argv": argv,
            "exit_code": proc.returncode,
            "stdout": truncate_output(proc.stdout or ""),
            "stderr": truncate_output(proc.stderr or ""),
        }

    def execute(self, command: str) -> dict:
        try:
            argv = validate_launch_argv(parse_command(command))
        except CommandValidationError as exc:
            return {"error": str(exc), "ok": False}

        before_ids: set[int] = set()
        try:
            from .window_x11 import X11Presenter, session_is_x11

            if session_is_x11():
                before_ids = X11Presenter().client_window_ids()
        except Exception:
            before_ids = set()

        try:
            proc = subprocess.Popen(
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                shell=False,
            )
        except FileNotFoundError:
            return {
                "ok": False,
                "error": f"Executable not found: {argv[0]}",
                "argv": argv,
            }
        except OSError as exc:
            return {"ok": False, "error": str(exc), "argv": argv}

        presented: dict = {"ok": False, "skipped": True, "reason": "not_attempted"}
        try:
            from .window_x11 import present_launched_app

            presented = present_launched_app(
                proc.pid,
                argv,
                before_ids=before_ids,
            )
        except Exception as exc:
            presented = {"ok": False, "error": str(exc)}

        return {
            "ok": True,
            "argv": argv,
            "pid": proc.pid,
            "launched": True,
            "presented": presented,
        }

    def processes(self, name_contains: str | None = None) -> dict:
        return list_processes_from_proc(name_contains=name_contains)
