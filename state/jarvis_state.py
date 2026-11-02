"""Jarvis-owned shared state facade. Agents consume; they do not own this."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import config as _config
from state.delayed_job_store import DelayedJobStore
from state.delivery_ledger import DeliveryLedger
from state.long_term_memory import LongTermMemory
from state.plan_store import PlanStore
from state.session_memory import SessionMemory
from state.task_store import TaskStore


def default_tasks_path() -> Path:
    return _config.TASKS_DIR / "tasks.json"


def default_delivery_ledger_path() -> Path:
    return _config.TASKS_DIR / "delivery_ledger.json"


def default_pending_confirm_path() -> Path:
    return _config.TASKS_DIR / "pending_confirm.json"


@dataclass
class JarvisState:
    session: SessionMemory
    long_term: LongTermMemory
    tasks: TaskStore
    plans: PlanStore
    delayed_jobs: DelayedJobStore
    delivery_ledger: DeliveryLedger | None = None

    @classmethod
    def create(
        cls,
        *,
        ltm_path: Path | None = None,
        tasks_path: Path | None = None,
        plans_path: Path | None = None,
        delayed_jobs_path: Path | None = None,
        session: SessionMemory | None = None,
        delayed_jobs: DelayedJobStore | None = None,
        delivery_ledger: DeliveryLedger | None = None,
        pending_confirm_path: Path | None = None,
        sessions_db_path: Path | None = None,
        bind_session_history: bool = True,
    ) -> JarvisState:
        # Resolve under the active profile at call time (apply_profile may have run).
        jobs = delayed_jobs or DelayedJobStore(
            delayed_jobs_path or _config.DEFAULT_DELAYED_JOBS_PATH
        )
        ledger = delivery_ledger
        if ledger is None:
            ledger = DeliveryLedger(default_delivery_ledger_path())
        mem = session or SessionMemory()
        mem.attach_pending_store(
            pending_confirm_path or default_pending_confirm_path()
        )

        if bind_session_history:
            cls._try_attach_session_history(mem, sessions_db_path)

        state = cls(
            session=mem,
            long_term=LongTermMemory(
                ltm_path or (_config.MEMORY_DIR / "long_term.json")
            ),
            tasks=TaskStore(tasks_path or default_tasks_path()),
            plans=PlanStore(plans_path or (_config.TASKS_DIR / "plans.json")),
            delayed_jobs=jobs,
            delivery_ledger=ledger,
        )
        state.bind_tools()
        return state

    @staticmethod
    def _try_attach_session_history(
        mem: SessionMemory,
        sessions_db_path: Path | None,
    ) -> None:
        try:
            from state.episode_index import EpisodeIndex
            from state.session_history import SessionHistoryStore

            db = sessions_db_path or (_config.SESSIONS_DIR / "history.db")
            hist = SessionHistoryStore(db)
            episodes = EpisodeIndex(db.with_name("episodes.sqlite"), hist)

            def _remember(role: str, text: str) -> None:
                saved = hist.append(role, text)
                if not saved:
                    return
                turn_id, created_at = saved
                try:
                    episodes.observe(turn_id, role, text, created_at)
                except Exception:
                    pass

            mem.attach_history_hook(_remember)
            # Stash for tools.bind and retrieval.
            mem._history_store = hist  # type: ignore[attr-defined]
            mem._episode_index = episodes  # type: ignore[attr-defined]
        except Exception:
            pass

    def bind_tools(
        self,
        delayed_job_service=None,
        *,
        timezone: str | None = None,
        cfg: dict | None = None,
    ) -> None:
        """Wire tool modules to these store instances."""
        from config import DEFAULT_TIMEZONE
        from state.confirmation import bind as bind_confirmation
        from tools import memory_tools, reminder_tools, task_tools

        bind_confirmation(self.session)
        memory_tools.bind(self.long_term)
        task_tools.bind(
            self.tasks,
            session=self.session,
            timezone=timezone or DEFAULT_TIMEZONE,
        )
        reminder_tools.bind(
            self.delayed_jobs,
            self.tasks,
            service=delayed_job_service,
        )
        try:
            from tools import plan_tools

            plan_tools.bind(self.plans)
        except Exception:
            pass
        try:
            from tools import session_search_tools

            store = getattr(self.session, "_history_store", None)
            if store is not None:
                session_search_tools.bind(store)
        except Exception:
            pass
        try:
            from agents.agent import TOOLS
            from agents.model_router import ModelRouter
            from tools import specialist_tools

            specialist_tools.bind(
                cfg or {},
                tools=TOOLS,
                delayed_jobs=self.delayed_jobs,
                service=delayed_job_service,
                router=ModelRouter(cfg or {}),
            )
        except Exception:
            pass

    def reset_session(self) -> None:
        self.session.reset()

    def pop_session_notice(self) -> str | None:
        return self.session.pop_session_notice()


# jarvis.py: TaskStore(DEFAULT_TASKS_PATH) — Path-like that tracks profile.
class _TasksPathProxy(Path):
    """Deprecated path proxy; prefer default_tasks_path()."""


# Keep a real Path alias updated is hard; export a function-backed Path each access.
# Tests/jarvis import this name — resolve at use via __class_getitem__ won't work.
# Use a simple Path at module load that jarvis recreates via config after apply_profile.
DEFAULT_TASKS_PATH = _config.TASKS_DIR / "tasks.json"
