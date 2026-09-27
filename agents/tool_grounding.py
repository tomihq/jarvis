"""Keep final replies grounded in real tool results.

Domain-specific claim detectors live here so the agent loop only asks
"should I retry / replace / rewrite?" without knowing about Spotify, etc.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Any, Callable, Pattern

from features.plain_text import plain_title

ConfirmFn = Callable[[dict], str | None]

# Model sometimes "calls" tools as chat text: `.spotify_play("…")` /
# `tasks_create_with_reminder(\n  title=…\n)` mixed into the spoken reply.
# That must never reach TTS — only real response.message.tool_calls execute.
_PROSE_TOOL_CALL = re.compile(
    r"(?:^|[\s.])([a-z][a-z0-9_]*)\s*\(",
    re.IGNORECASE | re.MULTILINE,
)

_PROSE_TOOL_NUDGE = (
    '[Jarvis runtime] You wrote a tool call as plain text ({name}(...)). '
    "That does not run. Use the real tool-calling API for `{name}` now "
    "(structured tool_calls), then reply with a short confirmation based "
    "only on the tool result. Do not print function-call syntax."
)

_PROSE_TOOL_FALLBACK = (
    "I didn't actually run that action — I need to call the tool properly. "
    "Say it again and I'll do it."
)


@dataclass(frozen=True)
class ActionGroundingRule:
    """One action domain that must not be claimed without a tool call."""

    name: str
    tools: frozenset[str]
    claim_pattern: Pattern[str]
    nudge: str
    fallback: str
    confirmers: dict[str, ConfirmFn] = field(default_factory=dict)

    def enabled(self, active_tool_names: set[str]) -> bool:
        return bool(active_tool_names & self.tools)

    def claims(self, text: str) -> bool:
        return bool(text and self.claim_pattern.search(text))


@dataclass(frozen=True)
class GroundingVerdict:
    answer: str
    retry: bool = False
    nudge: str | None = None
    log: str | None = None


class ToolGrounding:
    """Per-turn state for action grounding across enabled rules."""

    def __init__(
        self,
        rules: list[ActionGroundingRule],
        active_tool_names: set[str],
    ) -> None:
        self._rules = [r for r in rules if r.enabled(active_tool_names)]
        self._tool_names = frozenset(active_tool_names)
        self._retried: set[str] = set()
        self._confirmations: dict[str, str] = {}

    def observe(self, tool_name: str, result: Any) -> None:
        if not isinstance(result, dict):
            return
        for rule in self._rules:
            confirmer = rule.confirmers.get(tool_name)
            if confirmer is None:
                continue
            text = confirmer(result)
            if text is not None:
                self._confirmations[rule.name] = text

    def _rule_for_tool(self, tool_name: str) -> ActionGroundingRule | None:
        for rule in self._rules:
            if tool_name in rule.tools:
                return rule
        return None

    def _prose_tool_name(self, answer: str) -> str | None:
        """Detect tool-call syntax embedded in prose (not whole-answer-only)."""
        for match in _PROSE_TOOL_CALL.finditer(answer or ""):
            name = match.group(1)
            if name in self._tool_names:
                return name
        return None

    def review(self, answer: str, tools_used: set[str]) -> GroundingVerdict:
        # Vision/explain turns never authorize actions — do not nudge or
        # rewrite toward any action tools.
        if "computer_inspect" in tools_used:
            return GroundingVerdict(answer=answer)

        # Fake in-band tool syntax (.spotify_play("…")) never executes.
        prose_name = self._prose_tool_name(answer)
        if prose_name is not None and prose_name not in tools_used:
            rule = self._rule_for_tool(prose_name)
            retry_key = rule.name if rule is not None else f"prose:{prose_name}"
            if retry_key not in self._retried:
                self._retried.add(retry_key)
                return GroundingVerdict(
                    answer=answer,
                    retry=True,
                    nudge=_PROSE_TOOL_NUDGE.format(name=prose_name),
                    log=(
                        f"prose tool call {prose_name!r} — "
                        "forcing tool retry"
                    ),
                )
            fallback = rule.fallback if rule is not None else _PROSE_TOOL_FALLBACK
            return GroundingVerdict(
                answer=fallback,
                log=(
                    f"prose tool call {prose_name!r} after retry — "
                    "replacing answer"
                ),
            )

        for rule in self._rules:
            used = bool(tools_used & rule.tools)
            if not (rule.claims(answer) and not used):
                continue
            if rule.name not in self._retried:
                self._retried.add(rule.name)
                return GroundingVerdict(
                    answer=answer,
                    retry=True,
                    nudge=rule.nudge,
                    log=(
                        f"ungrounded {rule.name} claim — "
                        "forcing tool retry"
                    ),
                )
            return GroundingVerdict(
                answer=rule.fallback,
                log=(
                    f"ungrounded {rule.name} claim after retry — "
                    "replacing answer"
                ),
            )

        for rule in self._rules:
            confirmed = self._confirmations.get(rule.name)
            if confirmed is not None:
                return GroundingVerdict(
                    answer=confirmed,
                    log=(
                        f"replacing answer with grounded "
                        f"{rule.name} confirmation"
                    ),
                )

        return GroundingVerdict(answer=answer)


def spotify_play_confirmation(result: dict) -> str:
    if result.get("error"):
        return f"Couldn't play that: {result['error']}"
    title = result.get("matched_title") or result.get("title")
    artists = result.get("matched_artists") or result.get("artists")
    if not title:
        return "Done."
    if artists:
        return f'Playing "{title}" by {artists}.'
    return f'Playing "{title}".'


def tv_launch_confirmation(result: dict) -> str:
    if result.get("error"):
        return f"Couldn't open that on the TV: {result['error']}"
    app = result.get("app") or result.get("target") or "the app"
    return f"Opened {app} on the TV."


def tv_stremio_confirmation(result: dict) -> str:
    if result.get("error") or result.get("ok") is False:
        err = result.get("error") or "unknown error"
        return f"Couldn't open that in Stremio: {err}"
    title = result.get("matched_title") or result.get("query") or "that"
    year = result.get("matched_year")
    kind = result.get("matched_type")
    label = f'"{title}"'
    if year:
        label += f" ({year})"
    if kind:
        return f"Opening {label} on Stremio."
    return f"Opening {label} on Stremio."


_APOS = r"['\u2019]?"


SPOTIFY_RULE = ActionGroundingRule(
    name="spotify",
    tools=frozenset(
        {
            "spotify_play",
            "spotify_pause",
            "spotify_resume",
            "spotify_next",
            "spotify_previous",
            "spotify_now_playing",
        }
    ),
    claim_pattern=re.compile(
        r"("
        # Positive / action claims
        r'Playing\s+"|'
        r"(^|\n)\s*Paused\.?\s*($|\n)|"
        r"(^|\n)\s*Resumed\.?\s*($|\n)|"
        r"(^|\n)\s*Skipped\.?\s*($|\n)|"
        r"(^|\n)\s*Next\.\s*($|\n)|"
        r"(^|\n)\s*Previous\.\s*($|\n)|"
        r"\b(I(" + _APOS + r"m| am)|Now)\s+playing\b|"
        r"\b(I(" + _APOS + r"ve| have)\s+)?(paused|resumed|skipped)\b|"
        r"\bI\s+played\b|"
        # Invented search / failure / capability refusal
        r"\bcould(n" + _APOS + r"t| not)\s+find\b.{0,100}\b"
        r"(spotify|track|song|artist|play)\b|"
        r"\bno\s+(specific\s+)?(track|song|artist)\b.{0,60}\bspotify\b|"
        r"\b(not|no)\s+known\s+music\b.{0,40}\bspotify\b|"
        r"\bcould(n" + _APOS + r"t| not)\s+find\s+a\s+way\s+to\s+play\b|"
        r"\b(don" + _APOS + r"t|do\s+not|can" + _APOS + r"t|cannot)\s+have\b"
        r".{0,40}\b(music|track|song|artist)\b|"
        r"\b(don" + _APOS + r"t|do\s+not)\s+have\s+any\s+music\b|"
        r"\b(don" + _APOS + r"t|do\s+not|can" + _APOS + r"t|cannot)\s+have\s+"
        r"(direct\s+)?access\s+to\s+spotify\b|"
        r"\b(can" + _APOS + r"t|cannot)\s+play\b.{0,40}\bspotify\b|"
        r"\bno\s+(direct\s+)?access\s+to\s+(spotify|music)\b"
        r")",
        re.IGNORECASE | re.DOTALL,
    ),
    nudge=(
        "[Jarvis runtime] You claimed a Spotify result (playing, a search "
        "failure, OR that you lack Spotify) without calling a Spotify tool "
        "this turn. Spotify tools ARE available — call the correct one now "
        "(spotify_play / spotify_pause / spotify_resume / spotify_next / "
        "spotify_previous / spotify_now_playing), then confirm using only "
        "that tool's result. Never invent a match failure or refuse Spotify "
        "when these tools are listed."
    ),
    fallback=(
        "I didn't actually change Spotify yet — I need to call the player "
        "first. Say the song again and I'll play it."
    ),
    confirmers={"spotify_play": spotify_play_confirmation},
)

TV_RULE = ActionGroundingRule(
    name="tv",
    tools=frozenset(
        {
            "tv_launch_app",
            "tv_stremio_play",
            "tv_home",
            "tv_back",
            "tv_power",
            "tv_status",
        }
    ),
    # Scoped to TV/television wording so Spotify "Playing …" never matches.
    claim_pattern=re.compile(
        r"("
        r"\b(opened|launched|starting|opening)\b.{0,60}\b"
        r"(tv|television|google\s*tv|stremio)\b|"
        r"\b(on\s+the\s+(tv|television)|on\s+stremio)\b|"
        r"(^|\n)\s*Home\.\s*($|\n)|"
        r"(^|\n)\s*Back\.\s*($|\n)|"
        r"\b(turned\s+(the\s+)?(tv|television)\s+(on|off)|"
        r"tv\s+(is\s+)?(on|off))\b"
        r")",
        re.IGNORECASE,
    ),
    nudge=(
        "[Jarvis runtime] You claimed a Google TV / Stremio action without "
        "calling a tv_* tool this turn. Call the correct tool now "
        "(tv_stremio_play / tv_launch_app / tv_home / tv_back / tv_power / "
        "tv_status), then confirm using only that tool's result."
    ),
    fallback=(
        "I didn't actually control the TV yet — I need to call the TV tool "
        "first. Say the command again and I'll do it."
    ),
    confirmers={
        "tv_launch_app": tv_launch_confirmation,
        "tv_stremio_play": tv_stremio_confirmation,
    },
)


def tasks_create_with_reminder_confirmation(result: dict) -> str | None:
    if result.get("ok") is False:
        return f"Couldn't set that reminder: {result.get('error', 'error')}"
    task = result.get("task") or {}
    job = result.get("job") or {}
    title = plain_title(task.get("title") or "that") or "that"
    fire_at = job.get("fire_at") or ""
    if fire_at:
        # Keep TTS short — local clock fragment if present.
        clock = fire_at[11:16] if len(fire_at) >= 16 else fire_at
        return f'Got it — "{title}" is set, I\'ll remind you at {clock}.'
    return f'Got it — "{title}" is set with a reminder.'


def reminders_create_confirmation(result: dict) -> str | None:
    if result.get("ok") is False:
        return f"Couldn't set that reminder: {result.get('error', 'error')}"
    job = result.get("job") or {}
    fire_at = job.get("fire_at") or ""
    if fire_at:
        clock = fire_at[11:16] if len(fire_at) >= 16 else fire_at
        return f"Got it — I'll remind you at {clock}."
    return "Got it — reminder scheduled."


def tasks_reschedule_reminder_confirmation(result: dict) -> str | None:
    if result.get("ok") is False:
        return (
            f"Couldn't reschedule that: "
            f"{result.get('error', 'error')}"
        )
    task = result.get("task") or {}
    job = result.get("job") or {}
    title = plain_title(task.get("title") or "that") or "that"
    fire_at = job.get("fire_at") or ""
    if fire_at:
        clock = fire_at[11:16] if len(fire_at) >= 16 else fire_at
        return f'Got it — I\'ll remind you about "{title}" at {clock}.'
    return f'Got it — "{title}" reminder moved.'


def reminders_list_confirmation(result: dict) -> str | None:
    """Speak only what reminders_list returned — never invent relative times."""
    if result.get("ok") is False:
        return f"Couldn't list reminders: {result.get('error', 'error')}"
    jobs = result.get("jobs") or []
    if not jobs:
        return "You don't have any pending reminders."

    now = datetime.now().astimezone()
    lines: list[str] = []
    for job in jobs:
        payload = job.get("payload") or {}
        msg = plain_title(
            str(payload.get("message") or "reminder")
        ) or "reminder"
        fire_at = str(job.get("fire_at") or "")
        clock = fire_at[11:16] if len(fire_at) >= 16 else fire_at
        relative = ""
        if fire_at:
            try:
                stamp = datetime.fromisoformat(fire_at)
                if stamp.tzinfo is None:
                    stamp = stamp.astimezone()
                mins = int(round((stamp - now).total_seconds() / 60.0))
                if mins <= 0:
                    relative = " (due now)"
                elif mins == 1:
                    relative = " (in 1 minute)"
                else:
                    relative = f" (in {mins} minutes)"
            except ValueError:
                relative = ""
        if clock:
            lines.append(f"{msg} at {clock}{relative}")
        else:
            lines.append(msg)
    if len(lines) == 1:
        return f"You have one pending reminder: {lines[0]}."
    body = "; ".join(lines)
    return f"You have {len(lines)} pending reminders: {body}."


def tasks_list_confirmation(result: dict) -> str | None:
    """Speak only what tasks_list returned — never invent the inventory."""
    if result.get("ok") is False:
        return f"Couldn't list tasks: {result.get('error', 'error')}"
    tasks = result.get("tasks") or []
    if not tasks:
        return "You don't have any matching tasks."

    lines: list[str] = []
    for task in tasks:
        title = plain_title(
            str(task.get("title") or "untitled")
        ) or "untitled"
        status = str(task.get("status") or "").strip()
        if status and status != "open":
            lines.append(f"{title} ({status})")
        else:
            lines.append(title)
    if len(lines) == 1:
        return f"You have one open task: {lines[0]}."
    body = "; ".join(lines)
    return f"You have {len(lines)} open tasks: {body}."


def tasks_complete_confirmation(result: dict) -> str | None:
    if result.get("ok") is False:
        err = result.get("error", "error")
        if err == "ambiguous":
            return None
        return f"Couldn't complete that: {err}"
    task = result.get("task") or {}
    title = plain_title(task.get("title") or "that") or "that"
    return f'Done — marked "{title}" complete.'


TASKS_RULE = ActionGroundingRule(
    name="tasks",
    tools=frozenset(
        {
            "tasks_create",
            "tasks_create_many",
            "tasks_create_with_reminder",
            "tasks_list",
            "tasks_complete",
            "reminders_create",
            "reminders_list",
            "reminders_cancel",
            "tasks_reschedule_reminder",
            "reminders_reschedule",
        }
    ),
    claim_pattern=re.compile(
        r"("
        # Promise / future create (must tool-call before confirming)
        r"\bI(" + _APOS + r"ll| will)\s+remind\b|"
        r"\bI(" + _APOS + r"ll| will)\s+(set|create|schedule|add)\b.{0,40}"
        r"\b(reminder|task|to-?do)s?\b|"
        r"\bI(" + _APOS + r"m| am)\s+(going\s+to|gonna)\s+"
        r"(set|create|schedule|add|remind)\b|"
        # Past / present claims of mutation
        r"\bI(" + _APOS + r"ve| have)\s+(just\s+)?"
        r"(set|created|scheduled|added|"
        r"cancelled|canceled|deleted|cleared|removed|rescheduled|"
        r"moved|closed|completed|finished|marked)\b.{0,40}"
        r"\b(reminder|task|to-?do)s?\b|"
        r"\b(reminder|task|to-?do)s?\s+(is|are|were)\s+"
        r"(set|scheduled|created|added|cancelled|canceled|deleted|"
        r"cleared|removed|rescheduled|closed|completed|done)\b|"
        r"\bI\s+(created|added|scheduled|cancelled|canceled|deleted|"
        r"cleared|removed|rescheduled|moved|closed|completed|"
        r"finished)\s+(all\s+)?(the\s+|those\s+|my\s+)?"
        r"(pending\s+|open\s+)?(a\s+)?"
        r"(task|reminder|to-?do)s?\b|"
        r"\b(marked|closed|completed)\s+(all\s+)?"
        r"(the\s+|those\s+|my\s+)?"
        r"(pending\s+|open\s+)?(task|to-?do)s?\b|"
        # Invented inventory (must come from reminders_list / tasks_list)
        r"\bhere\s+are\s+(your\s+)?(pending\s+|current\s+|open\s+)?"
        r"(reminders?|tasks?|to-?dos?)\b|"
        r"\b(you\s+have|you(" + _APOS + r"ve| have)\s+got)\s+"
        r"(\d+|one|two|three|no|any)\s+(pending\s+|open\s+)?"
        r"(reminders?|tasks?|to-?dos?)\b|"
        r"\b(you\s+don" + _APOS + r"t\s+have|no)\s+(any\s+)?"
        r"(pending\s+|open\s+)?(reminders?|tasks?|to-?dos?)\b|"
        r"\bfires\s+in\s+\d+\s+minutes?\b|"
        r"\bte\s+(aviso|recordar[eé]|recordaré)\b|"
        r"\b(voy\s+a|te\s+)\s*(crear|agendar|programar|setear)\b"
        r".{0,40}\b(recordatorio|tarea)s?\b|"
        r"\b(agend[eé]|cre[eé]|program[eé]|borr[eé]|cancel[eé]|"
        r"elimin[eé]|reprogram[eé]|cerr[eé]|complet[eé])\s+"
        r"(todos\s+los\s+|todas\s+las\s+|un\s+|una\s+)?"
        r"(recordatorio|tarea)s?\b|"
        r"\b(recordatorio|tarea)s?\s+(list[oa]s?|cread[oa]s?|"
        r"programad[oa]s?|borrad[oa]s?|cancelad[oa]s?|"
        r"reprogramad[oa]s?|cerrad[oa]s?|completad[oa]s?)\b|"
        r"\b(tus?|los|las)\s+(recordatorios?|tareas?\s+pendientes)\b|"
        r"\bno\s+ten[eé]s\s+(ning[uú]n\s+|ninguna\s+)?"
        r"(recordatorio|tarea)"
        r")",
        re.IGNORECASE,
    ),
    nudge=(
        "[Jarvis runtime] You claimed a task/reminder fact without calling "
        "a tool this turn. Check the real store first: tasks_list for open "
        "to-dos, reminders_list for pending reminders. Deadline known → "
        "tasks_create_with_reminder (automatic reminder). No deadline → "
        "tasks_create without due. Deadline ambiguous → ask first, do not "
        "create yet. Standalone nudge → reminders_create. To cancel call "
        "reminders_cancel. To move a reminder call "
        "tasks_reschedule_reminder. To close/complete call tasks_complete "
        "for each matching open task. Use the real tool-calling API — do "
        "NOT invent inventory or claim you created/closed something. Then "
        "confirm briefly from the tool result only."
    ),
    fallback=(
        "I need to check the task/reminder store properly — ask me again "
        "and I'll list or update them from the real data."
    ),
    confirmers={
        "tasks_create_with_reminder": tasks_create_with_reminder_confirmation,
        "reminders_create": reminders_create_confirmation,
        "reminders_list": reminders_list_confirmation,
        "tasks_list": tasks_list_confirmation,
        "tasks_complete": tasks_complete_confirmation,
        "tasks_reschedule_reminder": tasks_reschedule_reminder_confirmation,
    },
)

DEFAULT_RULES: list[ActionGroundingRule] = [
    SPOTIFY_RULE,
    TV_RULE,
    TASKS_RULE,
]


def default_grounding(active_tool_names: set[str]) -> ToolGrounding:
    return ToolGrounding(DEFAULT_RULES, active_tool_names)
