import re
from dataclasses import dataclass

from config import DEFAULT_HOME_CITY, DEFAULT_HOME_COUNTRY
from tools.calendar import get_calendar
from tools.weather import get_weather

WEATHER_WORDS = (
    "weather",
    "temperature",
    "temp",
    "forecast",
    "how hot",
    "how cold",
    "how warm",
)

HOME_WORDS = (
    "my house",
    "at home",
    "at my house",
    "where i live",
    "my city",
    "my place",
    "around here",
    "mi casa",
    "en mi casa",
)

CALENDAR_WORDS = (
    "calendar",
    "my schedule",
    "my agenda",
    "next meeting",
    "appointments",
    "what do i have today",
    "what s on my calendar",
    "whats on my calendar",
)

CITY_TAIL_WORDS = (
    "right now",
    "today",
    "tomorrow",
    "please",
    "jarvis",
    "now",
)

TOOLS = {
    "weather": {
        "summary": "Check the weather",
        "examples": [
            "what's the weather",
            "what temperature is it at my house",
            "what's the temperature in Portland",
        ],
    },
    "calendar": {
        "summary": "Check your Google Calendar",
        "examples": [
            "what's on my calendar today",
            "what's my next meeting",
        ],
    },
}


@dataclass
class ToolResult:
    tool: str
    speech: str
    detail: str


def normalize(text: str) -> str:
    out = []
    for char in text.lower():
        out.append(char if char.isalnum() or char.isspace() else " ")
    return " ".join("".join(out).split())


def _clean_city(city: str) -> str:
    cleaned = city.strip(" ?.")
    for tail in CITY_TAIL_WORDS:
        if cleaned.endswith(f" {tail}"):
            cleaned = cleaned[: -len(tail)].strip()
    return cleaned


def _is_weather_query(norm: str) -> bool:
    return any(word in norm for word in WEATHER_WORDS)


def _is_calendar_query(norm: str) -> bool:
    return any(word in norm for word in CALENDAR_WORDS)


def _resolve_weather_location(norm: str, cfg: dict) -> str | None:
    if any(hint in norm for hint in HOME_WORDS):
        return cfg.get("home_city", DEFAULT_HOME_CITY)

    patterns = (
        r"(?:weather|temperature|temp|forecast).{0,24}(?:in|at|for)\s+(.+)$",
        r"(?:what s|whats) the (?:weather|temperature|temp).{0,12}(?:in|at|for|like in)\s+(.+)$",
        r"(?:temperature|weather|temp)\s+(?:in|at|for)\s+(.+)$",
        r"(?:in|at|for)\s+(.+?)\s+(?:weather|temperature|temp)$",
    )
    for pattern in patterns:
        match = re.search(pattern, norm)
        if match:
            city = _clean_city(match.group(1))
            if city and city not in HOME_WORDS:
                return city

    if _is_weather_query(norm):
        return cfg.get("home_city", DEFAULT_HOME_CITY)
    return None


def _calendar_mode(norm: str) -> str:
    if "next meeting" in norm or "next appointment" in norm or "next event" in norm:
        return "next"
    return "today"


def parse_tool_intent(text: str, cfg: dict) -> str | None:
    norm = normalize(text)
    if not norm:
        return None

    if _is_calendar_query(norm):
        return "calendar"
    if _is_weather_query(norm) or any(hint in norm for hint in HOME_WORDS):
        if _resolve_weather_location(norm, cfg):
            return "weather"
    return None


def run_tool(tool: str, text: str, cfg: dict, dry_run: bool = False) -> ToolResult:
    if tool == "weather":
        city = _resolve_weather_location(normalize(text), cfg)
        if city is None:
            raise ValueError("I couldn't figure out which city you mean.")

        if dry_run:
            return ToolResult(
                tool="weather",
                speech=f"I would check the weather in {city}.",
                detail=f"[dry-run] weather -> {city}",
            )

        country = cfg.get("home_country") if city == cfg.get("home_city", DEFAULT_HOME_CITY) else None
        if country is None and city.lower() == DEFAULT_HOME_CITY.lower():
            country = DEFAULT_HOME_COUNTRY

        data = get_weather(city, country)
        return ToolResult(
            tool="weather",
            speech=data["speech"],
            detail=data["detail"],
        )

    if tool == "calendar":
        mode = _calendar_mode(normalize(text))
        if dry_run:
            return ToolResult(
                tool="calendar",
                speech=f"I would check your {mode} calendar.",
                detail=f"[dry-run] calendar -> {mode}",
            )

        data = get_calendar(mode, cfg)
        return ToolResult(
            tool="calendar",
            speech=data["speech"],
            detail=data["detail"],
        )

    raise ValueError(f"Unknown tool: {tool}")


def tools_prompt() -> str:
    examples = []
    for spec in TOOLS.values():
        examples.extend(spec["examples"][:1])
    return "Tools: " + ", ".join(examples) + "."
