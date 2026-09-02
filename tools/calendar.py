from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from config import (
    GOOGLE_CALENDAR_TOKEN,
    GOOGLE_CREDENTIALS,
    GOOGLE_CALENDAR_SCOPES,
    ensure_dirs,
)

NOT_CONFIGURED_MSG = (
    "Google Calendar isn't connected yet. "
    "Download OAuth credentials to "
    f"{GOOGLE_CREDENTIALS} and run: make calendar-auth"
)


def _require_google_libs():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            "Google Calendar dependencies are missing. Run: make install"
        ) from exc
    return Request, Credentials, InstalledAppFlow, build


def is_configured() -> bool:
    return GOOGLE_CREDENTIALS.exists() and GOOGLE_CALENDAR_TOKEN.exists()


def authenticate() -> None:
    ensure_dirs()
    Request, Credentials, InstalledAppFlow, _build = _require_google_libs()

    if not GOOGLE_CREDENTIALS.exists():
        raise FileNotFoundError(
            "Missing Google OAuth credentials.\n"
            f"Save your client file as: {GOOGLE_CREDENTIALS}\n"
            "Create one at: https://console.cloud.google.com/apis/credentials"
        )

    creds = None
    if GOOGLE_CALENDAR_TOKEN.exists():
        creds = Credentials.from_authorized_user_file(
            str(GOOGLE_CALENDAR_TOKEN),
            GOOGLE_CALENDAR_SCOPES,
        )

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(GOOGLE_CREDENTIALS),
                GOOGLE_CALENDAR_SCOPES,
            )
            creds = flow.run_local_server(port=0)

        GOOGLE_CALENDAR_TOKEN.write_text(creds.to_json())

    print(f"✓ Google Calendar connected")
    print(f"  Token saved to: {GOOGLE_CALENDAR_TOKEN}")


from google.auth.exceptions import RefreshError


def _get_service():
    Request, Credentials, _, build = _require_google_libs()

    if not GOOGLE_CREDENTIALS.exists():
        raise RuntimeError(NOT_CONFIGURED_MSG)

    if not GOOGLE_CALENDAR_TOKEN.exists():
        raise RuntimeError(NOT_CONFIGURED_MSG)

    creds = Credentials.from_authorized_user_file(
        str(GOOGLE_CALENDAR_TOKEN),
        GOOGLE_CALENDAR_SCOPES,
    )

    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError as exc:
                raise RuntimeError(
                    "Google Calendar authorization was revoked or expired. "
                    "Run: make calendar-auth"
                ) from exc

            GOOGLE_CALENDAR_TOKEN.write_text(creds.to_json())
        else:
            raise RuntimeError(
                "Google Calendar authorization is invalid. "
                "Run: make calendar-auth"
            )

    return build("calendar", "v3", credentials=creds)


def _timezone(cfg: dict) -> ZoneInfo:
    name = cfg.get("calendar_timezone", "America/Argentina/Buenos_Aires")
    return ZoneInfo(name)


def _parse_event_time(event: dict, tz: ZoneInfo) -> datetime | None:
    start = event.get("start", {})
    raw = start.get("dateTime") or start.get("date")
    if not raw:
        return None

    if "T" in raw:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return value.astimezone(tz)

    return datetime.fromisoformat(raw).replace(tzinfo=tz)


def _format_time(when: datetime) -> str:
    return when.strftime("%I:%M %p").lstrip("0")


def _format_event_line(event: dict, tz: ZoneInfo) -> str:
    when = _parse_event_time(event, tz)
    title = event.get("summary") or "Untitled event"
    if when is None:
        return f"  • {title}"
    if when.hour == 0 and when.minute == 0 and "date" in event.get("start", {}):
        return f"  • All day — {title}"
    return f"  • {_format_time(when)} — {title}"


def _speech_for_event(event: dict, tz: ZoneInfo, prefix: str = "") -> str:
    when = _parse_event_time(event, tz)
    title = event.get("summary") or "an untitled event"
    if when is None:
        return f"{prefix}{title}."
    if "date" in event.get("start", {}) and "dateTime" not in event.get("start", {}):
        return f"{prefix}{title}, all day."
    return f"{prefix}{title} at {_format_time(when)}."


def _list_events(service, time_min: datetime, time_max: datetime, max_results: int = 10):
    result = service.events().list(
        calendarId="primary",
        timeMin=time_min.isoformat(),
        timeMax=time_max.isoformat(),
        maxResults=max_results,
        singleEvents=True,
        orderBy="startTime",
    ).execute()
    return result.get("items", [])


def get_calendar(mode: str, cfg: dict) -> dict:
    service = _get_service()
    tz = _timezone(cfg)
    now = datetime.now(tz)

    if mode == "next":
        events = _list_events(
            service,
            now,
            now + timedelta(days=7),
            max_results=1,
        )
        if not events:
            speech = "You don't have any upcoming meetings."
            detail = "[tool:calendar] No upcoming events in the next 7 days."
            return {"speech": speech, "detail": detail}

        event = events[0]
        speech = _speech_for_event(event, tz, prefix="Your next meeting is ")
        detail = "[tool:calendar] Next event\n" + _format_event_line(event, tz)
        return {"speech": speech, "detail": detail}

    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    events = _list_events(service, day_start, day_end, max_results=10)

    if not events:
        speech = "You have nothing on your calendar today."
        detail = "[tool:calendar] No events today."
        return {"speech": speech, "detail": detail}

    lines = ["[tool:calendar] Today"]
    lines.extend(_format_event_line(event, tz) for event in events)

    count = len(events)
    if count == 1:
        speech = "You have one event today. " + _speech_for_event(events[0], tz)
    else:
        preview = ". ".join(
            _speech_for_event(event, tz).rstrip(".")
            for event in events[:3]
        )
        speech = f"You have {count} events today. {preview}."
        if count > 3:
            speech += f" And {count - 3} more."

    return {"speech": speech, "detail": "\n".join(lines)}
