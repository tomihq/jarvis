from datetime import datetime

import ollama
import time
from tools.registry import weather
from tools.calendar import get_calendar

from pathlib import Path

MODEL = "qwen3:0.6b"


PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PERSONALITY_PROMPT = (
    PROMPTS_DIR / "personality.txt"
).read_text(encoding="utf-8")

SYSTEM_PROMPT = (
    (PROMPTS_DIR / "system.txt").read_text(encoding="utf-8")
    + "\n\n"
    + (PROMPTS_DIR / "personality.txt").read_text(encoding="utf-8")
)

def calendar_events(start: str, end: str) -> dict:
    """
    Get the user's Google Calendar events between two datetimes.

    Args:
        start: Start datetime in ISO 8601 format.
        end: End datetime in ISO 8601 format.
    """

    return get_calendar(start, end)


TOOLS = {
    "calendar_events": calendar_events,
    "weather": weather
}

TOOL_METADATA = {
    "weather": {
        "summary": "Check the weather",
        "example": "What's the weather in Buenos Aires?",
    },
    "calendar_events": {
        "summary": "Check your Google Calendar",
        "example": "What do I have tomorrow?",
    },
}


def ask_agent(text: str, cfg: dict) -> str:
    now = datetime.now().astimezone()

    messages = [
        {
            "role": "system",
            "content": (
                SYSTEM_PROMPT
                + f"\nCurrent datetime: {now.isoformat()}"
                + f"\nTimezone: {cfg.get('calendar_timezone', 'America/Argentina/Buenos_Aires')}"
                + f"\nHome city: {cfg.get('home_city', 'Buenos Aires')}"
                + f"\nHome country: {cfg.get('home_country', 'Argentina')}"
            ),
        },
        {
            "role": "user",
            "content": text,
        },
    ]

    start = time.perf_counter()

    response = ollama.chat(
        model=MODEL,
        messages=messages,
        tools=list(TOOLS.values()),
        keep_alive="5m",
    )

    print(
    f"[agent:timing] first inference: "
    f"{time.perf_counter() - start:.2f}s"
)

    messages.append(response.message)

    if not response.message.tool_calls:
        return response.message.content

    for call in response.message.tool_calls:
        name = call.function.name
        arguments = call.function.arguments

        tool = TOOLS.get(name)

        if tool is None:
            return f"I can't use the requested tool: {name}."

        print(f"[agent] tool={name} args={arguments}")

        try:
            result = tool(**arguments)
        except Exception as exc:
            print(f"[agent] tool error: {exc}")
            return "I couldn't complete that request."

        messages.append(
            {
                "role": "tool",
                "tool_name": name,
                "content": str(result),
            }
        )

    start = time.perf_counter()

    final = ollama.chat(
        model=MODEL,
        messages=messages,
        tools=list(TOOLS.values()),
        keep_alive="5m",
    )

    print(
    f"[agent:timing] final inference: "
    f"{time.perf_counter() - start:.2f}s"
    )

    return final.message.content