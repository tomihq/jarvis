"""Agent-facing facade over OperatingSystem."""

from __future__ import annotations

from .factory import get_operating_system
from .provider import OperatingSystem


class SystemTools:
    def __init__(self, os_provider: OperatingSystem | None = None):
        self.os = os_provider or get_operating_system()

    def system_info(self) -> dict:
        return self.os.system_info()

    def execute_readonly(self, command: str) -> dict:
        return self.os.execute_readonly(command)

    def execute(self, command: str) -> dict:
        return self.os.execute(command)

    def processes(self, name_contains: str | None = None) -> dict:
        return self.os.processes(name_contains=name_contains)
