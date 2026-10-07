"""Contract tests for discriminated due (absolute XOR relative)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from config import DEFAULT_TIMEZONE
from state.jarvis_state import JarvisState
from tools import task_tools
from tools.datetime_convert import resolve_due_fields


TZ = ZoneInfo(DEFAULT_TIMEZONE)
NOW = datetime(2026, 9, 28, 12, 0, 0, tzinfo=TZ)


def test_absolute_ok_relative_fields_none():
    due, utc, label, err = resolve_due_fields(
        due_type="absolute",
        local_datetime="2026-09-29T09:00:00",
        relative_amount=None,
        relative_unit=None,
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is None
    assert due == {
        "type": "absolute",
        "local_datetime": "2026-09-29T09:00:00",
    }
    assert utc == "2026-09-29T12:00:00Z"
    assert "09:00" in (label or "")


def test_relative_ok_ten_minutes():
    due, utc, label, err = resolve_due_fields(
        due_type="relative",
        local_datetime=None,
        relative_amount=10,
        relative_unit="minutes",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is None
    assert due == {"type": "relative", "amount": 10, "unit": "minutes"}
    assert utc == "2026-09-28T15:10:00Z"
    assert label is not None


def test_relative_ok_one_second():
    due, utc, _label, err = resolve_due_fields(
        due_type="relative",
        relative_amount=1,
        relative_unit="seconds",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is None
    assert due["unit"] == "seconds"
    assert utc == "2026-09-28T15:00:01Z"


def test_relative_ok_one_year():
    due, utc, _label, err = resolve_due_fields(
        due_type="relative",
        relative_amount=1,
        relative_unit="years",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is None
    assert due == {"type": "relative", "amount": 1, "unit": "years"}
    assert utc == "2027-09-28T15:00:00Z"


def test_invalid_absolute_plus_relative_fields():
    _due, _utc, _label, err = resolve_due_fields(
        due_type="absolute",
        local_datetime="2026-09-29T09:00:00",
        relative_amount=10,
        relative_unit="minutes",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is not None
    assert "absolute" in err["error"].lower()


def test_absolute_scrubs_placeholder_relative_fields():
    """Live bug: 'at 17pm today' → absolute + relative_amount=0 / unit=minutes."""
    cases = [
        {"relative_amount": 0, "relative_unit": "minutes"},
        {"relative_amount": 0, "relative_unit": None},
        {"relative_amount": None, "relative_unit": "minutes"},
        {"relative_amount": "none", "relative_unit": "none"},
        {"relative_amount": "0", "relative_unit": "null"},
    ]
    for extra in cases:
        due, utc, label, err = resolve_due_fields(
            due_type="absolute",
            local_datetime="2026-10-07T17:00:00",
            timezone_name=DEFAULT_TIMEZONE,
            now=NOW,
            **extra,
        )
        assert err is None, extra
        assert due == {
            "type": "absolute",
            "local_datetime": "2026-10-07T17:00:00",
        }
        assert utc is not None
        assert "17:00" in (label or "")


def test_invalid_relative_missing_unit():
    _due, _utc, _label, err = resolve_due_fields(
        due_type="relative",
        local_datetime=None,
        relative_amount=10,
        relative_unit=None,
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is not None
    assert "relative_unit" in err["error"]


def test_invalid_relative_missing_amount():
    _due, _utc, _label, err = resolve_due_fields(
        due_type="relative",
        local_datetime=None,
        relative_amount=None,
        relative_unit="minutes",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is not None
    assert "relative_amount" in err["error"]


def test_invalid_absolute_missing_local_datetime():
    _due, _utc, _label, err = resolve_due_fields(
        due_type="absolute",
        local_datetime=None,
        relative_amount=None,
        relative_unit=None,
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is not None
    assert "local_datetime" in err["error"]


def test_invalid_relative_with_local_datetime():
    _due, _utc, _label, err = resolve_due_fields(
        due_type="relative",
        local_datetime="2026-09-29T09:00:00",
        relative_amount=10,
        relative_unit="minutes",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is not None
    assert "local_datetime" in err["error"].lower()


def test_invalid_unknown_due_type():
    _due, _utc, _label, err = resolve_due_fields(
        due_type="whenever",
        local_datetime="2026-09-29T09:00:00",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is not None
    assert "due_type" in err["error"]


def test_invalid_relative_amount_non_positive():
    _due, _utc, _label, err = resolve_due_fields(
        due_type="relative",
        relative_amount=0,
        relative_unit="minutes",
        timezone_name=DEFAULT_TIMEZONE,
        now=NOW,
    )
    assert err is not None


def test_propose_absolute_and_relative_via_tools(tmp_path, monkeypatch):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    abs_ok = task_tools.tasks_propose_deadline(
        title="Call Natalia",
        due_type="absolute",
        local_datetime="2026-09-29T09:00:00",
        relative_amount=None,
        relative_unit=None,
    )
    assert abs_ok["ok"] is True
    assert abs_ok["pending"]["due"]["type"] == "absolute"
    assert abs_ok["pending"]["due_utc"] == "2026-09-29T12:00:00Z"
    task_tools.tasks_confirm_pending()

    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return NOW.replace(tzinfo=None)
            return NOW.astimezone(tz)

    monkeypatch.setattr(
        "tools.datetime_convert.datetime",
        _FixedDateTime,
    )
    rel_ok = task_tools.tasks_propose_deadline(
        title="Buy gifts",
        due_type="relative",
        local_datetime=None,
        relative_amount=10,
        relative_unit="minutes",
    )
    assert rel_ok["ok"] is True
    assert rel_ok["pending"]["due"] == {
        "type": "relative",
        "amount": 10,
        "unit": "minutes",
    }
    assert rel_ok["pending"]["due_utc"] == "2026-09-28T15:10:00Z"
    task_tools.tasks_confirm_pending()

    both = task_tools.tasks_propose_deadline(
        title="Bad",
        due_type="absolute",
        local_datetime="2026-09-29T09:00:00",
        relative_amount=10,
        relative_unit="minutes",
    )
    assert both["ok"] is False
    assert "absolute" in both["error"].lower()

    # Live bug: model fills optional relative arms with placeholders.
    scrubbed = task_tools.tasks_propose_deadline(
        title="Hang out with Sofia",
        due_type="absolute",
        local_datetime="2026-10-07T17:00:00",
        relative_amount=0,
        relative_unit="minutes",
    )
    assert scrubbed["ok"] is True
    assert scrubbed["pending"]["due"]["type"] == "absolute"
    assert scrubbed["pending"]["due"]["local_datetime"] == (
        "2026-10-07T17:00:00"
    )
