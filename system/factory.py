"""Select the concrete OperatingSystem for this host."""

from __future__ import annotations

import sys

from .provider import OperatingSystem


class UnsupportedOperatingSystem(OperatingSystem):
    """Stub used when the host OS has no V1 implementation."""

    def __init__(self, platform_name: str):
        self.platform_name = platform_name

    def _unsupported(self) -> dict:
        return {
            "error": "unsupported_os",
            "message": (
                f"OS control V1 is only implemented for Linux "
                f"(this host reports {self.platform_name!r})."
            ),
            "ok": False,
        }

    def system_info(self) -> dict:
        info = self._unsupported()
        info.update(
            {
                "os": self.platform_name,
                "distribution": "",
                "version": "",
                "architecture": "",
            }
        )
        return info

    def execute_readonly(self, command: str) -> dict:
        return self._unsupported()

    def execute(self, command: str) -> dict:
        return self._unsupported()

    def processes(self, name_contains: str | None = None) -> dict:
        result = self._unsupported()
        result["processes"] = []
        return result


def get_operating_system() -> OperatingSystem:
    if sys.platform.startswith("linux"):
        from .linux import LinuxOperatingSystem

        return LinuxOperatingSystem()
    return UnsupportedOperatingSystem(sys.platform)
