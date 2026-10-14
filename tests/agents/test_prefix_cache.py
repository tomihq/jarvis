"""System block must be ordered static → dynamic for KV-cache prefix reuse.

Live regression: the clock (second precision) came right after the prompt
files, so every turn invalidated the cached prefix and re-evaluated the whole
~6k-token system block.
"""

from __future__ import annotations

import os

from agents import runtime
from agents.runtime import TurnContext
from state.jarvis_state import JarvisState


def _state(tmp_path) -> JarvisState:
    return JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )


def _cfg() -> dict:
    return {
        "user_name": "Tom",
        "calendar_timezone": "America/Argentina/Buenos_Aires",
        "home_city": "Buenos Aires",
        "home_country": "Argentina",
    }


def _clock(local: str):
    return lambda tz: {
        "local": local,
        "utc": local.replace("-03:00", "Z"),
        "timezone": tz,
    }


def test_per_turn_parts_come_after_stable_prefix(tmp_path, monkeypatch):
    state = _state(tmp_path)
    state.long_term.remember(
        "prefers short answers", kind="preference", scope="user", always_inject=True
    )
    state.session.set_pending_confirmation(
        {"title": "Talk to Claude", "ask": "17:00?", "local_label": "17:00"}
    )
    monkeypatch.setattr(
        runtime, "get_current_datetime_payload", _clock("2026-10-14T14:36:24-03:00")
    )
    turn = TurnContext(state=state, cfg=_cfg())
    turn.select_for_utterance("I'm fine thanks")
    content = turn.system_content()

    prompt_end = len(turn.bundle.system_prompt)
    stable_markers = ["Home city:", "The user's name is Tom", "prefers short answers"]
    dynamic_markers = [
        "Current datetime (local)",
        "session events",
        "ACTIVE confirmation",
    ]
    stable_at = [content.index(m) for m in stable_markers]
    dynamic_at = [content.index(m) for m in dynamic_markers]
    assert all(i >= prompt_end for i in stable_at)
    assert max(stable_at) < min(dynamic_at), (
        "something that changes every turn sits before stable context; "
        "that breaks the KV-cache prefix"
    )


def test_small_talk_turns_keep_one_tool_set(tmp_path):
    """Tool schemas live at the head of the cached prefix (derived model).

    Measured: swapping tool sets between turns costs ~1s of KV-cache
    save/restore even when nothing is re-evaluated, so a "no tools for
    chit-chat" fast path would be *slower* than a stable core set, besides
    silently removing capabilities. Conversational turns must therefore
    resolve to the same tool set.
    """
    state = _state(tmp_path)
    seen: set[frozenset[str]] = set()
    for text in ["Hey Jarvis", "I'm fine thanks", "Ok", "thanks", "be concise",
                 "what's the weather like", "tell me a joke"]:
        turn = TurnContext(state=state, cfg=_cfg())
        turn.remember_user(text)
        seen.add(turn.select_for_utterance(text).tool_names)
        turn.remember_assistant("ok")
    assert len(seen) == 1, f"tool set changed between small-talk turns: {seen}"


def test_two_turns_share_prefix_up_to_the_clock(tmp_path, monkeypatch):
    state = _state(tmp_path)
    cfg = _cfg()

    monkeypatch.setattr(
        runtime, "get_current_datetime_payload", _clock("2026-10-14T14:36:24-03:00")
    )
    first = TurnContext(state=state, cfg=cfg)
    first.select_for_utterance("Hey Jarvis")
    a = first.system_content()
    first.remember_tool("web_search", detail="Buenos Aires weather")

    monkeypatch.setattr(
        runtime, "get_current_datetime_payload", _clock("2026-10-14T14:37:51-03:00")
    )
    second = TurnContext(state=state, cfg=cfg)
    second.select_for_utterance("I'm fine thanks")
    b = second.system_content()

    common = len(os.path.commonprefix([a, b]))
    assert common >= a.index("Current datetime (local)")
    assert common >= len(first.bundle.system_prompt)
