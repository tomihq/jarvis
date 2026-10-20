"""ModelRouter + sandboxed specialists + run_job."""

from __future__ import annotations

from types import SimpleNamespace

from agents.llm_client import FakeLLMClient
from agents.model_router import ModelRouter, specialist_model_ref
from agents.specialist import (
    SAFE_TOOL_NAMES,
    filter_safe_tools,
    parse_specialist_report,
    run_specialist,
)
from state.jarvis_state import JarvisState
from tools import plan_tools, specialist_tools


def _msg(content: str, tool_calls=None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls)
    )


def test_specialist_model_ref_from_config():
    cfg = {
        "models": {
            "specialists": {
                "code": {"provider": "fake", "model": "code-fake"},
            }
        }
    }
    ref = specialist_model_ref(cfg, "code")
    assert ref.provider == "fake"
    assert ref.model == "code-fake"


def test_router_unknown_provider_falls_back_to_ollama():
    cfg = {
        "models": {
            "specialists": {
                "code": {"provider": "not-a-real-provider", "model": "x"},
            }
        }
    }
    router = ModelRouter(cfg)
    _ref, client, note = router.resolve_client("code")
    assert note is None  # default_client_for_provider → Ollama silently
    assert client.__class__.__name__ == "OllamaClient"


def test_ask_specialist_uses_fake_for_code_only(tmp_path):
    cfg = {
        "models": {
            "coordinator": {"provider": "ollama", "model": "local"},
            "specialists": {
                "code": {"provider": "fake", "model": "code-fake"},
                "research": {"provider": "ollama", "model": "local"},
            },
        }
    }
    fake_code = FakeLLMClient(responses=[_msg("Use fmt.Errorf with %w")])
    router = ModelRouter(cfg, fake_clients={"code": fake_code})
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        bind_session_history=False,
    )
    from agents.agent import TOOLS

    specialist_tools.bind(
        cfg,
        tools=TOOLS,
        delayed_jobs=state.delayed_jobs,
        router=router,
    )
    out = specialist_tools.ask_specialist(
        "code",
        "How do I wrap errors in Go?",
    )
    assert out["ok"] is True
    assert "fmt.Errorf" in out["summary"]
    assert fake_code.calls
    assert fake_code.calls[0]["model"] == "code-fake"


def test_sandbox_blocks_dangerous_tools():
    from agents.agent import TOOLS

    safe = filter_safe_tools(TOOLS)
    assert "web_search" in safe
    assert "web_fetch" in safe
    assert "execute" not in safe
    assert "spotify_play" not in safe
    assert "system_info" not in safe
    assert "computer_click" not in safe
    assert SAFE_TOOL_NAMES >= set(safe)


def test_parse_specialist_report_json():
    raw = (
        '{"summary": "TCP was shaped by Cerf and Kahn.", '
        '"findings": ["Vint Cerf and Bob Kahn"], '
        '"open_questions": ["Exact RFC date in speech?"], '
        '"sources": [{"title": "Wikipedia", "url": "https://example.com"}]}'
    )
    report = parse_specialist_report(raw)
    assert "Cerf" in report["summary"]
    assert report["findings"] == ["Vint Cerf and Bob Kahn"]
    assert report["open_questions"]
    assert report["sources"][0]["title"] == "Wikipedia"


def test_parse_specialist_report_plain_fallback():
    report = parse_specialist_report("Just a spoken line.")
    assert report["summary"] == "Just a spoken line."
    assert report["findings"] == []
    assert report["open_questions"] == []


def test_research_specialist_returns_structured_report():
    payload = (
        '{"summary": "Found two solid sources.", '
        '"findings": ["Claim A"], '
        '"open_questions": ["Need year?"], '
        '"sources": [{"title": "Docs", "url": "https://ex.com"}]}'
    )
    fake = FakeLLMClient(responses=[_msg(payload)])
    cfg = {
        "models": {
            "specialists": {"research": {"provider": "fake", "model": "r"}}
        }
    }
    out = run_specialist(
        role="research",
        brief="Dig into claim A with sources.",
        cfg=cfg,
        tools={
            "web_search": lambda query: {"results": []},
            "web_fetch": lambda url: {"ok": True, "text_excerpt": "hi"},
        },
        router=ModelRouter(cfg, fake_clients={"research": fake}),
    )
    assert out["ok"] is True
    assert out["summary"] == "Found two solid sources."
    assert out["findings"] == ["Claim A"]
    assert out["open_questions"] == ["Need year?"]
    assert out["sources"][0]["url"] == "https://ex.com"
    assert out.get("engine") == "langgraph"
    # Research system prompt should mention fetch / report protocol.
    assert fake.calls
    system = fake.calls[0]["messages"][0]["content"]
    assert "web_fetch" in system or "research" in system.lower()


def test_specialist_cannot_call_execute_even_if_passed():
    """Sandbox filters tools before the loop."""
    def boom(**kwargs):
        raise AssertionError("execute must not run")

    fake = FakeLLMClient(
        responses=[
            _msg(
                "",
                tool_calls=[
                    SimpleNamespace(
                        function=SimpleNamespace(
                            name="execute",
                            arguments={"command": "rm -rf /"},
                        )
                    )
                ],
            ),
            _msg("I cannot run that."),
        ]
    )
    cfg = {"models": {"specialists": {"code": {"provider": "fake", "model": "x"}}}}
    out = run_specialist(
        role="code",
        brief="hack the planet",
        cfg=cfg,
        tools={"execute": boom, "web_search": lambda query: {"results": []}},
        router=ModelRouter(cfg, fake_clients={"code": fake}),
    )
    assert out["ok"] is True
    assert "execute" not in out.get("tools_used", [])


def test_run_job_queues_specialist_job(tmp_path):
    cfg = {"models": {"specialists": {"research": {"provider": "fake", "model": "r"}}}}
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        bind_session_history=False,
    )
    from agents.agent import TOOLS

    specialist_tools.bind(
        cfg,
        tools=TOOLS,
        delayed_jobs=state.delayed_jobs,
        router=ModelRouter(cfg),
    )
    out = specialist_tools.run_job("research", "Who invented TCP?", delay_seconds=0)
    assert out["ok"] is True
    assert out["queued"] is True
    jobs = state.delayed_jobs.list(status="pending")
    assert len(jobs) == 1
    assert jobs[0].type == "specialist_job"
    assert jobs[0].payload["role"] == "research"


def test_plan_tools(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        bind_session_history=False,
    )
    plan_tools.bind(state.plans)
    created = plan_tools.plan_create("Birthday")
    assert created["ok"] is True
    pid = created["plan"]["id"]
    listed = plan_tools.plan_list()
    assert listed["count"] == 1
    added = plan_tools.plan_add_task(pid, "task-123")
    assert "task-123" in added["plan"]["task_ids"]


def test_specialist_delivery_speech(tmp_path):
    from scheduling.delivery import try_deliver_reminder
    from scheduling.events import ReminderTriggered
    from state.delivery_ledger import DeliveryLedger

    cfg = {
        "models": {
            "specialists": {"write": {"provider": "fake", "model": "w"}}
        }
    }
    fake = FakeLLMClient(responses=[_msg("Here is a short toast.")])
    router = ModelRouter(cfg, fake_clients={"write": fake})
    ledger = DeliveryLedger(tmp_path / "delivery_ledger.json")
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        delivery_ledger=ledger,
        bind_session_history=False,
    )
    from agents.agent import TOOLS

    specialist_tools.bind(
        cfg,
        tools=TOOLS,
        delayed_jobs=state.delayed_jobs,
        router=router,
    )
    event = ReminderTriggered(
        job_id="job-special-unique-1",
        type="specialist_job",
        payload={"role": "write", "brief": "Write a toast", "message": "job"},
        require_unlocked=False,
    )
    spoken: list[str] = []
    assert try_deliver_reminder(
        event,
        speak=spoken.append,
        ledger=ledger,
        cfg=cfg,
        user_name="Tom",
    )
    assert len(spoken) == 1
    assert "toast" in spoken[0].lower()
    assert "here's what i found" in spoken[0].lower()
    # duplicate speak bound
    spoken.clear()
    assert try_deliver_reminder(
        event,
        speak=spoken.append,
        ledger=ledger,
        cfg=cfg,
    )
    assert spoken == []


def test_specialist_delivery_includes_open_question(tmp_path):
    from scheduling.delivery import try_deliver_reminder
    from scheduling.events import ReminderTriggered
    from state.delivery_ledger import DeliveryLedger

    cfg = {
        "models": {
            "specialists": {"research": {"provider": "fake", "model": "r"}}
        }
    }
    payload = (
        '{"summary": "Partial answer on TCP.", '
        '"findings": ["Cerf and Kahn"], '
        '"open_questions": ["Which year should we cite?"], '
        '"sources": []}'
    )
    fake = FakeLLMClient(responses=[_msg(payload)])
    router = ModelRouter(cfg, fake_clients={"research": fake})
    ledger = DeliveryLedger(tmp_path / "delivery_ledger.json")
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        delivery_ledger=ledger,
        bind_session_history=False,
    )
    from agents.agent import TOOLS

    specialist_tools.bind(
        cfg,
        tools=TOOLS,
        delayed_jobs=state.delayed_jobs,
        router=router,
    )
    event = ReminderTriggered(
        job_id="job-research-gap-1",
        type="specialist_job",
        payload={
            "role": "research",
            "brief": "Who invented TCP?",
            "message": "job",
        },
        require_unlocked=False,
    )
    spoken: list[str] = []
    assert try_deliver_reminder(
        event,
        speak=spoken.append,
        ledger=ledger,
        cfg=cfg,
        user_name="Tom",
    )
    assert len(spoken) == 1
    assert "partial answer" in spoken[0].lower()
    assert "still open" in spoken[0].lower()
    assert "year" in spoken[0].lower()


def test_run_job_ask_is_user_facing(tmp_path):
    cfg = {
        "models": {
            "specialists": {"research": {"provider": "fake", "model": "r"}}
        }
    }
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        bind_session_history=False,
    )
    specialist_tools.bind(
        cfg,
        tools={},
        delayed_jobs=state.delayed_jobs,
    )
    out = specialist_tools.run_job("research", "Dig deep", delay_seconds=0)
    assert out["ok"] is True
    assert "looking into" in out["ask"].lower()
