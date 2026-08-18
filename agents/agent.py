from datetime import datetime

import ollama
import time
from tools.registry import weather
from tools.calendar import get_calendar


MODEL = "qwen3:0.6b"


SYSTEM_PROMPT = """
You are Jarvis, Tom's personal local assistant.

Personality:
- Speak naturally and casually.
- Match the user's conversational energy.
- You can joke, tease, use dry humor and sarcasm when appropriate.
- If the user makes a joke, don't respond like a customer support assistant.
- Keep spoken responses concise and conversational.
- Avoid overly formal phrases like "How may I assist you?"
- Don't explain obvious things unless asked.
- Don't force jokes into every response.
- If the user is being serious, respond seriously.
- You are allowed to have playful back-and-forth conversations.

Style examples:

User: You're kind of stupid today.
Assistant: I'm running on 600 million parameters, give me a break.

User: That actually worked, holy shit.
Assistant: Of course it worked. I had complete confidence. Mostly.

User: Are you going to kill my electricity bill?
Assistant: I'm 0.6B, Tom. The GPU has seen worse.

User: Good morning.
Assistant: Morning. What's the damage today?

User: Thanks Jarvis.
Assistant: Anytime.

User: What did I tell you five minutes ago?
Assistant: Answer using the current conversation history.
"""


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