from datetime import datetime
from pathlib import Path
import time

import ollama

from features.session.session_memory import SessionMemory
from tools.registry import weather
from tools.calendar import get_calendar
from tools.web_search import web_search
from config import MODEL

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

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
    "weather": weather,
    "web_search": web_search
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
    "web_search": {
        "summary": "Search the internet",
        "example": "What's Emma Stone doing lately?",
    },
}


class Agent:
    def __init__(self, cfg: dict, memory: SessionMemory):
        self.cfg = cfg
        self.memory = memory

    def _system_message(self) -> dict:
        now = datetime.now().astimezone()

        return {
            "role": "system",
            "content": (
                SYSTEM_PROMPT
                + f"\nCurrent datetime: {now.isoformat()}"
                + f"\nTimezone: "
                + f"{self.cfg.get('calendar_timezone', 'America/Argentina/Buenos_Aires')}"
                + f"\nHome city: "
                + f"{self.cfg.get('home_city', 'Buenos Aires')}"
                + f"\nHome country: "
                + f"{self.cfg.get('home_country', 'Argentina')}"
            ),
        }

    def ask(self, text: str) -> str:
        # Guarda lo que dijo el usuario en la memoria compartida.
        self.memory.remember_user(text)

        messages = [
            {
                "role": "system",
                "content": (
                    self._system_message()["content"]
                    + "\n\n"
                    + self.memory.events_context()
                ),
            },
            *self.memory.history(),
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

        # ─────────────────────────────────────────
        # No tool required
        # ─────────────────────────────────────────

        if not response.message.tool_calls:
            answer = response.message.content.strip()

            self.memory.remember_assistant(answer)

            return answer

        # ─────────────────────────────────────────
        # Tool calls
        # ─────────────────────────────────────────

        for call in response.message.tool_calls:
            name = call.function.name
            arguments = call.function.arguments

            tool = TOOLS.get(name)

            if tool is None:
                answer = f"I can't use the requested tool: {name}."

                self.memory.remember_assistant(answer)

                return answer

            print(
                f"[agent:tool] "
                f"name={name} "
                f"args={arguments}"
            )

            try:
                result = tool(**arguments)

            except Exception as exc:
                print(
                    f"[agent:tool:error] "
                    f"{exc}"
                )

                answer = "I couldn't complete that request."

                self.memory.remember_assistant(answer)

                return answer

            print(
                f"[agent:tool-result] "
                f"{result}"
            )

            messages.append(
                {
                    "role": "tool",
                    "tool_name": name,
                    "content": str(result),
                }
            )

        # ─────────────────────────────────────────
        # Final response after tool execution
        # ─────────────────────────────────────────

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

        answer = final.message.content.strip()

        self.memory.remember_assistant(answer)

        return answer