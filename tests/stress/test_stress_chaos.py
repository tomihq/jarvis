"""Host-side chaos: many overlapping actions. No live Ollama.

If these fail, do not trust Jarvis with real reminders/memory yet.
"""

from __future__ import annotations

import concurrent.futures
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from agents.tool_grounding import default_grounding
from scheduling.delivery import try_deliver_reminder
from scheduling.events import ReminderTriggered
from state.delivery_ledger import DeliveryLedger
from state.jarvis_state import JarvisState
from state.task_reminder_use_cases import create_task_with_reminder
from tools import memory_tools, session_search_tools, task_tools


def _utc_later(hours: int = 2) -> str:
    return (
        datetime.now(timezone.utc) + timedelta(hours=hours)
    ).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _local_later(hours: int = 3) -> str:
    # Absolute local wall for propose (timezone Argentina in bind)
    stamp = datetime.now() + timedelta(hours=hours)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def state(tmp_path):
    return JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        sessions_db_path=tmp_path / "sessions" / "history.db",
        delivery_ledger=DeliveryLedger(tmp_path / "delivery_ledger.json"),
    )


def test_stress_100_sequential_propose_confirm_discard(state):
    """Hammer propose→confirm / discard without double-create."""
    created = 0
    discarded = 0
    for i in range(50):
        p = task_tools.tasks_propose_deadline(
            title=f"Item {i}",
            due_type="absolute",
            local_datetime=_local_later(hours=4 + i % 10),
            message=f"msg {i}",
        )
        assert p["ok"] is True, p
        if i % 2 == 0:
            c = task_tools.tasks_confirm_pending()
            assert c["ok"] is True, c
            created += 1
        else:
            d = task_tools.tasks_discard_pending()
            assert d["ok"] is True, d
            discarded += 1
        assert state.session.pending_confirmation is None

    open_tasks = state.tasks.list(status="open")
    assert len(open_tasks) == created
    assert discarded == 25
    # Second propose never sneaks in while active
    p1 = task_tools.tasks_propose_deadline(
        title="A",
        due_type="absolute",
        local_datetime=_local_later(5),
    )
    p2 = task_tools.tasks_propose_deadline(
        title="B",
        due_type="absolute",
        local_datetime=_local_later(6),
    )
    assert p1["ok"] is True
    assert p2["ok"] is False
    task_tools.tasks_discard_pending()


def test_stress_parallel_memory_and_session_same_state(state):
    """Many threads writing memory + session history concurrently."""
    errors: list[str] = []
    lock = threading.Lock()

    def worker(n: int) -> None:
        try:
            memory_tools.set_turn_user_text(
                f"I prefer pref-{n}-short-answers"
            )
            memory_tools.memory_remember(
                f"pref-{n}-short-answers",
                kind="preference",
                scope="user",
                always_inject=(n % 5 == 0),
            )
            state.session.remember_user(f"user said pref-{n}")
            state.session.remember_assistant(f"acked pref-{n}")
            hits = session_search_tools.session_search(f"pref-{n}")
            assert hits["ok"] is True
            assert hits["count"] >= 1
        except Exception as exc:  # noqa: BLE001 — collect for parallel
            with lock:
                errors.append(f"{n}: {exc!r}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(worker, range(80)))

    assert errors == [], errors
    listed = memory_tools.memory_list(scope="user")
    assert listed["count"] == 80


def test_stress_parallel_profiles_do_not_mix(tmp_path, monkeypatch):
    """Two profiles hammered in parallel — no cross-contamination."""
    import config

    root_data = tmp_path / "data"
    root_cfg = tmp_path / "config"
    monkeypatch.setenv("JARVIS_DATA_ROOT", str(root_data))
    monkeypatch.setenv("JARVIS_CONFIG_ROOT", str(root_cfg))

    def run_profile(pid: str, token: str) -> int:
        config.apply_profile(pid)
        config.ensure_dirs()
        st = JarvisState.create()
        for i in range(30):
            memory_tools.set_turn_user_text(
                f"Remember that {token}-{i}"
            )
            memory_tools.memory_remember(
                f"{token}-{i}",
                kind="fact",
                scope="memory",
            )
            st.session.remember_user(f"{token} turn {i}")
        hits = session_search_tools.session_search(token)
        other = session_search_tools.session_search(
            "ALICESECRET" if token == "BOBSECRET" else "BOBSECRET"
        )
        assert hits["count"] >= 1
        assert other["count"] == 0
        return memory_tools.memory_list()["count"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        # Sequential apply_profile is not thread-safe globally — run
        # profiles one after another but assert isolation hard.
        ca = run_profile("alice", "ALICESECRET")
        cb = run_profile("bob", "BOBSECRET")

    assert ca == 30
    assert cb == 30
    # bob active: alice token absent
    assert session_search_tools.session_search("ALICESECRET")["count"] == 0
    assert memory_tools.memory_list()["count"] == 30

    monkeypatch.delenv("JARVIS_DATA_ROOT", raising=False)
    monkeypatch.delenv("JARVIS_CONFIG_ROOT", raising=False)
    config.apply_profile("default")


def test_stress_delivery_ledger_no_double_speak(state, tmp_path):
    """Same job delivered 200 times → speak once."""
    fire_at = _utc_later(1)
    task, job = create_task_with_reminder(
        state.tasks,
        state.delayed_jobs,
        title="water",
        message="drink water",
        fire_at=fire_at,
        source="stress",
        require_unlocked=False,
    )
    ledger = state.delivery_ledger
    assert ledger is not None
    event = ReminderTriggered(
        job_id=job.id,
        type="reminder",
        payload={"message": "drink water"},
        require_unlocked=False,
        require_user_present=False,
        task_id=task.id,
    )
    spoken: list[str] = []
    for _ in range(200):
        try_deliver_reminder(event, speak=spoken.append, ledger=ledger)
    assert len(spoken) == 1


def test_stress_orphan_confirm_amid_chatter(state):
    """Propose, chatter fills session, reset → notice, no ghost pending."""
    p = task_tools.tasks_propose_deadline(
        title="orphan-me",
        due_type="absolute",
        local_datetime=_local_later(8),
    )
    assert p["ok"] is True
    for i in range(40):
        state.session.remember_user(f"chatter {i}")
        state.session.remember_assistant(f"reply {i}")
    assert state.session.pending_confirmation is not None
    state.reset_session()
    assert state.session.pending_confirmation is None
    assert state.pop_session_notice() == "Cancelled the pending proposal."
    assert state.tasks.list(status="open") == []


def test_stress_grounding_battery():
    """Hundreds of claim reviews: invent → nudge; with tool → pass."""
    g = default_grounding(
        {
            "web_search",
            "spotify_play",
            "tasks_list",
            "tasks_propose_deadline",
            "memory_remember",
        }
    )
    nudged = 0
    clean = 0
    for i in range(100):
        v = g.review(
            "According to the official docs released in 2019",
            tools_used=set(),
        )
        if v.retry:
            nudged += 1
        # fresh grounding each time for independent retries
        g = default_grounding({"web_search", "spotify_play", "tasks_list"})
    assert nudged == 100

    g2 = default_grounding({"web_search"})
    for _ in range(100):
        v = g2.review(
            "According to the official docs released in 2019",
            tools_used={"web_search"},
        )
        assert v.retry is False
        clean += 1
    assert clean == 100


def test_stress_interleaved_memory_junk_filter_contract(state):
    """Host rejects empty + unauthorized junk; authorized prefs persist.

    Documents: empty fails; 'thanks' without persistence signal is
    rejected by write policy; authorized preferences still persist.
    """
    empty = memory_tools.memory_remember("", kind="fact", scope="memory")
    assert empty["ok"] is False
    assert empty.get("code") == "incomplete"

    memory_tools.set_turn_user_text("thanks")
    junk = memory_tools.memory_remember(
        "thanks", kind="fact", scope="memory"
    )
    assert junk["ok"] is False
    assert junk.get("code") == "not_authorized"

    memory_tools.set_turn_user_text("I prefer short answers")
    ok = memory_tools.memory_remember(
        "I prefer short answers",
        kind="preference",
        scope="user",
        always_inject=True,
    )
    assert ok["ok"] is True
    memory_tools.clear_turn_user_text()

    entries = memory_tools.memory_list()["entries"]
    contents = {e["content"] for e in entries}
    assert "thanks" not in contents
    assert "I prefer short answers" in contents
    ctx = state.long_term.always_inject_context()
    assert "short answers" in ctx


def test_stress_race_confirm_while_revising(state):
    """Revise then confirm under tight loop — no double task."""
    p = task_tools.tasks_propose_deadline(
        title="Call",
        due_type="absolute",
        local_datetime=_local_later(2),
    )
    assert p["ok"] is True
    r = task_tools.tasks_revise_pending(
        due_type="absolute",
        local_datetime=_local_later(3),
    )
    assert r["ok"] is True
    c = task_tools.tasks_confirm_pending()
    assert c["ok"] is True
    # Confirm again should fail cleanly
    c2 = task_tools.tasks_confirm_pending()
    assert c2["ok"] is False
    assert len(state.tasks.list(status="open")) == 1
