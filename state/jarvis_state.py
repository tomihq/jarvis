"""Jarvis-owned shared state facade. Agents consume; they do not own this."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from config import DEFAULT_DELAYED_JOBS_PATH, MEMORY_DIR, TASKS_DIR
from state.delayed_job_store import DelayedJobStore
from state.long_term_memory import LongTermMemory
from state.plan_store import PlanStore
from state.session_memory import SessionMemory
from state.task_store import TaskStore


DEFAULT_LTM_PATH = MEMORY_DIR / "long_term.json"
DEFAULT_TASKS_PATH = TASKS_DIR / "tasks.json"
DEFAULT_PLANS_PATH = TASKS_DIR / "plans.json"


@dataclass
class JarvisState:
    session: SessionMemory
    long_term: LongTermMemory
    tasks: TaskStore
    plans: PlanStore
    delayed_jobs: DelayedJobStore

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
    ) -> JarvisState:
        jobs = delayed_jobs or DelayedJobStore(
            delayed_jobs_path or DEFAULT_DELAYED_JOBS_PATH
        )
        state = cls(
            session=session or SessionMemory(),
            long_term=LongTermMemory(ltm_path or DEFAULT_LTM_PATH),
            tasks=TaskStore(tasks_path or DEFAULT_TASKS_PATH),
            plans=PlanStore(plans_path or DEFAULT_PLANS_PATH),
            delayed_jobs=jobs,
        )
        state.bind_tools()
        return state

    def bind_tools(
        self,
        delayed_job_service=None,
        *,
        timezone: str | None = None,
    ) -> None:
        """Wire tool modules to these store instances."""
        from config import DEFAULT_TIMEZONE
        from tools import memory_tools, reminder_tools, task_tools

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

    def reset_session(self) -> None:
        self.session.reset()
