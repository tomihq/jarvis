import json
import time

import ollama

from commands import COMMANDS


ROUTER_MODEL = "qwen3:0.6b"


ROUTER_PROMPT = """
You are an intent classifier for Jarvis.

Your ONLY job is to determine whether the user's message requests
one of the available local computer actions.

Available actions:

- unlock: unlock the computer
- lock: lock the computer
- terminal: open a terminal
- vscode: open Visual Studio Code
- firefox: open Firefox
- volume_up: increase volume
- volume_down: decrease volume
- mute: mute or unmute audio
- help: explain Jarvis capabilities

If the user is NOT requesting one of these actions, return null.

Conversation, questions, opinions, web searches and general requests
are NOT local actions.

Important:
Mentioning an action is not enough.
The user must actually be requesting that action.

Examples:

"Lock my computer please."
→ lock

"Could you lock the computer for me?"
→ lock

"Hey bro, can you open VS Code?"
→ vscode

"Can you lower the volume a little?"
→ volume_down

"What happens when you lock a computer?"
→ null

"Do you think I should lock my computer?"
→ null

"Someone told me you can help. Who is Emma Stone?"
→ null

"What can you do?"
→ help

Return only valid JSON in this exact format:

{"action": "lock"}

or:

{"action": null}

Do not explain your answer.
"""


def detect_intent(text: str) -> str | None:
    start = time.perf_counter()

    response = ollama.chat(
        model=ROUTER_MODEL,
        messages=[
            {
                "role": "system",
                "content": ROUTER_PROMPT,
            },
            {
                "role": "user",
                "content": text,
            },
        ],
        format="json",
        keep_alive="10m",
        options={
            "temperature": 0,
            "num_predict": 20,
        },
    )

    elapsed = time.perf_counter() - start

    print(
        f"[router:timing] {elapsed:.2f}s"
    )

    content = response.message.content.strip()

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        print(
            f"[router:error] Invalid JSON: {content!r}"
        )
        return None

    action = data.get("action")

    if action is None:
        print("[router] no local action")
        return None

    if action not in COMMANDS:
        print(
            f"[router:reject] Unknown action: {action!r}"
        )
        return None

    print(
        f"[router] action={action}"
    )

    return action