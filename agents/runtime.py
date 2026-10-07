"""Per-turn agent runtime: prompt slices + session writes. Does not own stores."""

from __future__ import annotations

from dataclasses import dataclass

from agents.prompt_builder import ContextBuilder, TurnContextBundle
from config import DEFAULT_TIMEZONE, DEFAULT_USER_NAME
from state.jarvis_state import JarvisState
from tools.datetime_convert import get_current_datetime_payload


@dataclass
class TurnContext:
    """Context for one agent turn over shared Jarvis state."""

    state: JarvisState
    cfg: dict
    actor: str = "general"
    bundle: TurnContextBundle | None = None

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
        tz = self.cfg.get("calendar_timezone", DEFAULT_TIMEZONE)
        clock = get_current_datetime_payload(tz)
        if self.bundle is not None:
            prompt = self.bundle.system_prompt
        else:
            from agents.prompt_builder import build_system_prompt

            prompt = build_system_prompt()

        name = (self.cfg.get("user_name") or DEFAULT_USER_NAME or "").strip()
        parts = [
            prompt,
            f"Current datetime (local): {clock['local']}",
            f"Current datetime (UTC): {clock['utc']}",
            f"Timezone: {clock['timezone']}",
            f"Home city: {self.cfg.get('home_city', 'Buenos Aires')}",
            f"Home country: {self.cfg.get('home_country', 'Argentina')}",
        ]
        if name:
            parts.append(
                f"The user's name is {name}. "
                "Address them by that name when appropriate."
            )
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

        ltm_slice = self.state.long_term.always_inject_context()
        if ltm_slice:
            parts.append(ltm_slice)

        learn = self.state.long_term.learn_with_me_blurb()
        if learn:
            parts.append(learn)

        return "\n\n".join(parts)

    def build_messages(self) -> list[dict]:
        return [
            {
                "role": "system",
                "content": self.system_content(),
            },
            *self.session.history(),
        ]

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
