"""Task-domain speech helpers. Host yes/no lives in ``state.confirmation``."""

from __future__ import annotations

from typing import Any

from state.confirmation import mutation_ask, try_host_resolve

__all__ = [
    "mutation_ask",
    "try_host_resolve",
    "_create_task_speech",
]


def _create_task_speech(result: dict[str, Any]) -> str | None:
    if result.get("ok") is not True:
        return f"Couldn't add that: {result.get('error', 'error')}"
    tasks = result.get("tasks") or []
    task = result.get("task")
    if task:
        tasks = [task]
    titles = [
        str(t.get("title") or "").strip()
        for t in tasks
        if str(t.get("title") or "").strip()
    ]
    if not titles:
        return "Done — task added."
    if len(titles) == 1:
        return f'Done — added "{titles[0]}".'
    body = ", ".join(f'"{t}"' for t in titles)
    return f"Done — added {body}."
