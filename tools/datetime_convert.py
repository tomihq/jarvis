"""Deterministic local datetime ↔ UTC helpers.

No natural-language parsing. The LLM supplies a structured naive local
datetime; this module validates, attaches the configured IANA zone, and
converts to UTC for persistence.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from config import DEFAULT_TIMEZONE

# Naive local: YYYY-MM-DDTHH:MM or YYYY-MM-DDTHH:MM:SS — no Z/offset.
_NAIVE_LOCAL_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?$"
)

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def resolve_timezone(name: str | None) -> ZoneInfo:
    """Resolve an IANA timezone name; fall back to the product default."""
    key = (name or "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(key)
    except ZoneInfoNotFoundError:
        return ZoneInfo(DEFAULT_TIMEZONE)


def local_naive_to_utc_iso(
    local_datetime: str,
    timezone_name: str | None = None,
) -> tuple[str | None, str | None, dict | None]:
    """Convert a naive local ISO datetime to UTC storage form.

    Returns ``(due_utc, local_label, error_dict)``.
    ``due_utc`` uses a trailing ``Z``. Rejects Z/offset inputs so the
    model cannot invent UTC.
    """
    raw = (local_datetime or "").strip()
    if not raw:
        return None, None, {
            "ok": False,
            "error": "local_datetime is required",
        }

    if "Z" in raw.upper() or re.search(r"[+-]\d{2}:?\d{2}$", raw):
        return None, None, {
            "ok": False,
            "error": (
                "local_datetime must be naive local time "
                "(YYYY-MM-DDTHH:MM[:SS]), not UTC or offset"
            ),
        }

    match = _NAIVE_LOCAL_RE.match(raw)
    if not match:
        return None, None, {
            "ok": False,
            "error": (
                "local_datetime must look like "
                "YYYY-MM-DDTHH:MM or YYYY-MM-DDTHH:MM:SS"
            ),
        }

    year, month, day, hour, minute, second = (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        int(match.group(4)),
        int(match.group(5)),
        int(match.group(6) or 0),
    )
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None, None, {
            "ok": False,
            "error": f"Invalid clock time in local_datetime: {raw!r}",
        }

    tz_name = (timezone_name or "").strip() or DEFAULT_TIMEZONE
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return None, None, {
            "ok": False,
            "error": f"Unknown timezone: {tz_name!r}",
        }

    try:
        local = datetime(
            year, month, day, hour, minute, second, tzinfo=tz
        )
    except ValueError as exc:
        return None, None, {
            "ok": False,
            "error": f"Invalid local_datetime: {exc}",
        }

    # Reject invented far-past years (model often defaults to 2023/2024).
    now_local = datetime.now(tz).replace(microsecond=0)
    if local.year < now_local.year:
        return None, None, {
            "ok": False,
            "error": (
                f"local_datetime year {local.year} is before the current "
                f"year {now_local.year}. Call get_current_datetime() and "
                "use that year — do not invent dates."
            ),
        }

    due_utc = (
        local.astimezone(timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    local_label = format_local_label(local)
    return due_utc, local_label, None


def format_local_label(local: datetime) -> str:
    """Human local label with 24-hour clock, e.g. September 28, 2026 at 09:00."""
    month = _MONTHS[local.month - 1]
    return (
        f"{month} {local.day}, {local.year} "
        f"at {local.hour:02d}:{local.minute:02d}"
    )


def format_stored_as_local(
    stored_iso: str,
    timezone_name: str | None = None,
) -> str:
    """Format a stored UTC (or legacy offset) ISO as a local 24h label."""
    raw = (stored_iso or "").strip()
    if not raw:
        return ""
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=resolve_timezone(timezone_name))
    local = stamp.astimezone(resolve_timezone(timezone_name))
    return format_local_label(local)


def local_clock_hhmm(
    stored_iso: str,
    timezone_name: str | None = None,
) -> str:
    """HH:MM in the user timezone for short TTS fragments."""
    raw = (stored_iso or "").strip()
    if not raw:
        return ""
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw[11:16] if len(raw) >= 16 else raw
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=resolve_timezone(timezone_name))
    local = stamp.astimezone(resolve_timezone(timezone_name))
    return f"{local.hour:02d}:{local.minute:02d}"


def get_current_datetime_payload(
    timezone_name: str | None = None,
    *,
    now: datetime | None = None,
) -> dict:
    """Structured current datetime for the read-only clock tool."""
    tz_name = (timezone_name or "").strip() or DEFAULT_TIMEZONE
    tz = resolve_timezone(tz_name)
    # Prefer the canonical IANA key when the ZoneInfo resolved via fallback.
    try:
        ZoneInfo(tz_name)
        canonical = tz_name
    except ZoneInfoNotFoundError:
        canonical = DEFAULT_TIMEZONE

    if now is None:
        local = datetime.now(tz).replace(microsecond=0)
    else:
        if now.tzinfo is None:
            local = now.replace(tzinfo=tz, microsecond=0)
        else:
            local = now.astimezone(tz).replace(microsecond=0)

    utc = local.astimezone(timezone.utc)
    return {
        "utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "local": local.isoformat(),
        "timezone": canonical,
    }
