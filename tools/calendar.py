from datetime import datetime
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
        from google.auth.exceptions import RefreshError
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            "Google Calendar dependencies are missing. Run: make install"
        ) from exc

    return Request, RefreshError, Credentials, InstalledAppFlow, build


def is_configured() -> bool:
    return (
        GOOGLE_CREDENTIALS.exists()
        and GOOGLE_CALENDAR_TOKEN.exists()
    )


def authenticate() -> None:
    ensure_dirs()

    (
        Request,
        RefreshError,
        Credentials,
        InstalledAppFlow,
        _build,
    ) = _require_google_libs()

    if not GOOGLE_CREDENTIALS.exists():
        raise FileNotFoundError(
            "Missing Google OAuth credentials.\n"
            f"Save your client file as: {GOOGLE_CREDENTIALS}\n"
            "Create one at: "
            "https://console.cloud.google.com/apis/credentials"
        )

    creds = None

    if GOOGLE_CALENDAR_TOKEN.exists():
        creds = Credentials.from_authorized_user_file(
            str(GOOGLE_CALENDAR_TOKEN),
            GOOGLE_CALENDAR_SCOPES,
        )

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())

            except RefreshError:
                print("⚠️ Google Calendar token expired or revoked.")
                print("🔐 Starting a new authorization flow...")

                flow = InstalledAppFlow.from_client_secrets_file(
                    str(GOOGLE_CREDENTIALS),
                    GOOGLE_CALENDAR_SCOPES,
                )

                creds = flow.run_local_server(port=0)

        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(GOOGLE_CREDENTIALS),
                GOOGLE_CALENDAR_SCOPES,
            )

            creds = flow.run_local_server(port=0)

        GOOGLE_CALENDAR_TOKEN.write_text(creds.to_json())

    print("✓ Google Calendar connected")
    print(f"  Token saved to: {GOOGLE_CALENDAR_TOKEN}")


def _get_service():
    (
        Request,
        RefreshError,
        Credentials,
        _InstalledAppFlow,
        build,
    ) = _require_google_libs()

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

    return build(
        "calendar",
        "v3",
        credentials=creds,
    )


def _parse_datetime(value: str) -> datetime:
    """
    Parse an ISO 8601 datetime.

    If no timezone is provided, assume Argentina/Buenos Aires.
    """
    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        dt = dt.replace(
            tzinfo=ZoneInfo("America/Argentina/Buenos_Aires")
        )

    return dt

def calendar_events(start: str, end: str) -> dict:
    """
    Get the user's Google Calendar events between two datetimes.

    Args:
        start: Start datetime in ISO 8601 format.
        end: End datetime in ISO 8601 format.
    """

    service = _get_service()

    time_min = _parse_datetime(start)
    time_max = _parse_datetime(end)

    if time_max <= time_min:
        raise ValueError(
            "The 'end' datetime must be after 'start'."
        )

    result = service.events().list(
        calendarId="primary",
        timeMin=time_min.isoformat(),
        timeMax=time_max.isoformat(),
        maxResults=50,
        singleEvents=True,
        orderBy="startTime",
    ).execute()

    events = result.get("items", [])

    return {
        "count": len(events),
        "events": [
            {
                "id": event.get("id"),
                "summary": event.get("summary"),
                "description": event.get("description"),
                "location": event.get("location"),
                "start": event.get("start"),
                "end": event.get("end"),
                "status": event.get("status"),
                "html_link": event.get("htmlLink"),
            }
            for event in events
        ],
    }