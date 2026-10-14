"""Frozen confirmation arguments. Confirm/reject never takes LLM args.

The host stamps ``args`` + ``args_fingerprint`` when proposing. Confirm
and discard apply that snapshot only — kwargs from the model are ignored,
and a tampered payload is refused.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping


def args_fingerprint(args: Mapping[str, Any]) -> str:
    blob = json.dumps(args, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def stamp_args(pending: dict[str, Any], args: Mapping[str, Any]) -> dict[str, Any]:
    """Copy pending and bind it to a frozen argument snapshot."""
    frozen = json.loads(json.dumps(dict(args), default=str, ensure_ascii=False))
    out = dict(pending)
    out["args"] = frozen
    out["args_fingerprint"] = args_fingerprint(frozen)
    return out


def verify_args(pending: Mapping[str, Any] | None) -> tuple[dict[str, Any], str | None]:
    """Return frozen args, or an error if missing/tampered."""
    if not isinstance(pending, Mapping):
        return {}, "No pending confirmation"
    raw = pending.get("args")
    if not isinstance(raw, dict):
        return {}, "pending confirmation is missing frozen args"
    expected = pending.get("args_fingerprint")
    if not expected or args_fingerprint(raw) != expected:
        return {}, "pending confirmation arguments do not match the ask"
    return dict(raw), None
