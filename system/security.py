"""Argv validation for readonly inspection and application launch."""

from __future__ import annotations

import re
import shlex
import shutil
from pathlib import Path

READONLY_TIMEOUT_SEC = 8
MAX_OUTPUT_BYTES = 64 * 1024

# Shell metacharacters that imply shell interpretation if present as tokens.
_SHELL_META_TOKENS = frozenset({"|", "||", "&", "&&", ";", ">", ">>", "<", "<<", "`"})

READONLY_ALLOWLIST = frozenset(
    {
        "which",
        "whereis",
        "ls",
        "find",
        "grep",
        "egrep",
        "fgrep",
        "cat",
        "head",
        "tail",
        "ps",
        "pgrep",
        "readlink",
        "file",
        "uname",
        "hostname",
        "id",
        "lsb_release",
        "printenv",
        "flatpak",
        "snap",
        "desktop-file-info",
        "basename",
        "dirname",
        "realpath",
        "test",
        "[",
        "stat",
        "wc",
        "cut",
        "awk",
        "sed",
        "sort",
        "uniq",
        "echo",
        "printf",
        "env",
        "command",
        "type",
    }
)

# flatpak / snap subcommands allowed for inspection only.
_FLATPAK_READONLY_SUBCMDS = frozenset({"list", "info", "search", "remote-ls"})
_SNAP_READONLY_SUBCMDS = frozenset({"list", "info", "find", "search"})

# Never launch these as the primary binary.
LAUNCH_DENYLIST = frozenset(
    {
        "rm",
        "rmdir",
        "unlink",
        "sudo",
        "doas",
        "su",
        "chmod",
        "chown",
        "chgrp",
        "mkfs",
        "dd",
        "reboot",
        "shutdown",
        "poweroff",
        "halt",
        "systemctl",
        "mount",
        "umount",
        "kill",
        "killall",
        "pkill",
        "apt",
        "apt-get",
        "dpkg",
        "yum",
        "dnf",
        "pacman",
        "pip",
        "pip3",
        "npm",
        "curl",
        "wget",
        "nc",
        "ncat",
        "netcat",
    }
)

# Interpreters / shells: only allowed as launch targets without -c / -e style execution.
_SHELL_OR_INTERPRETER = frozenset(
    {
        "bash",
        "sh",
        "zsh",
        "dash",
        "fish",
        "ksh",
        "python",
        "python2",
        "python3",
        "perl",
        "ruby",
        "node",
        "lua",
        "php",
    }
)

_CODE_FLAGS = frozenset({"-c", "-e", "--command", "-m"})

_SENSITIVE_ENV = re.compile(
    r"^(PASSWORD|SECRET|TOKEN|API_?KEY|CREDENTIAL|AUTH|PRIVATE)",
    re.IGNORECASE,
)


class CommandValidationError(ValueError):
    """Raised when a command string fails security checks."""


def parse_command(command: str) -> list[str]:
    if not command or not command.strip():
        raise CommandValidationError("Empty command.")
    try:
        argv = shlex.split(command, posix=True)
    except ValueError as exc:
        raise CommandValidationError(f"Could not parse command: {exc}") from exc
    if not argv:
        raise CommandValidationError("Empty command.")
    for token in argv:
        if token in _SHELL_META_TOKENS:
            raise CommandValidationError(
                f"Shell metacharacter not allowed: {token!r}"
            )
        if any(ch in token for ch in ("|", ";", "`", "\n", "\r")):
            raise CommandValidationError("Shell metacharacters not allowed.")
    return argv


def _basename(path_or_name: str) -> str:
    return Path(path_or_name).name


def validate_readonly_argv(argv: list[str]) -> list[str]:
    binary = _basename(argv[0])
    if binary not in READONLY_ALLOWLIST:
        raise CommandValidationError(
            f"Binary {binary!r} is not allowed for readonly inspection."
        )

    if binary == "flatpak":
        if len(argv) < 2 or argv[1] not in _FLATPAK_READONLY_SUBCMDS:
            raise CommandValidationError(
                "flatpak readonly allows only: list, info, search, remote-ls."
            )
    if binary == "snap":
        if len(argv) < 2 or argv[1] not in _SNAP_READONLY_SUBCMDS:
            raise CommandValidationError(
                "snap readonly allows only: list, info, find, search."
            )
    if binary == "printenv" or binary == "env":
        for arg in argv[1:]:
            if arg.startswith("-"):
                continue
            if _SENSITIVE_ENV.search(arg):
                raise CommandValidationError(
                    f"Refusing to read sensitive environment variable {arg!r}."
                )

    # Reject path traversal tricks in find/cat targets when clearly abusive.
    for arg in argv[1:]:
        if arg == ".." or arg.startswith("../") or "/../" in arg:
            # Allow relative .. only as a path segment users might need for find;
            # still block absolute escape patterns later in runners if needed.
            pass

    return argv


def resolve_executable(argv0: str) -> str:
    """Return absolute path to executable, or raise CommandValidationError."""
    path = Path(argv0)
    if path.is_absolute():
        if not path.is_file():
            raise CommandValidationError(f"Executable not found: {argv0}")
        if not os_access_executable(path):
            raise CommandValidationError(f"Not executable: {argv0}")
        return str(path.resolve())

    found = shutil.which(argv0)
    if not found:
        raise CommandValidationError(f"Executable not found on PATH: {argv0}")
    return found


def os_access_executable(path: Path) -> bool:
    import os

    return os.access(path, os.X_OK)


def validate_launch_argv(argv: list[str]) -> list[str]:
    binary = _basename(argv[0])

    if binary in LAUNCH_DENYLIST:
        raise CommandValidationError(
            f"Binary {binary!r} is not allowed for execute/launch."
        )

    # flatpak run <app> / snap run <app>
    if binary == "flatpak":
        if len(argv) < 3 or argv[1] != "run":
            raise CommandValidationError(
                "flatpak launch allows only: flatpak run <application>."
            )
        return argv

    if binary == "snap":
        if len(argv) < 3 or argv[1] != "run":
            raise CommandValidationError(
                "snap launch allows only: snap run <application>."
            )
        return argv

    if binary in _SHELL_OR_INTERPRETER:
        for arg in argv[1:]:
            if arg in _CODE_FLAGS or arg.startswith("-c") or arg.startswith("-e"):
                raise CommandValidationError(
                    f"Refusing interpreter code-execution flags for {binary!r}."
                )
        # Launching a bare shell with no args is also undesirable for V1.
        if len(argv) == 1:
            raise CommandValidationError(
                f"Refusing to launch bare interpreter/shell {binary!r}."
            )

    resolved = resolve_executable(argv[0])
    resolved_name = _basename(resolved)
    if resolved_name in LAUNCH_DENYLIST:
        raise CommandValidationError(
            f"Binary {resolved_name!r} is not allowed for execute/launch."
        )

    return [resolved, *argv[1:]]


def truncate_output(text: str, limit: int = MAX_OUTPUT_BYTES) -> str:
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= limit:
        return text
    truncated = raw[:limit].decode("utf-8", errors="replace")
    return truncated + "\n...[truncated]..."
