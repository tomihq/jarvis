"""Per-turn agent runtime: prompt slices + session writes. Does not own stores."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agents.prompt_builder import ContextBuilder, TurnContextBundle
from config import DEFAULT_TIMEZONE, DEFAULT_USER_NAME
from state.jarvis_state import JarvisState
from state.understanding import UnderstandingContext, assemble_understanding
from tools.datetime_convert import get_current_datetime_payload


@dataclass
class TurnContext:
    """Context for one agent turn over shared Jarvis state."""

    state: JarvisState
    cfg: dict
    actor: str = "general"
    bundle: TurnContextBundle | None = None
    _understanding: UnderstandingContext | None = field(default=None, repr=False)

    @property
    def session(self):
        return self.state.session

    def select_for_utterance(self, utterance: str) -> TurnContextBundle:
        """Pick packs/tools for this turn (core + triggers + warm session)."""
        self.bundle = ContextBuilder().build(
            utterance,
            session_events=self.session.recent_events(),
            session_messages=self.session.history(),
        )
        return self.bundle

    def system_content(self) -> str:
        """System block ordered static → dynamic.

        Ollama (llama.cpp) reuses the KV cache for the longest prompt prefix
        that matches the previous request. Anything that changes per turn
        (the clock with second precision, session events, the pending
        confirmation) must therefore come *after* the large stable parts
        (prompt files, profile, persistent preferences), otherwise the
        whole system prompt is re-evaluated on every turn.
        """
        tz = self.cfg.get("calendar_timezone", DEFAULT_TIMEZONE)
        clock = get_current_datetime_payload(tz)
        if self.bundle is not None:
            prompt = self.bundle.system_prompt
        else:
            from agents.prompt_builder import build_system_prompt

            prompt = build_system_prompt()

        name = (self.cfg.get("user_name") or DEFAULT_USER_NAME or "").strip()

        # 1) Stable for the whole process: prompt files + profile facts.
        parts = [
            prompt,
            f"Timezone: {clock['timezone']}",
            f"Home city: {self.cfg.get('home_city', 'Buenos Aires')}",
            f"Home country: {self.cfg.get('home_country', 'Argentina')}",
        ]
        if name:
            parts.append(
                f"The user's name is {name}. "
                "Address them by that name when appropriate."
            )

        # 2) Changes only when memory changes (rare).
        ltm_slice = self.state.long_term.always_inject_context()
        if ltm_slice:
            parts.append(ltm_slice)

        learn = self.state.long_term.learn_with_me_blurb()
        if learn:
            parts.append(learn)

        understood = self.understanding_context()
        # Standing notes change only when memory changes — keep them in the
        # cacheable prefix. Per-turn hits and care notes stay at the end.
        if understood.current:
            parts.append(understood.current)

        # 3) Changes every turn: keep last so the prefix above stays cached.
        parts.append(f"Current datetime (local): {clock['local']}")
        parts.append(f"Current datetime (UTC): {clock['utc']}")
        parts.append(self.session.events_context())

        pending = self.session.pending_confirmation
        if pending:
            label = pending.get("local_label") or ""
            title = pending.get("title") or pending.get("message") or "action"
            active_line = (
                f"ACTIVE confirmation (respond with confirm/revise/discard "
                f"only — do NOT propose a different item yet): "
                f'"{title}" on {label}'
            )
            parts.append(active_line)

        if understood.past:
            parts.append(understood.past)
        if understood.safety:
            parts.append(understood.safety)

        return "\n\n".join(parts)

    def understanding_context(self) -> UnderstandingContext:
        """Current portrait plus past that is relevant to the latest user turn."""
        if self._understanding is not None:
            return self._understanding

        history = self.session.history()
        user_turns = [
            (message.get("content") or "").strip()
            for message in history
            if message.get("role") == "user"
            and (message.get("content") or "").strip()
        ]
        utterance = user_turns[-1] if user_turns else ""
        recent = "\n".join(
            (message.get("content") or "")
            for message in history
            if message.get("content")
        )
        notes = self.state.long_term.understanding_entries()
        episodes: list[Any] = []
        index = getattr(self.session, "_episode_index", None)
        if index is not None:
            from state.understanding_policy import continuity_applies

            if continuity_applies(utterance):
                try:
                    episodes = index.search(utterance)
                except Exception:
                    episodes = []
        self._understanding = assemble_understanding(
            utterance,
            notes,
            episodes,
            recent_text=recent,
            user_turns=user_turns,
        )
        return self._understanding

    def build_messages(self) -> list[dict]:
        history = self.session.history()
        notice = self.session.take_interrupt_line()
        messages: list[dict] = [
            {
                "role": "system",
                "content": self.system_content(),
            },
        ]
        # History first, then the one-shot cut note, then the new request.
        if (
            notice
            and history
            and history[-1].get("role") == "user"
        ):
            messages.extend(history[:-1])
            messages.append({"role": "system", "content": notice})
            messages.append(history[-1])
        else:
            messages.extend(history)
            if notice:
                messages.append({"role": "system", "content": notice})
        return messages

    def remember_user(self, text: str) -> None:
        self.session.remember_user(text)

    def remember_assistant(self, text: str) -> None:
        self.session.remember_assistant(text)

    def remember_tool(
        self,
        tool: str,
        detail: str | None = None,
    ) -> None:
        self.session.remember_tool(
            tool,
            detail=detail,
            actor=self.actor,
        )
