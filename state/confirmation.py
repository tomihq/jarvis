"""Domain-agnostic confirmation layer.

Any dangerous action freezes its arguments, speaks those arguments, and
waits. Yes/no never goes through the LLM. Confirm/discard applies the
frozen snapshot only — extra kwargs are ignored; a tampered payload is
refused.

Domains register a kind with an apply function. The agent loop proposes
``tool_call`` for side-effect tools that do not propose themselves.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from state.action_coordinator import USER_CONFIRMATION
from state.confirm_args import stamp_args, verify_args

ApplyFn = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
SpeechOkFn = Callable[[dict[str, Any], dict[str, Any]], str | None]
SpeechNoFn = Callable[[dict[str, Any]], str | None]
ReplaceIfFn = Callable[[dict[str, Any], dict[str, Any]], bool]
ToolRunner = Callable[[str, dict[str, Any]], Any]


# Side effects that must not run until the user confirms the frozen call.
# Store tools that already propose internally are NOT listed here.
DANGEROUS_TOOLS = frozenset(
    {
        "computer_click",
        "computer_type",
        "computer_press",
        "computer_hotkey",
        "computer_click_visual",
        "computer_type_focused",
        "computer_scroll",
        "execute",
        "tv_power",
        "tv_launch_app",
        "tv_stremio_play",
        "memory_replace",
        "memory_remove",
        "plan_create",
        "plan_add_task",
        "scene_spawn",
        "scene_remove",
        "scene_update",
        "scene_reset_layout",
    }
)

# Resolve the active pending — never wrap these.
CONTROL_TOOLS = frozenset(
    {
        "tasks_confirm_pending",
        "tasks_discard_pending",
        "tasks_revise_pending",
    }
)

_ACTIVE_BLOCK_ERROR = (
    "Another confirmation is already active. Finish it with "
    "tasks_confirm_pending, tasks_revise_pending, or "
    "tasks_discard_pending first — then propose the next item. "
    "Do not batch-propose multiple items at once."
)


@dataclass
class ConfirmationHandler:
    apply: ApplyFn
    speech_confirmed: SpeechOkFn | None = None
    speech_discarded: SpeechNoFn | None = None


_handlers: dict[str, ConfirmationHandler] = {}
_session = None
_tool_runner: ToolRunner | None = None


def bind(session) -> None:
    global _session
    _session = session
    _ensure_tool_call_handler()


def set_tool_runner(runner: ToolRunner) -> None:
    global _tool_runner
    _tool_runner = runner
    _ensure_tool_call_handler()


def register(
    kind: str,
    *,
    apply: ApplyFn,
    speech_confirmed: SpeechOkFn | None = None,
    speech_discarded: SpeechNoFn | None = None,
) -> None:
    _handlers[kind] = ConfirmationHandler(
        apply=apply,
        speech_confirmed=speech_confirmed,
        speech_discarded=speech_discarded,
    )


def is_dangerous_tool(name: str) -> bool:
    return name in DANGEROUS_TOOLS


def _session_mem():
    if _session is None:
        raise RuntimeError("Confirmation layer is not bound")
    return _session


def propose(
    *,
    kind: str,
    args: Mapping[str, Any],
    ask: str,
    extra: Mapping[str, Any] | None = None,
    replace_if: ReplaceIfFn | None = None,
) -> dict[str, Any]:
    """Freeze args and take USER_CONFIRMATION. Does not mutate."""
    pending: dict[str, Any] = dict(extra or {})
    pending["kind"] = kind
    pending["ask"] = ask
    frozen_args = dict(args)
    frozen_args.setdefault("kind", kind)
    pending = stamp_args(pending, frozen_args)

    session = _session_mem()
    active = session.actions.active_for(USER_CONFIRMATION)
    if active is not None and replace_if is not None and replace_if(
        active.payload, pending
    ):
        out = session.actions.revise_active(
            USER_CONFIRMATION,
            payload=pending,
            ask=ask,
        )
        out["revised"] = True
        out["propose_rerouted"] = True
        return out
    if active is not None:
        return {
            "ok": False,
            "error": _ACTIVE_BLOCK_ERROR,
            "active": dict(active.payload),
            "active_ask": active.ask,
        }
    return session.actions.submit(
        kind=kind,
        payload=pending,
        ask=ask,
        requires=frozenset({USER_CONFIRMATION}),
    )


def propose_tool_call(
    name: str,
    arguments: Mapping[str, Any],
    *,
    user_text: str = "",
) -> dict[str, Any]:
    """Propose executing a dangerous tool with frozen arguments."""
    args = {
        "kind": "tool_call",
        "tool": name,
        "arguments": dict(arguments),
        "source_user_text": user_text or "",
    }
    ask = tool_call_ask(name, dict(arguments))
    return propose(
        kind="tool_call",
        args=args,
        ask=ask,
        extra={"tool": name},
    )


def confirm(**_kwargs) -> dict[str, Any]:
    """Apply the frozen pending. LLM kwargs are ignored."""
    if _kwargs:
        print(
            f"[confirm] ignoring unexpected kwargs: {sorted(_kwargs)}"
        )
    session = _session_mem()
    pending = session.pending_confirmation
    if not pending:
        return {"ok": False, "error": "No pending confirmation"}
    snapshot = {k: v for k, v in pending.items() if k != "action_id"}
    applied = _apply(snapshot)
    if applied.get("ok") is not True:
        return applied
    _resolved, _nxt, err = session.actions.resolve_active(USER_CONFIRMATION)
    if err is not None:
        print(f"[confirm] coordinator: {err}")
    applied["queue_remaining"] = session.actions.queued_count()
    return applied


def discard(**_kwargs) -> dict[str, Any]:
    """Drop the frozen pending without applying it."""
    if _kwargs:
        print(
            f"[confirm] discard ignoring unexpected kwargs: {sorted(_kwargs)}"
        )
    session = _session_mem()
    discarded, _nxt, err = session.actions.discard_active(USER_CONFIRMATION)
    if err is not None:
        return err
    assert discarded is not None
    return {
        "ok": True,
        "discarded": True,
        "kind": discarded.kind,
        "action_id": discarded.id,
        "queue_remaining": session.actions.queued_count(),
    }


def try_host_resolve(user_text: str) -> str | None:
    """Bare yes/no on the active pending. The LLM never sees this turn."""
    from agents.tool_grounding import (
        _is_affirmative,
        _is_bare_resolution,
        _is_discard,
    )

    try:
        session = _session_mem()
    except RuntimeError:
        return None
    pending = session.pending_confirmation
    if not pending:
        return None
    if not _is_bare_resolution(user_text):
        return None

    snapshot = {k: v for k, v in pending.items() if k != "action_id"}
    if _is_affirmative(user_text):
        result = confirm()
        return speech_confirmed(snapshot, result)
    if _is_discard(user_text):
        result = discard()
        return speech_discarded(snapshot, result)
    return None


def speech_confirmed(snapshot: dict[str, Any], result: dict[str, Any]) -> str:
    kind = str(
        snapshot.get("kind")
        or (snapshot.get("args") or {}).get("kind")
        or result.get("kind")
        or ""
    )
    handler = _handlers.get(kind)
    if handler is not None and handler.speech_confirmed is not None:
        spoken = handler.speech_confirmed(snapshot, result)
        if spoken:
            return spoken
    if result.get("ok") is not True:
        return f"Couldn't do that: {result.get('error', 'error')}"
    return "Done."


def speech_discarded(snapshot: dict[str, Any], result: dict[str, Any]) -> str:
    if result.get("ok") is not True:
        return str(result.get("error") or "Couldn't cancel that.")
    kind = str(snapshot.get("kind") or "")
    handler = _handlers.get(kind)
    if handler is not None and handler.speech_discarded is not None:
        spoken = handler.speech_discarded(snapshot)
        if spoken:
            return spoken
    return "Okay, I won't do that."


def mutation_ask(*, noun: str, targets: list[str], keepers: list[str]) -> str:
    """Deterministic ask listing the exact titles that will change."""
    if not targets:
        return f"There are no {noun} to change. Is that correct?"
    listed = ", ".join(f'"{t}"' for t in targets)
    if len(targets) == 1:
        unit = noun[:-1] if noun.endswith("s") else noun
        head = f'I\'ll remove the {unit} {listed}'
    else:
        head = f"I'll remove these {len(targets)} {noun}: {listed}"
    if keepers:
        kept = ", ".join(f'"{t}"' for t in keepers)
        if len(keepers) == 1:
            head += f". I'll keep {kept}"
        else:
            head += f". I'll keep: {kept}"
    return head + ". Is that correct?"


def tool_call_ask(name: str, arguments: Mapping[str, Any]) -> str:
    """Human ask for a frozen tool call — arguments visible, not dumped."""
    args = dict(arguments)
    if name == "computer_click":
        target = args.get("element_id") or "that"
        return f'I\'ll click "{target}". Is that correct?'
    if name == "computer_click_visual":
        prompt = str(args.get("prompt") or "that").strip() or "that"
        return f'I\'ll click "{prompt}". Is that correct?'
    if name == "computer_type":
        text = str(args.get("text") or "").strip()
        target = args.get("element_id") or "the field"
        return f'I\'ll type "{_short(text)}" into {target}. Is that correct?'
    if name == "computer_type_focused":
        text = str(args.get("text") or "").strip()
        return f'I\'ll type "{_short(text)}". Is that correct?'
    if name == "computer_press":
        key = args.get("key") or "that key"
        return f'I\'ll press {key}. Is that correct?'
    if name == "computer_hotkey":
        keys = args.get("keys") or "that shortcut"
        return f'I\'ll press {keys}. Is that correct?'
    if name == "computer_scroll":
        direction = args.get("direction") or "down"
        return f"I'll scroll {direction}. Is that correct?"
    if name == "execute":
        command = str(args.get("command") or "").strip() or "that command"
        return f'I\'ll run {command}. Is that correct?'
    if name == "tv_power":
        return "I'll toggle the TV power. Is that correct?"
    if name == "tv_launch_app":
        app = args.get("app") or "that app"
        return f'I\'ll open {app} on the TV. Is that correct?'
    if name == "tv_stremio_play":
        title = args.get("query") or args.get("title") or "that"
        return f'I\'ll play "{_short(str(title))}" on the TV. Is that correct?'
    if name == "memory_remove":
        label = args.get("content") or args.get("entry_id") or "that memory"
        return f'I\'ll forget "{_short(str(label))}". Is that correct?'
    if name == "memory_replace":
        label = args.get("content") or args.get("entry_id") or "that memory"
        return f'I\'ll replace "{_short(str(label))}". Is that correct?'
    if name == "plan_create":
        title = args.get("title") or "a plan"
        return f'I\'ll create the plan "{_short(str(title))}". Is that correct?'
    if name == "plan_add_task":
        title = args.get("title") or "a task"
        return f'I\'ll add "{_short(str(title))}" to the plan. Is that correct?'
    bits = []
    for key, value in list(args.items())[:4]:
        bits.append(f"{key}={_short(str(value))}")
    body = ", ".join(bits)
    if body:
        return f"I'll {name.replace('_', ' ')} ({body}). Is that correct?"
    return f"I'll {name.replace('_', ' ')}. Is that correct?"


def _short(text: str, limit: int = 80) -> str:
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    return raw[: limit - 1] + "…"


def _apply(pending: dict[str, Any]) -> dict[str, Any]:
    args, ferr = verify_args(pending)
    if ferr:
        kind = str(pending.get("kind") or "")
        if kind in {"task_with_reminder", "reminder"} and pending.get("due_utc"):
            from tools.task_tools import _create_args

            args = _create_args(pending)
        else:
            return {"ok": False, "error": ferr}

    kind = str(args.get("kind") or pending.get("kind") or "")
    handler = _handlers.get(kind)
    if handler is None:
        return {"ok": False, "error": f"No confirmation handler for {kind!r}"}
    out = handler.apply(args, pending)
    if not isinstance(out, dict):
        out = {"ok": True, "result": out}
    else:
        out = dict(out)
    out["kind"] = kind
    out["args"] = dict(args)
    out["args_fingerprint"] = pending.get("args_fingerprint") or ""
    if out.get("ok") is True:
        out["confirmed"] = True
    return out


def _apply_tool_call(args: dict[str, Any], pending: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("tool") or "")
    arguments = args.get("arguments") or {}
    if not isinstance(arguments, dict):
        return {"ok": False, "error": "Frozen tool arguments are invalid"}
    if not name:
        return {"ok": False, "error": "Frozen tool name is missing"}
    if _tool_runner is None:
        return {"ok": False, "error": "No tool runner bound"}

    from tools.turn_context import set_turn_user_text, turn_user_text

    previous = turn_user_text()
    source = str(args.get("source_user_text") or "")
    if source:
        set_turn_user_text(source)
    try:
        raw = _tool_runner(name, arguments)
    finally:
        if source:
            set_turn_user_text(previous)

    if isinstance(raw, dict):
        return raw
    return {"ok": True, "result": raw}


def _ensure_tool_call_handler() -> None:
    if "tool_call" not in _handlers:
        register(
            "tool_call",
            apply=_apply_tool_call,
            speech_confirmed=_tool_call_speech_ok,
            speech_discarded=lambda _s: "Okay, I won't do that.",
        )


def _friendly_action_error(error: str) -> str:
    low = (error or "").lower()
    if (
        "executable not found" in low
        or "not found on path" in low
        or "command not found" in low
    ):
        return "I couldn't open that — it isn't available right now."
    if (
        "unexpected keyword" in low
        or "got an unexpected" in low
        or "required positional argument" in low
    ):
        return "Something went wrong on my side. Try again."
    return f"Couldn't do that: {error or 'error'}"


def tool_call_result_speech(result: dict[str, Any]) -> str:
    """What to say after a confirmed non-reminder tool call."""
    args = result.get("args") if isinstance(result.get("args"), dict) else {}
    name = str(args.get("tool") or "")
    if result.get("ok") is not True:
        return _friendly_action_error(str(result.get("error") or "error"))
    if name == "execute":
        return "Done."
    label = (name or "that").replace("_", " ")
    return f"Done — {label}."


def _tool_call_speech_ok(
    snapshot: dict[str, Any],
    result: dict[str, Any],
) -> str | None:
    payload = dict(result)
    if not isinstance(payload.get("args"), dict):
        payload["args"] = snapshot.get("args") or {}
    return tool_call_result_speech(payload)
