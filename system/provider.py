"""Platform-agnostic OS capability interface."""

from __future__ import annotations

from abc import ABC, abstractmethod


class OperatingSystem(ABC):
    """Host primitives for inspect / launch / verify — no per-app knowledge."""

    @abstractmethod
    def system_info(self) -> dict:
        """Return basic OS identity (os, distribution, version, architecture)."""
        raise NotImplementedError

    @abstractmethod
    def execute_readonly(self, command: str) -> dict:
        """
        Run an inspection-only command.

        Returns argv, exit_code, stdout, stderr (or error).
        Must not modify the system.
        """
        raise NotImplementedError

    @abstractmethod
    def execute(self, command: str) -> dict:
        """
        Launch an action on the host (V1: start applications).

        Returns ok, argv, optional pid (or error).
        """
        raise NotImplementedError

    @abstractmethod
    def processes(self, name_contains: str | None = None) -> dict:
        """List running processes, optionally filtered by name substring."""
        raise NotImplementedError
