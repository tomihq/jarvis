from datetime import datetime
from pathlib import Path
import time

import ollama

from features.session.session_memory import SessionMemory
from tools.registry import weather
from tools.calendar import get_calendar


MODEL = "qwen3:0.6b"
MAX_HISTORY_MESSAGES = 12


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


class Agent:
    def __init__(self, cfg: dict, memory: SessionMemory):
        self.cfg = cfg
        self.history = memory

    def reset(self) -> None:
        self.history.clear()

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

    def _trim_history(self) -> None:
        if len(self.history) > MAX_HISTORY_MESSAGES:
            self.history = self.history[-MAX_HISTORY_MESSAGES:]

    def _remember_user(self, text: str) -> None:
        self.history.append(
            {
                "role": "user",
                "content": text,
            }
        )

        self._trim_history()

    def _remember_assistant(self, text: str) -> None:
        self.history.append(
            {
                "role": "assistant",
                "content": text,
            }
        )

        self._trim_history()

    def ask(self, text: str) -> str:
        self.memory.remember_user(text)

        messages = [
            self._system_message(),
            *self.history.history(),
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

            self._remember_assistant(answer)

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
                self._remember_assistant(answer)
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

                self._remember_assistant(answer)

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