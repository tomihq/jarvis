"""Keep final replies grounded in real tool results.

Domain-specific claim detectors live here so the agent loop only asks
"should I retry / replace / rewrite?" without knowing about Spotify, etc.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Callable, Pattern

from features.plain_text import plain_title
from tools.memory_tools import is_vague_remember_utterance

ConfirmFn = Callable[[dict], str | None]

# Model sometimes "calls" tools as chat text: `.spotify_play("…")` /
# `tasks_create_with_reminder(\n  title=…\n)` or JSON wire forms mixed
# into the reply — `{"name":…,"parameters":…}` or
# `{"type":"function","name":…,"parameters":…}`. That must never reach
# TTS — only real response.message.tool_calls execute.
_PROSE_TOOL_CALL = re.compile(
    r"(?:^|[\s.])([a-z][a-z0-9_]*)\s*\(",
    re.IGNORECASE | re.MULTILINE,
)
_PROSE_JSON_TOOL_CALL = re.compile(
    r'\{\s*(?:"type"\s*:\s*"function"\s*,\s*)?'
    r'"name"\s*:\s*"([a-z][a-z0-9_]*)"\s*,\s*'
    r'"(?:parameters|arguments)"\s*:',
    re.IGNORECASE,
)

_PROSE_TOOL_NUDGE = (
    "[Jarvis runtime] You wrote a tool call as plain text ({name}). "
    "That does not run. Use the real tool-calling API for `{name}` now "
    "(structured tool_calls), then reply with a short confirmation based "
    "only on the tool result. Do not print function-call syntax or JSON "
    'like {{"name":..., "parameters":...}}.'
)

_PROSE_TOOL_FALLBACK = (
    "I didn't actually run that action — I need to call the tool properly. "
    "Say it again and I'll do it."
)

INTERNAL_TOOL_FALLBACK = (
    "I couldn't complete that action. Say it again and I'll retry."
)

# Confident open-world claims without search evidence → one retry nudge.
_EVIDENCE_TOOLS = frozenset(
    {
        "web_search",
        "web_fetch",
        "calendar_events",
        "memory_recall",
        "session_search",
        "ask_specialist",
    }
)
_CONFIDENT_FACT = re.compile(
    r"\b("
    r"according to|"
    r"released in \d{4}|"
    r"the official (docs?|documentation) (say|says|state)|"
    r"won \d+ oscar|"
    r"starring [A-Z][a-z]+ [A-Z][a-z]+"
    r")\b",
    re.IGNORECASE,
)
_KNOWLEDGE_NUDGE = (
    "[Jarvis runtime] You stated a confident factual claim without "
    "web_search, web_fetch, or another evidence tool this turn. "
    "Either call web_search / web_fetch / ask_specialist now and answer "
    "from the result, or reply briefly that you are not sure and offer "
    "to look it up. Do not invent dates, names, or facts."
)

_RECALL_NUDGE = (
    "[Jarvis runtime] You referred to a past conversation or decision "
    "that is not in the understanding block or the recent conversation. "
    "Do not invent that memory. If nothing relevant was provided, say "
    "you do not have it and continue from what they just said."
)

_RECALL_FALLBACK = (
    "I don't have that in what we've actually kept, so I don't want to "
    "pretend we already decided it."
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
        self._pending = False
        self._user_text = ""
        self._active_ask: str | None = None
        self._resolve_succeeded = False
        self._resolve_text: str | None = None
        self._allow_continue_after_resolve = False
        self._tasks_proposal_ok = False
        self._clock_shape_rejected = False
        self._memory_ask_required = False
        self._memory_policy_rejected = False
        self._recall_support = ""
        self._browser_fix: str | None = None
        self._browser_fix_tool: str | None = None
        self._browser_fact: str | None = None

    def set_recall_support(self, support: str) -> None:
        """Text the model was allowed to treat as real memory this turn."""
        self._recall_support = support or ""

    def set_pending_context(
        self,
        *,
        pending: bool,
        user_text: str = "",
        active_ask: str | None = None,
        source_user_text: str = "",
    ) -> None:
        """Tell grounding whether a structured pending confirmation exists."""
        self._pending = pending
        self._user_text = user_text or ""
        self._active_ask = (active_ask or "").strip() or None
        # Only hunt for a "next" multi-item propose when the utterance that
        # created the pending action actually looked multi-item. Otherwise
        # continue_after_resolve invents prompt-example titles (Buy gifts).
        self._allow_continue_after_resolve = _looks_multi_dated_request(
            source_user_text or ""
        )

    def observe(self, tool_name: str, result: Any) -> None:
        if not isinstance(result, dict):
            return
        if (
            tool_name in ("tasks_confirm_pending", "tasks_discard_pending")
            and result.get("ok") is True
        ):
            self._resolve_succeeded = True
        if tool_name == "memory_remember" and result.get("ok") is not True:
            code = str(result.get("code") or "").strip().lower()
            err = str(result.get("error") or "").lower()
            # Incomplete / placeholder → force clarify ask.
            if code == "incomplete" or (
                not code
                and ("ask the user" in err or "placeholder" in err)
            ):
                self._memory_ask_required = True
            # Unauthorized / non-durable → do NOT ask; respond/act normally.
            elif code in ("not_authorized", "not_durable"):
                self._memory_policy_rejected = True
                self._confirmations.pop("memory", None)
        if tool_name in ("browser_open", "browser_use", "twitch_watch"):
            code = str(result.get("code") or "")
            if result.get("ok") is True:
                self._browser_fix = None
                self._browser_fix_tool = None
                self._browser_fact = _browser_fact(result)
            elif code in {"needs_url", "needs_target"}:
                self._browser_fact = None
                self._browser_fix = code
                self._browser_fix_tool = tool_name
        for rule in self._rules:
            confirmer = rule.confirmers.get(tool_name)
            if confirmer is None:
                continue
            text = confirmer(result)
            if text is not None:
                if (
                    rule.name == "tasks"
                    and tool_name in _PROPOSE_TOOLS
                    and result.get("ok") is not True
                    and self._resolve_text
                ):
                    # A side effect already happened this turn (confirm /
                    # discard). A failed follow-up propose must not mask
                    # it: the user hears what was done, then the problem.
                    text = f"{self._resolve_text} {_NEXT_ITEM_FAILED}"
                self._confirmations[rule.name] = text
                if rule.name == "memory":
                    self._memory_ask_required = False
                if (
                    rule.name == "tasks"
                    and tool_name in _RESOLVE_TOOLS
                    and result.get("ok") is True
                ):
                    self._resolve_text = text
                if (
                    rule.name == "tasks"
                    and result.get("ok") is True
                    and (
                        result.get("proposed") is True
                        or tool_name == "tasks_revise_pending"
                    )
                ):
                    self._tasks_proposal_ok = True
                    self._clock_shape_rejected = False
                if (
                    rule.name == "tasks"
                    and tool_name in _DUE_SHAPE_TOOLS
                    and result.get("code") == "clock_given_use_absolute"
                ):
                    self._clock_shape_rejected = True

    def settled_answer(self, tools_used: set[str]) -> str | None:
        """Host-owned close after a bare yes/no resolved the active proposal.

        When the user only said "yes" / "no" and tasks_confirm_pending /
        tasks_discard_pending succeeded, the grounded confirmation is
        already the final answer and there is no further intent to serve.
        Another model round can only drift (seen live: a hallucinated
        tasks_propose_deadline(task_id=None) after a successful confirm
        masked the "Done" with a Python error). Returns the sentence to
        speak, or None when the model should keep going.
        """
        if not self._resolve_succeeded or not self._resolve_text:
            return None
        if not tools_used & _RESOLVE_TOOLS:
            return None
        # Multi-item source ("A at 9, then B at 10"): let the model
        # propose the next item (continue_after_resolve).
        if self._allow_continue_after_resolve:
            return None
        if not _is_bare_resolution(self._user_text):
            return None
        return self._confirmations.get("tasks") or self._resolve_text

    def _rule_for_tool(self, tool_name: str) -> ActionGroundingRule | None:
        for rule in self._rules:
            if tool_name in rule.tools:
                return rule
        return None

    def _prose_tool_name(self, answer: str) -> str | None:
        """Detect tool-call syntax embedded in prose (not whole-answer-only)."""
        text = answer or ""
        for match in _PROSE_JSON_TOOL_CALL.finditer(text):
            name = match.group(1)
            if name in self._tool_names:
                return name
        for match in _PROSE_TOOL_CALL.finditer(text):
            name = match.group(1)
            if name in self._tool_names:
                return name
        return None

    def _review_knowledge(
        self,
        answer: str,
        tools_used: set[str],
    ) -> GroundingVerdict | None:
        """Soft guard: confident facts need web_search (etc.) once."""
        if not ({"web_search", "web_fetch"} & self._tool_names):
            return None
        if tools_used & _EVIDENCE_TOOLS:
            return None
        if not _CONFIDENT_FACT.search(answer or ""):
            return None
        if "knowledge" in self._retried:
            return None
        self._retried.add("knowledge")
        return GroundingVerdict(
            answer=answer,
            retry=True,
            nudge=_KNOWLEDGE_NUDGE,
            log="ungrounded confident fact — nudging web_search",
        )

    def _review_recall(self, answer: str) -> GroundingVerdict | None:
        """Shared-past claims must be backed by retrieved notes or this chat."""
        from state.understanding import claims_ungrounded_past

        if not claims_ungrounded_past(answer, self._recall_support):
            return None
        if "recall" in self._retried:
            return GroundingVerdict(
                answer=_RECALL_FALLBACK,
                log="ungrounded past claim after retry",
            )
        self._retried.add("recall")
        return GroundingVerdict(
            answer=answer,
            retry=True,
            nudge=_RECALL_NUDGE,
            log="ungrounded past claim — retry",
        )

    def review(self, answer: str, tools_used: set[str]) -> GroundingVerdict:
        # Vision/explain turns never authorize actions — do not nudge or
        # rewrite toward any action tools.
        if "computer_inspect" in tools_used:
            return GroundingVerdict(answer=answer)

        knowledge = self._review_knowledge(answer, tools_used)
        if knowledge is not None:
            return knowledge

        recall = self._review_recall(answer)
        if recall is not None:
            return recall

        # Intent without payload: never treat a memory confirmation as
        # valid this turn (host should reject storing the meta-utterance;
        # this blocks the spoken "Got it — I'll remember that (...)" path).
        vague_remember = _user_asks_remember_without_content(self._user_text)
        if vague_remember and "memory" in self._confirmations:
            self._confirmations.pop("memory", None)
            self._memory_ask_required = True

        # memory_remember rejected empty/placeholder content — force ask.
        if (
            self._memory_ask_required
            and "memory" not in self._confirmations
            and not _looks_like_memory_ask(answer)
        ):
            return GroundingVerdict(
                answer=MEMORY_ASK_FALLBACK,
                log=(
                    "memory_remember rejected as empty/placeholder — "
                    "asking what to store"
                ),
            )

        # Policy rejected write (no persist signal / non-durable content):
        # never force "what should I remember?", and never speak the
        # rejection, the tool name, or a JSON retry.
        if (
            self._memory_policy_rejected
            and "memory" not in self._confirmations
        ):
            leaks = _answer_leaks_memory_machinery(answer)
            claims = MEMORY_RULE.claims(answer)
            if leaks or claims:
                if "memory_policy" not in self._retried:
                    self._retried.add("memory_policy")
                    return GroundingVerdict(
                        answer=answer,
                        retry=True,
                        nudge=_MEMORY_POLICY_REJECT_NUDGE,
                        log=(
                            "memory write rejected by host policy — "
                            "respond without claiming remember"
                        ),
                    )
                if leaks:
                    cleaned = _strip_memory_machinery(answer)
                    if (
                        not cleaned
                        or _answer_leaks_memory_machinery(cleaned)
                    ):
                        cleaned = (
                            "Yes."
                            if _is_affirmative(self._user_text)
                            else ""
                        )
                    return GroundingVerdict(
                        answer=cleaned,
                        log=(
                            "memory write rejected — "
                            "dropping internal leak"
                        ),
                    )
                return GroundingVerdict(
                    answer="" if claims else answer,
                    log=(
                        "memory write rejected by host policy after retry — "
                        "dropping remember claim"
                    ),
                )

        # User said "remember something" (etc.) with no payload — ask
        # what to store. Do not accept success claims or unrelated replies.
        if vague_remember and not _looks_like_memory_ask(answer):
            if "memory_vague" not in self._retried:
                self._retried.add("memory_vague")
                return GroundingVerdict(
                    answer=answer,
                    retry=True,
                    nudge=_MEMORY_VAGUE_NUDGE,
                    log=(
                        "vague remember ask without content — "
                        "forcing clarify"
                    ),
                )
            return GroundingVerdict(
                answer=MEMORY_ASK_FALLBACK,
                log=(
                    "vague remember ask without content after retry — "
                    "asking what to store"
                ),
            )

        # Pending confirmation + short affirmative → must call confirm tool.
        if (
            self._pending
            and _is_affirmative(self._user_text)
            and "tasks_confirm_pending" not in tools_used
            and "tasks_confirm_pending" in self._tool_names
        ):
            if "pending_confirm" not in self._retried:
                self._retried.add("pending_confirm")
                return GroundingVerdict(
                    answer=answer,
                    retry=True,
                    nudge=_PENDING_CONFIRM_NUDGE,
                    log=(
                        "affirmative with pending confirmation — "
                        "forcing tasks_confirm_pending"
                    ),
                )

        # Correction of the active proposal → revise, never new propose.
        # Skip only after a *successful* propose/revise this turn (failed
        # second-propose still sets an ask confirmation and must not block).
        if (
            self._pending
            and _is_correction(self._user_text)
            and "tasks_revise_pending" not in tools_used
            and not self._tasks_proposal_ok
            and "tasks_revise_pending" in self._tool_names
        ):
            if "pending_revise" not in self._retried:
                self._retried.add("pending_revise")
                return GroundingVerdict(
                    answer=answer,
                    retry=True,
                    nudge=_PENDING_REVISE_NUDGE,
                    log=(
                        "correction with pending confirmation — "
                        "forcing tasks_revise_pending"
                    ),
                )
            # Retry already spent and still no revise — never fall through
            # to re-speaking the stale ask or an ungrounded-tasks nudge
            # that would leave the old time in the user's ear.
            return GroundingVerdict(
                answer=(
                    "I couldn't update the pending reminder with "
                    "that change. Say the new time again, or yes "
                    "to keep the previous proposal."
                ),
                log=(
                    "correction unresolved after revise retry — "
                    "not re-speaking stale ask"
                ),
            )

        # Reject / cancel active → discard.
        if (
            self._pending
            and _is_discard(self._user_text)
            and "tasks_discard_pending" not in tools_used
            and "tasks_discard_pending" in self._tool_names
        ):
            if "pending_discard" not in self._retried:
                self._retried.add("pending_discard")
                return GroundingVerdict(
                    answer=answer,
                    retry=True,
                    nudge=_PENDING_DISCARD_NUDGE,
                    log=(
                        "discard with pending confirmation — "
                        "forcing tasks_discard_pending"
                    ),
                )

        # The model handed the browser a name instead of an address it
        # had already resolved. Send it back to decide, or to look it up.
        if (
            self._browser_fix
            and "browser_fix" not in self._retried
            and (
                "browser_use" in self._tool_names
                or "browser_open" in self._tool_names
                or "twitch_watch" in self._tool_names
            )
        ):
            self._retried.add("browser_fix")
            if self._browser_fix_tool == "twitch_watch":
                nudge = _TWITCH_NEEDS_TARGET_NUDGE
            elif self._browser_fix == "needs_url":
                nudge = _BROWSER_NEEDS_URL_NUDGE
            else:
                nudge = _BROWSER_NEEDS_TARGET_NUDGE
            return GroundingVerdict(
                answer=answer,
                retry=True,
                nudge=nudge,
                log="browser target unresolved — model must decide the address",
            )

        # User said a clock ("9pm") but the model sent a relative due; the
        # host rejected the shape. One retry to resend it as absolute.
        if (
            self._clock_shape_rejected
            and not self._tasks_proposal_ok
            and "clock_shape" not in self._retried
        ):
            self._retried.add("clock_shape")
            return GroundingVerdict(
                answer=answer,
                retry=True,
                nudge=_CLOCK_SHAPE_NUDGE,
                log=(
                    "relative due for a stated clock — "
                    "forcing absolute resend"
                ),
            )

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
            if not rule.claims(answer):
                continue
            used = bool(tools_used & rule.tools)
            # Memory write claims need a successful remember confirmation,
            # not merely that a memory tool was attempted (empty content
            # returns ok=False and must not authorize "I've remembered").
            if rule.name == "memory":
                used = "memory" in self._confirmations
            if used:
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

        # After a successful confirm/discard, give one chance to propose
        # the next remaining item — but only when the *source* utterance
        # looked multi-item. Single-item "yes" must not invent a sequel.
        proposed = tools_used & {
            "tasks_propose_deadline",
            "reminders_propose",
        }
        if (
            self._resolve_succeeded
            and self._allow_continue_after_resolve
            and not proposed
            and "continue_after_resolve" not in self._retried
            and (
                "tasks_propose_deadline" in self._tool_names
                or "reminders_propose" in self._tool_names
            )
        ):
            self._retried.add("continue_after_resolve")
            return GroundingVerdict(
                answer=answer,
                retry=True,
                nudge=_CONTINUE_AFTER_RESOLVE_NUDGE,
                log=(
                    "confirmation resolved — "
                    "checking for next remaining item"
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

        # Still holding an active confirmation and the model drifted
        # without resolving the active one.
        if self._pending and self._active_ask:
            resolved = tools_used & {
                "tasks_confirm_pending",
                "tasks_revise_pending",
                "tasks_discard_pending",
            }
            if not resolved:
                return GroundingVerdict(
                    answer=self._active_ask,
                    log=(
                        "active confirmation unresolved — "
                        "re-speaking active ask"
                    ),
                )

        if self._browser_fact and re.search(
            r"\b(reminder|recordatorio)\b",
            answer or "",
            re.IGNORECASE,
        ):
            return GroundingVerdict(
                answer=self._browser_fact,
                log="browser result replaced a reminder-shaped reply",
            )

        return GroundingVerdict(answer=answer)


_PENDING_CONFIRM_NUDGE = (
    "[Jarvis runtime] The user affirmed the *active* pending proposal. "
    "Call tasks_confirm_pending() now with NO datetime arguments. "
    "Do not recompute or pass a new time — use the frozen pending action. "
    "After that tool succeeds, if the user's earlier request still has "
    "more dated items not yet proposed, call tasks_propose_deadline "
    "(or reminders_propose) for the NEXT item in the same turn — one only. "
    "Do not stop at Done if another item remains."
)

_PENDING_REVISE_NUDGE = (
    "[Jarvis runtime] The user is correcting the *active* pending proposal "
    "(new time and/or title). Call tasks_revise_pending(...) NOW with the "
    "corrected fields only. For 'in N minutes/hours', use "
    'due_type="relative", relative_amount=N, relative_unit="minutes"|"hours" '
    "(omit local_datetime). For a clock/date, use due_type=\"absolute\" + "
    "local_datetime. Do NOT call tasks_propose_deadline — that is blocked "
    "while this proposal is active. Then ask again from the revise tool "
    "result — do not repeat the old ask."
)

_PENDING_DISCARD_NUDGE = (
    "[Jarvis runtime] The user rejected the *active* pending proposal. "
    "Call tasks_discard_pending() now. After discard succeeds, if the "
    "user's earlier request still has more dated items not yet proposed, "
    "propose the NEXT remaining item now (one only). Otherwise you may "
    "stop."
)

_CONTINUE_AFTER_RESOLVE_NUDGE = (
    "[Jarvis runtime] The active confirmation was just resolved "
    "(confirmed or discarded). Re-read the user's earlier request in "
    "this conversation. If that same user message still has another "
    "dated item not yet proposed, call tasks_propose_deadline or "
    "reminders_propose for the NEXT remaining item NOW — exactly one. "
    "Quote only titles/times the user actually said. "
    "Never invent items from prompt examples or prior sessions. "
    "Do not re-propose the item you already confirmed or discarded. "
    "If nothing remains from that request, stop — do not call propose."
)

_RESOLVE_TOOLS = frozenset({"tasks_confirm_pending", "tasks_discard_pending"})
_PROPOSE_TOOLS = frozenset({"tasks_propose_deadline", "reminders_propose"})
_DUE_SHAPE_TOOLS = _PROPOSE_TOOLS | {"tasks_revise_pending"}

_NEXT_ITEM_FAILED = (
    "I couldn't prepare the next one — say it again and I'll set it up."
)

CLOCK_SHAPE_FALLBACK = (
    "I couldn't pin down that time. Say it with the day, "
    "like \"tomorrow at 9pm\"."
)

_BROWSER_NEEDS_URL_NUDGE = (
    "[Jarvis runtime] browser_use got a name, not an https URL. "
    "You decide the address. If you know it, call browser_use again "
    "with that URL. If you do not, web_search, then call browser_use "
    "with the URL. Omit browser unless they named Brave, Firefox, or "
    "Chrome. Do not ask which browser. A question is web_search, not "
    "a window. Do not answer the user until that call succeeds."
)

_BROWSER_NEEDS_TARGET_NUDGE = (
    "[Jarvis runtime] browser_use target was empty. Pass the query "
    "they meant and call browser_use again. Do not ask them to "
    "rephrase it. Do not answer until it succeeds."
)

_TWITCH_NEEDS_TARGET_NUDGE = (
    "[Jarvis runtime] twitch_watch username was empty. Pass the "
    "person they meant and call twitch_watch again. Do not ask them "
    "to rephrase it. Do not answer until it succeeds."
)

_CLOCK_SHAPE_NUDGE = (
    "[Jarvis runtime] The user stated a clock time, so the due must be "
    "absolute. Call the same tool again NOW with due_type=\"absolute\" "
    "and local_datetime=YYYY-MM-DDTHH:MM:00 (the day the user meant, "
    "from this conversation, plus the clock they said). Do not send "
    "relative_amount / relative_unit. Do not call tasks_reschedule_reminder."
)

# Whole utterance is only yes/no plus politeness: nothing else to act on.
_BARE_RESOLVE_RE = re.compile(
    r"^[\s\W]*(?:(?:"
    r"yes|yep|yeah|yup|ok(?:ay)?|okey|sure|confirm(?:ed)?|"
    r"do\s+it|go\s+ahead|"
    r"that(?:'s|\s+is)\s+(?:correct|okay|ok|fine|right)|"
    r"s[ií]|dale|claro|hacelo|hazlo|adelante|est[aá]\s+bien|perfecto|"
    r"no|nope|nah|cancel(?:\s+(?:it|that))?|forget\s+it|never\s*mind|"
    r"olvidalo|dejalo|cancelalo|"
    r"please|thanks|thank\s+you|gracias|por\s+favor|jarvis"
    r")[\s\W]*)+$",
    re.IGNORECASE,
)

_AFFIRMATIVE_RE = re.compile(
    r"^\s*("
    r"yes|yep|yeah|yup|ok(ay)?|sure|"
    r"do\s+it|go\s+ahead|confirm|"
    r"that('?s|\s+is)\s+(correct|okay|ok|fine)|"
    r"s[ií]|dale|okey|claro|hacelo|hazlo|adelante|"
    r"est[aá]\s+bien|perfecto"
    r")\b",
    re.IGNORECASE,
)

_NEGATION_RE = re.compile(
    r"\b(no|nope|don'?t|do\s+not|cancel|wait|change|instead|"
    r"make\s+it|actually)\b",
    re.IGNORECASE,
)

_CORRECTION_RE = re.compile(
    r"^\s*("
    r"no\b|nope|nah|"
    r"that('?s|\s+is)\s+not(\s+correct)?|"
    r"not\s+correct|wrong|"
    r"change\b|actually|instead|"
    r"make\s+it|pasalo|ponelo"
    r")",
    re.IGNORECASE,
)

# Soft correction while a propose is open: user gives a new relative/absolute
# time without saying "no" (e.g. "remind me in 30 minutes from now").
_TIME_REVISION_RE = re.compile(
    r"\b("
    r"in\s+\d+\s*(seconds?|minutes?|mins?|hours?|hrs?|days?)\b|"
    r"\d+\s*(seconds?|minutes?|mins?|hours?|hrs?)\s+from\s+now\b|"
    r"remind\s+me\s+in\b|"
    r"from\s+now\b|"
    r"in\s+half\s+an?\s+hour\b|"
    r"en\s+\d+\s*(segundos?|minutos?|mins?|horas?|d[ií]as?)\b|"
    r"dentro\s+de\s+\d+\b|"
    r"en\s+media\s+hora\b"
    r")",
    re.IGNORECASE,
)

_DISCARD_RE = re.compile(
    r"^\s*("
    r"forget\s+it|never\s+mind|nevermind|"
    r"cancel(\s+it)?|skip(\s+it)?|"
    r"don'?t|do\s+not|"
    r"olvidalo|dejalo|cancelalo"
    r")\b",
    re.IGNORECASE,
)

# Bare rejection of the active ask — not a revise ("No." / "Nope!").
_BARE_NO_RE = re.compile(
    r"^\s*(no|nope|nah)(\s*[.!?…]*)\s*$",
    re.IGNORECASE,
)

_REVISION_PAYLOAD_RE = re.compile(
    r"\b("
    r"tomorrow|today|tonight|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"at\s+\d{1,2}|"
    r"\d{1,2}:\d{2}|"
    r"\d{1,2}\s*(am|pm)\b|"
    r"on\s+\d{1,2}\b|"
    r"make\s+it\b|change\s+(it|the|to)\b|"
    r"instead\b|pasalo|ponelo"
    r")",
    re.IGNORECASE,
)

# Source utterance that created the pending action looked like A then B.
_MULTI_DATED_REQUEST_RE = re.compile(
    r"("
    r"\bremind\b.*\bremind\b|"
    r"\b(then|also|afterwards|after\s+that)\b|"
    r"\b(and\s+then)\b"
    r")",
    re.IGNORECASE | re.DOTALL,
)


def _looks_multi_dated_request(text: str) -> bool:
    """True when the original ask likely has more than one dated item."""
    raw = (text or "").strip()
    if not raw:
        return False
    if _MULTI_DATED_REQUEST_RE.search(raw):
        return True
    # Two distinct clock-ish mentions separated by and/comma.
    times = re.findall(
        r"\b\d{1,2}(:\d{2})?\s*(am|pm)?\b",
        raw,
        flags=re.IGNORECASE,
    )
    if len(times) >= 2 and re.search(r"\b(and|,)\b", raw):
        return True
    return False


def _has_revision_payload(text: str) -> bool:
    if _TIME_REVISION_RE.search(text or ""):
        return True
    return bool(_REVISION_PAYLOAD_RE.search(text or ""))


def _is_affirmative(text: str) -> bool:
    raw = (text or "").strip()
    if not raw or len(raw) > 80:
        return False
    if not _AFFIRMATIVE_RE.match(raw):
        return False
    # Allow "yes … that's correct" but reject corrections.
    if _NEGATION_RE.search(raw):
        return False
    return True


def _is_bare_resolution(text: str) -> bool:
    """"Yes." / "No thanks" / "Sí, dale" — a verdict with no new intent.

    "Yes, and also remind me to buy milk at 5" is affirmative but NOT bare:
    the model still has work to do after the confirm.
    """
    raw = (text or "").strip()
    if not raw or len(raw) > 80:
        return False
    if not (_is_affirmative(raw) or _is_discard(raw)):
        return False
    return bool(_BARE_RESOLVE_RE.match(raw))


def _is_correction(text: str) -> bool:
    raw = (text or "").strip()
    if not raw or len(raw) > 160:
        return False
    if _is_affirmative(raw) or _is_discard(raw):
        return False
    if _CORRECTION_RE.match(raw):
        # Bare "no" is discard; "no, tomorrow at 9" needs a new payload.
        return _has_revision_payload(raw)
    # New relative/absolute timing while proposing = revise, not re-ask old.
    return bool(_TIME_REVISION_RE.search(raw))


def _is_discard(text: str) -> bool:
    raw = (text or "").strip()
    if not raw or len(raw) > 120:
        return False
    if _DISCARD_RE.match(raw):
        return True
    if _BARE_NO_RE.match(raw):
        return True
    # "No" / "No, I didn't ask for that" without a new time/title → cancel.
    if _CORRECTION_RE.match(raw) and not _has_revision_payload(raw):
        return True
    return False


def _is_internal_tool_error(error: str | None) -> bool:
    err = (error or "").lower()
    return (
        "unexpected keyword" in err
        or "got an unexpected" in err
        or "required positional argument" in err
    )


def _fire_clock(fire_at: str) -> str:
    from tools.datetime_convert import local_clock_hhmm
    from tools import task_tools

    return local_clock_hhmm(fire_at, task_tools.user_timezone()) or (
        fire_at[11:16] if len(fire_at) >= 16 else fire_at
    )


def _browser_fact(result: dict) -> str | None:
    """A plain account of what the tool did, from fields the model set."""
    mode = str(result.get("mode") or "")
    if mode == "twitch":
        name = str(result.get("twitch") or result.get("detail") or "").strip()
        if name:
            return f"Searching Twitch for {name}."
    if mode == "web_search":
        query = str(result.get("query") or result.get("detail") or "").strip()
        if query:
            return f"Searching for {query}."
    if mode == "url":
        url = str(result.get("url") or "").strip()
        if url:
            return f"Opened {url}."
    if mode == "app":
        label = str(result.get("browser") or "").strip()
        if label and label != "the browser":
            return f"Opened {label}."
        return "Opened the browser."
    return None


def browser_action_confirmation(result: dict) -> str | None:
    # A missing URL is the model's to fix. Do not ask the user.
    if str(result.get("code") or "") in {"needs_url", "needs_target"}:
        return None
    if result.get("ok") is True:
        # The model says it, in the user's language, from url / mode.
        return None
    speech = str(result.get("speech") or result.get("error") or "").strip()
    return speech or "I couldn't use the browser."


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
    if result.get("mode") == "search":
        q = result.get("search_query") or result.get("query") or "that"
        return f'Searching for "{q}" on Stremio.'
    title = result.get("matched_title") or result.get("query") or "that"
    year = result.get("matched_year")
    label = f'"{title}"'
    if year:
        label += f" ({year})"
    return f"Opening {label} on Stremio."


_APOS = r"['\u2019]?"


BROWSER_RULE = ActionGroundingRule(
    name="browser",
    tools=frozenset({"browser_open", "browser_use", "twitch_watch"}),
    claim_pattern=re.compile(
        r"("
        r"\b(opened|opening|abr[ií])\b.{0,50}\b"
        r"(brave|firefox|chrome|browser|navegador|twitch)\b|"
        r"\b(on|en)\s+twitch\b|"
        r"\blive stream\b|"
        r"\bstream en vivo\b|"
        r"\bI(" + _APOS + r"ll| will)\s+run\s+brave\b"
        r")",
        re.IGNORECASE,
    ),
    nudge=(
        "[Jarvis runtime] You claimed a browser action without the "
        "matching tool. Opening the browser app is browser_open "
        "(no page). A page or a search they will look at is "
        "browser_use: action=page with the https URL you resolved "
        "(web_search first if you do not know it), or action=search "
        "for a query to show them. A live stream is twitch_watch "
        "with the username. Answering a question is web_search, not "
        "a window. Do not use execute, reminders, or memory. Then "
        "tell the user what the tool result says, in their language."
    ),
    fallback=(
        "I didn't do that in the browser yet. Tell me the page or "
        "the streamer and I'll do it."
    ),
    confirmers={
        "browser_open": browser_action_confirmation,
        "browser_use": browser_action_confirmation,
        "twitch_watch": browser_action_confirmation,
    },
)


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


def tasks_propose_confirmation(result: dict) -> str | None:
    if result.get("ok") is not True:
        # Defense: second propose while active — keep speaking the ask.
        active_ask = (result.get("active_ask") or "").strip()
        if active_ask:
            return active_ask
        ask = (result.get("ask") or "").strip()
        if ask:
            return ask
        from state.due_utterance_policy import (
            CODE_CLOCK_GIVEN,
            TIME_ASK_FALLBACK,
            is_missing_clock_error,
        )

        if is_missing_clock_error(str(result.get("error") or "")):
            return TIME_ASK_FALLBACK
        if result.get("code") == CODE_CLOCK_GIVEN:
            # Model-facing contract error; never read it to the user.
            return CLOCK_SHAPE_FALLBACK
        error = str(result.get("error") or "error")
        if _is_internal_tool_error(error):
            # Live failure: tasks_create() got an unexpected keyword
            # argument 'due_type' was spoken verbatim.
            return INTERNAL_TOOL_FALLBACK
        return f"Couldn't prepare that: {error}"
    ask = (result.get("ask") or "").strip()
    if ask:
        return ask
    label = result.get("local_label") or ""
    if label:
        return f"I'll set that for {label}. Is that correct?"
    return "I have a proposal ready — is that correct?"


def tasks_confirm_pending_confirmation(result: dict) -> str | None:
    kind = str(result.get("kind") or "")
    if kind == "tool_call":
        from state.confirmation import tool_call_result_speech

        return tool_call_result_speech(result)
    if kind in {"delete_reminders", "delete_tasks"}:
        return reminders_cancel_confirmation(result)
    if kind == "complete_task":
        return tasks_complete_confirmation(result)
    if kind in {"create_task", "create_tasks"}:
        from state.confirm_resolution import _create_task_speech

        return _create_task_speech(result)
    if kind == "reschedule_reminder":
        return tasks_reschedule_reminder_confirmation(result)
    if result.get("ok") is not True:
        return f"Couldn't set that reminder: {result.get('error', 'error')}"
    task = result.get("task") or {}
    job = result.get("job") or {}
    title = plain_title(
        task.get("title")
        or (job.get("payload") or {}).get("message")
        or "that"
    ) or "that"
    fire_at = job.get("fire_at") or ""
    label = result.get("local_label") or (
        _fire_clock(fire_at) if fire_at else ""
    )
    if label:
        return f'Done — "{title}" is set for {label}.'
    return f'Done — "{title}" is set.'


def tasks_discard_pending_confirmation(result: dict) -> str | None:
    if result.get("ok") is not True:
        return f"Couldn't cancel that: {result.get('error', 'error')}"
    return "Okay, cancelled that proposal."


def tasks_reschedule_reminder_confirmation(result: dict) -> str | None:
    if result.get("proposed") is True:
        ask = (result.get("ask") or "").strip()
        if ask:
            return ask
    if result.get("ok") is False:
        return (
            f"Couldn't reschedule that: "
            f"{result.get('error', 'error')}"
        )
    task = result.get("task") or {}
    job = result.get("job") or {}
    title = plain_title(task.get("title") or "that") or "that"
    fire_at = job.get("fire_at") or ""
    clock = _fire_clock(fire_at) if fire_at else ""
    if clock:
        return f'Got it — I\'ll remind you about "{title}" at {clock}.'
    return f'Got it — "{title}" reminder moved.'


def _reminder_label(job: dict) -> str:
    payload = job.get("payload") or {}
    return (
        plain_title(
            str(job.get("title") or payload.get("message") or "reminder")
        )
        or "reminder"
    )


def _delete_remaining_titles(result: dict) -> list[str]:
    """Titles still open after a delete — tasks use remaining_tasks."""
    kind = str(result.get("kind") or "")
    task_titles = [
        str(t.get("title") or "").strip()
        for t in (result.get("remaining_tasks") or [])
        if str(t.get("title") or "").strip()
    ]
    if kind == "delete_tasks":
        return task_titles
    remaining = result.get("remaining")
    if remaining is None:
        remaining = []
    kept = [_reminder_label(j) for j in remaining]
    return kept or task_titles


def _delete_noun(result: dict) -> str:
    if str(result.get("kind") or "") == "delete_tasks":
        return "tasks"
    return "reminders"


# After confirm, do not re-list deleted titles (already spoken in the ask).
_MAX_REMAINING_LISTED = 5


def reminders_cancel_confirmation(result: dict) -> str | None:
    """Ask lists deletions; success speech lists only what remains."""
    if result.get("proposed") is True:
        ask = (result.get("ask") or "").strip()
        if ask:
            return ask
    if result.get("message") and not result.get("cancelled_jobs"):
        return str(result["message"])
    if result.get("ok") is False:
        remaining = result.get("remaining") or []
        err = str(result.get("error") or "error")
        if remaining:
            kept = ", ".join(f'"{_reminder_label(j)}"' for j in remaining)
            return f"Couldn't cancel that ({err}). Still pending: {kept}."
        return f"Couldn't cancel that: {err}"
    cancelled = result.get("cancelled_jobs") or []
    removed = [
        str(t).strip()
        for t in (result.get("deleted_titles") or [])
        if str(t).strip()
    ] or [_reminder_label(j) for j in cancelled]
    kept = _delete_remaining_titles(result)
    noun = _delete_noun(result)
    if not removed and not kept:
        return f"You don't have any pending {noun}."
    if not kept:
        return f"Done. You don't have any pending {noun} now."
    if len(kept) == 1:
        return f'Done. Still pending: "{kept[0]}".'
    if len(kept) <= _MAX_REMAINING_LISTED:
        body = ", ".join(f'"{t}"' for t in kept)
        return f"Done. Still pending: {body}."
    return f"Done. You still have {len(kept)} pending {noun}."


def reminders_list_confirmation(result: dict) -> str | None:
    """Speak title + local datetime — not the long spoken payload message."""
    if result.get("ok") is False:
        return f"Couldn't list reminders: {result.get('error', 'error')}"
    jobs = result.get("jobs") or []
    day = str(result.get("day_label") or "").strip()
    if not jobs:
        if day:
            return f"No reminders for {day}."
        return "You don't have any pending reminders."

    from tools.datetime_convert import format_stored_as_local
    from tools import task_tools

    lines: list[str] = []
    for job in jobs:
        payload = job.get("payload") or {}
        # Prefer Task title (from reminders_list enrichment); message
        # is the TTS line at fire time and often repeats the date.
        label = plain_title(
            str(
                job.get("title")
                or payload.get("message")
                or "reminder"
            )
        ) or "reminder"
        fire_at = str(job.get("fire_at") or "")
        when = (
            format_stored_as_local(fire_at, task_tools.user_timezone())
            if fire_at
            else ""
        )
        if when:
            lines.append(f'"{label}" — {when}')
        else:
            lines.append(f'"{label}"')
    head = f"Your reminders for {day} are" if day else "Your pending reminders are"
    if len(lines) == 1:
        return f"{head}: {lines[0]}."
    body = "; ".join(lines)
    return f"{head}: {body}."


def tasks_list_confirmation(result: dict) -> str | None:
    """Speak only what tasks_list returned — never invent the inventory."""
    if result.get("ok") is False:
        return f"Couldn't list tasks: {result.get('error', 'error')}"
    tasks = result.get("tasks") or []
    day = str(result.get("day_label") or "").strip()
    if not tasks:
        if day:
            return f"No tasks due {day}."
        return "You don't have any matching tasks."

    from tools.datetime_convert import format_stored_as_local
    from tools import task_tools

    lines: list[str] = []
    for task in tasks:
        title = plain_title(
            str(task.get("title") or "untitled")
        ) or "untitled"
        status = str(task.get("status") or "").strip()
        due = task.get("due")
        if due:
            when = format_stored_as_local(
                str(due), task_tools.user_timezone()
            )
            if when:
                title = f"{title} — {when}"
        if status and status != "open":
            lines.append(f"{title} ({status})")
        else:
            lines.append(title)
    scope = f" for {day}" if day else ""
    if len(lines) == 1:
        return f"You have one open task{scope}: {lines[0]}."
    body = "; ".join(lines)
    return f"You have {len(lines)} open tasks{scope}: {body}."


def tasks_complete_confirmation(result: dict) -> str | None:
    if result.get("proposed") is True:
        ask = (result.get("ask") or "").strip()
        if ask:
            return ask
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
            "tasks_propose_deadline",
            "reminders_propose",
            "tasks_revise_pending",
            "tasks_confirm_pending",
            "tasks_discard_pending",
            "tasks_list",
            "tasks_complete",
            "tasks_cancel",
            "reminders_list",
            "reminders_cancel",
            "tasks_reschedule_reminder",
            "reminders_reschedule",
            "get_current_datetime",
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
        r"\bDone\b.{0,40}\b(reminder|task|to-?do)s?\b|"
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
        "tasks_propose_deadline with due_type absolute|relative (then "
        "wait for yes → tasks_confirm_pending). Propose one item at a "
        "time. Standalone nudge → reminders_propose. "
        "No deadline → tasks_create without due (then confirm). Missing/"
        "ambiguous time → ask first. To cancel reminders call "
        "reminders_cancel. To cancel tasks call tasks_cancel. To move a "
        "reminder call tasks_reschedule_reminder. To close call "
        "tasks_complete. Mutations propose an ask — the host confirms "
        "yes/no against frozen args. "
        "Use the real tool-calling API — do NOT invent inventory or claim "
        "you created/closed something. Then confirm briefly from the tool "
        "result only."
    ),
    fallback=(
        "I need to check the task/reminder store properly — ask me again "
        "and I'll list or update them from the real data."
    ),
    confirmers={
        "tasks_propose_deadline": tasks_propose_confirmation,
        "reminders_propose": tasks_propose_confirmation,
        "tasks_revise_pending": tasks_propose_confirmation,
        "tasks_confirm_pending": tasks_confirm_pending_confirmation,
        "tasks_discard_pending": tasks_discard_pending_confirmation,
        "reminders_list": reminders_list_confirmation,
        "reminders_cancel": reminders_cancel_confirmation,
        "tasks_cancel": reminders_cancel_confirmation,
        "tasks_list": tasks_list_confirmation,
        "tasks_complete": tasks_complete_confirmation,
        "tasks_create": tasks_propose_confirmation,
        "tasks_create_many": tasks_propose_confirmation,
        "tasks_reschedule_reminder": tasks_reschedule_reminder_confirmation,
        "reminders_reschedule": tasks_reschedule_reminder_confirmation,
    },
)


MEMORY_ASK_FALLBACK = (
    "What exactly do you want me to remember? Tell me the detail "
    "and I'll store it."
)

_MEMORY_VAGUE_NUDGE = (
    "[Jarvis runtime] MEMORY INTENT is present but MEMORY CONTENT is "
    "UNKNOWN. Ask one clear question about what to store. Do NOT call "
    "memory_remember yet — an intention to remember is not content. "
    "Do not invent fillers or claim you already saved anything."
)

_MEMORY_POLICY_REJECT_NUDGE = (
    "[Jarvis runtime] The user did not ask you to save anything. "
    "A yes, a goal, or a feeling is not a memory command. "
    "memory_remember was rejected. Do not call it again. "
    "Do not mention authorization, tools, errors, or memory. "
    "Do not print JSON or function calls. "
    "Answer the person in one or two spoken sentences. "
    "If they just agreed, acknowledge that and continue."
)

_MEMORY_MACHINERY = re.compile(
    r"(?i)("
    r"not authorized|was not authorized|"
    r"persistence signal|"
    r"memory write|"
    r"memory_remember|"
    r"understanding_note|"
    r"let me try again"
    r")"
)


def _answer_leaks_memory_machinery(answer: str) -> bool:
    """True when a reply exposes a failed memory write or a fake tool call."""
    text = answer or ""
    if _MEMORY_MACHINERY.search(text):
        return True
    if _PROSE_JSON_TOOL_CALL.search(text):
        return True
    return bool(re.search(r'\{\s*"name"\s*:', text))


def _strip_memory_machinery(answer: str) -> str:
    """Drop tool JSON and sentences that narrate an internal memory failure."""
    text = re.sub(
        r'\{\s*"name"\s*:\s*"[a-z0-9_]+"[\s\S]*',
        "",
        answer or "",
        flags=re.IGNORECASE,
    )
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [
        part.strip()
        for part in parts
        if part.strip() and not _MEMORY_MACHINERY.search(part)
    ]
    return " ".join(kept).strip()

_MEMORY_ASK = re.compile(
    r"("
    r"\bwhat\b.{0,40}\b(remember|store|save)\b|"
    r"\b(qu[eé]|que)\b.{0,40}\b(recordar|guardar)\b|"
    r"\btell me (what|the detail)\b"
    r")",
    re.IGNORECASE,
)


def _looks_like_memory_ask(answer: str) -> bool:
    text = (answer or "").strip()
    if not text:
        return False
    return bool(_MEMORY_ASK.search(text))


def _user_asks_remember_without_content(user_text: str) -> bool:
    """True when the user wants a remember but gave no payload yet."""
    return is_vague_remember_utterance(user_text)


def memory_remember_confirmation(result: dict) -> str | None:
    if not isinstance(result, dict) or result.get("ok") is not True:
        return None
    entry = result.get("entry") or {}
    content = (entry.get("content") or "").strip()
    if not content:
        return None
    snippet = content if len(content) <= 80 else content[:77] + "…"
    return f"Got it — I'll remember that ({snippet})."


MEMORY_RULE = ActionGroundingRule(
    name="memory",
    tools=frozenset(
        {
            "memory_remember",
            "memory_replace",
            "memory_remove",
            "memory_list",
            "memory_recall",
        }
    ),
    claim_pattern=re.compile(
        r"("
        # Past / completed persistence claims only (not soft "I'll keep
        # that in mind" acknowledgments).
        r"\bI(" + _APOS + r"ve| have)\s+(successfully\s+)?"
        r"(remembered|stored|saved)\b|"
        r"\b(successfully\s+)?(remembered|stored|saved)\s+(that|it|this|"
        r"something|your)\b|"
        r"\bI(" + _APOS + r"ll| will)\s+remember\s+that\b|"
        r"\bGot it\b.{0,40}\bremember\b|"
        r"\b(entry|memory)\s+(is|was)\s+stored\b|"
        r"\b(stored|saved)\s+in\s+(my\s+)?memory\b|"
        r"\bwith\s+the\s+ID\b|"
        r"\b(lo|la)\s+(guard[eé]|record[eé]|acord[eé])\b|"
        r"\b(ya\s+)?(lo|la)\s+(guard[eé]|record[eé]|acord[eé])\b|"
        r"\bqued[oó]\s+guardad[oa]\b"
        r")",
        re.IGNORECASE,
    ),
    nudge=(
        "[Jarvis runtime] You claimed you remembered or stored something "
        "without a successful memory tool this turn. MEMORY INTENT and "
        "MEMORY CONTENT are separate: if content is UNKNOWN, ask what to "
        "store — do not invent fillers or a memory id, and do not store "
        "the user's remember-intent utterance. If they gave concrete "
        "content, call memory_remember (or replace) now, then confirm "
        "from the tool result only."
    ),
    fallback=MEMORY_ASK_FALLBACK,
    confirmers={
        "memory_remember": memory_remember_confirmation,
    },
)

DEFAULT_RULES: list[ActionGroundingRule] = [
    SPOTIFY_RULE,
    TV_RULE,
    BROWSER_RULE,
    TASKS_RULE,
    MEMORY_RULE,
]


def default_grounding(active_tool_names: set[str]) -> ToolGrounding:
    return ToolGrounding(DEFAULT_RULES, active_tool_names)
