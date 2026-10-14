"""Deterministic local datetime ↔ UTC helpers.

No natural-language parsing. The LLM supplies a structured due
(absolute local datetime XOR relative amount+unit); this module
validates, attaches the configured IANA zone, and converts to UTC for
persistence.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from config import DEFAULT_TIMEZONE

# Re-export for callers that historically imported from this module.
__all__ = [
    "DEFAULT_TIMEZONE",
    "RELATIVE_UNITS",
    "format_local_label",
    "format_stored_as_local",
    "get_current_datetime_payload",
    "local_clock_hhmm",
    "local_naive_to_utc_iso",
    "resolve_due_fields",
    "resolve_timezone",
]

RELATIVE_UNITS = frozenset({
    "seconds",
    "minutes",
    "hours",
    "days",
    "weeks",
    "months",
    "years",
})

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


_LOCAL_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_local_date(value: object | None) -> date | None:
    """Validate a model-supplied YYYY-MM-DD (structured format only)."""
    raw = str(value or "").strip()
    if not raw or not _LOCAL_DATE.match(raw):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def stored_in_local_day(
    stored_iso: str,
    local_day: date,
    timezone_name: str | None = None,
) -> bool:
    """True when a stored UTC/offset ISO falls on `local_day` in the user tz."""
    raw = (stored_iso or "").strip()
    if not raw:
        return False
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    tz = resolve_timezone(timezone_name)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=tz)
    return stamp.astimezone(tz).date() == local_day


def format_day_label(
    local_day: date,
    timezone_name: str | None = None,
    *,
    now: datetime | None = None,
) -> str:
    """Spoken day: "today" / "tomorrow" relative to the user tz, else the date."""
    tz = resolve_timezone(timezone_name)
    current = (now or datetime.now(tz)).astimezone(tz).date()
    if local_day == current:
        return "today"
    if local_day == current + timedelta(days=1):
        return "tomorrow"
    if local_day == current - timedelta(days=1):
        return "yesterday"
    return f"{_MONTHS[local_day.month - 1]} {local_day.day}, {local_day.year}"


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


def _blank(value: object | None) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False


# Models often fill optional schema arms with junk ("none", 0, lone
# "minutes") instead of omitting them. Treat those as absent.
_PLACEHOLDER_TOKENS = frozenset({
    "",
    "none",
    "null",
    "n/a",
    "na",
    "-",
    "undefined",
})


def _placeholder_relative_amount(value: object | None) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in _PLACEHOLDER_TOKENS or raw == "0":
            return True
        try:
            return int(raw) == 0
        except ValueError:
            return False
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return value == 0
    return False


def _placeholder_relative_unit(value: object | None) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in _PLACEHOLDER_TOKENS
    return False


def _scrub_due_placeholders(
    *,
    due_type: str,
    local_datetime: str | None,
    relative_amount: int | None,
    relative_unit: str | None,
) -> tuple[str | None, int | None, str | None]:
    """Drop schema-fill noise before XOR validation.

    Live failure: due_type=absolute + local_datetime + relative_amount=0
    or relative_unit=\"minutes\" → hard error spoken to the user.
    """
    kind = (due_type or "").strip().lower()
    local = None if _blank(local_datetime) else str(local_datetime).strip()
    if isinstance(local, str) and local.lower() in _PLACEHOLDER_TOKENS:
        local = None

    amount: int | None = relative_amount
    unit: str | None = relative_unit
    if _placeholder_relative_amount(amount):
        amount = None
    if _placeholder_relative_unit(unit):
        unit = None

    # Absolute + clock: a lone relative_unit (no positive amount) is
    # always schema noise — models send relative_unit="minutes".
    if kind == "absolute" and local is not None and amount is None:
        unit = None

    return local, amount, unit


def _add_calendar_months(local: datetime, months: int) -> datetime:
    """Add calendar months; clamp day to last valid day of target month."""
    month_index = local.month - 1 + months
    year = local.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    day = min(local.day, last_day)
    return local.replace(year=year, month=month, day=day)


def relative_offset_to_local(
    *,
    amount: int,
    unit: str,
    timezone_name: str | None = None,
    now: datetime | None = None,
) -> tuple[datetime | None, dict | None]:
    """Apply a structured relative offset to now in the user timezone."""
    try:
        n = int(amount)
    except (TypeError, ValueError):
        return None, {
            "ok": False,
            "error": "relative_amount must be a positive integer",
        }
    if n <= 0:
        return None, {
            "ok": False,
            "error": "relative_amount must be a positive integer",
        }

    unit_key = (unit or "").strip().lower()
    if unit_key not in RELATIVE_UNITS:
        return None, {
            "ok": False,
            "error": (
                f"relative_unit must be one of "
                f"{sorted(RELATIVE_UNITS)} (got {unit!r})"
            ),
        }

    tz = resolve_timezone(timezone_name)
    if now is None:
        clock = datetime.now(tz).replace(microsecond=0)
    elif now.tzinfo is None:
        clock = now.replace(tzinfo=tz, microsecond=0)
    else:
        clock = now.astimezone(tz).replace(microsecond=0)

    if unit_key == "seconds":
        local = clock + timedelta(seconds=n)
    elif unit_key == "minutes":
        local = clock + timedelta(minutes=n)
    elif unit_key == "hours":
        local = clock + timedelta(hours=n)
    elif unit_key == "days":
        local = clock + timedelta(days=n)
    elif unit_key == "weeks":
        local = clock + timedelta(weeks=n)
    elif unit_key == "months":
        local = _add_calendar_months(clock, n)
    else:  # years
        local = _add_calendar_months(clock, n * 12)

    return local, None


def resolve_due_fields(
    *,
    due_type: str,
    local_datetime: str | None = None,
    relative_amount: int | None = None,
    relative_unit: str | None = None,
    timezone_name: str | None = None,
    now: datetime | None = None,
) -> tuple[dict | None, str | None, str | None, dict | None]:
    """Validate a discriminated due and freeze UTC + local label.

    Returns ``(due, due_utc, local_label, error_dict)``.
    ``due`` is the nested source-of-truth shape:
    ``{"type": "absolute", "local_datetime": "..."}`` or
    ``{"type": "relative", "amount": N, "unit": "..."}``.
    """
    kind = (due_type or "").strip().lower()
    local_datetime, relative_amount, relative_unit = _scrub_due_placeholders(
        due_type=kind,
        local_datetime=local_datetime,
        relative_amount=relative_amount,
        relative_unit=relative_unit,
    )
    has_local = not _blank(local_datetime)
    has_amount = relative_amount is not None and not (
        isinstance(relative_amount, str) and not str(relative_amount).strip()
    )
    has_unit = not _blank(relative_unit)

    if kind not in {"absolute", "relative"}:
        return None, None, None, {
            "ok": False,
            "error": (
                "due_type must be 'absolute' or 'relative' "
                f"(got {due_type!r})"
            ),
        }

    if kind == "absolute":
        if has_amount or has_unit:
            return None, None, None, {
                "ok": False,
                "error": (
                    "due_type=absolute must not include "
                    "relative_amount or relative_unit"
                ),
            }
        if not has_local:
            return None, None, None, {
                "ok": False,
                "error": "due_type=absolute requires local_datetime",
            }
        raw = str(local_datetime).strip()
        due_utc, local_label, err = local_naive_to_utc_iso(
            raw,
            timezone_name,
        )
        if err is not None:
            return None, None, None, err
        due = {"type": "absolute", "local_datetime": raw}
        return due, due_utc, local_label, None

    # relative
    if has_local:
        return None, None, None, {
            "ok": False,
            "error": (
                "due_type=relative must not include local_datetime"
            ),
        }
    if not has_amount:
        return None, None, None, {
            "ok": False,
            "error": "due_type=relative requires relative_amount",
        }
    if not has_unit:
        return None, None, None, {
            "ok": False,
            "error": "due_type=relative requires relative_unit",
        }

    try:
        amount_int = int(relative_amount)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None, None, None, {
            "ok": False,
            "error": "relative_amount must be a positive integer",
        }

    unit_key = str(relative_unit).strip().lower()
    local, err = relative_offset_to_local(
        amount=amount_int,
        unit=unit_key,
        timezone_name=timezone_name,
        now=now,
    )
    if err is not None:
        return None, None, None, err
    assert local is not None

    due_utc = (
        local.astimezone(timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    local_label = format_local_label(local)
    due = {
        "type": "relative",
        "amount": amount_int,
        "unit": unit_key,
    }
    return due, due_utc, local_label, None
