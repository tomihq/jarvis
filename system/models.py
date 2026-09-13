"""Structured results for OS capability tools."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class SystemInfo:
    os: str
    distribution: str
    version: str
    architecture: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    name: str

    def to_dict(self) -> dict:
        return asdict(self)
