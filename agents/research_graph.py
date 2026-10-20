"""LangGraph research dig — sandboxed tools in, structured report out."""

from __future__ import annotations

from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from agents.specialist import (
    SAFE_TOOL_NAMES,
    _role_system_prompt,
    filter_safe_tools,
    parse_specialist_report,
)
from agents.tool_schema import tools_for_ollama
from config import CTX_LENGTH, MODEL, MODEL_KEEP_ALIVE

_MAX_ROUNDS = 10


class ResearchState(TypedDict, total=False):
    brief: str
    messages: list[Any]
    tools_used: list[str]
    rounds: int
    summary: str
    findings: list[str]
    open_questions: list[str]
    sources: list[dict[str, str]]
    ok: bool
    error: str
    provider: str
    model: str
    fallback: str | None


def _run_tool_calls(
    tool_calls: Any,
    safe: dict[str, Callable[..., Any]],
    tools_used: list[str],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for call in tool_calls or []:
        name = call.function.name
        args = call.function.arguments or {}
        fn = safe.get(name)
        if fn is None:
            result: Any = {
                "ok": False,
                "error": (
                    f"Tool {name!r} is not allowed for specialists "
                    f"(sandbox)."
                ),
            }
        else:
            try:
                result = fn(**args) if isinstance(args, dict) else fn()
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            tools_used.append(name)
        results.append(
            {
                "role": "tool",
                "tool_name": name,
                "tool_call_id": getattr(call, "id", None) or name,
                "content": str(result),
            }
        )
    return results


def build_research_graph(
    *,
    client: Any,
    model: str,
    safe_tools: dict[str, Callable[..., Any]],
    system: str,
    provider: str,
    fallback: str | None,
    num_ctx: int | None = None,
) -> Any:
    """Compile a research StateGraph bound to one LLM client + sandbox."""

    tool_payload = tools_for_ollama(safe_tools) if safe_tools else None
    ctx = num_ctx if num_ctx and num_ctx > 0 else CTX_LENGTH

    def call_model(state: ResearchState) -> dict[str, Any]:
        messages = list(state.get("messages") or [])
        rounds = int(state.get("rounds") or 0)
        try:
            response = client.chat(
                messages,
                tools=tool_payload,
                model=model,
                options={"num_ctx": ctx},
                keep_alive=MODEL_KEEP_ALIVE,
            )
        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
                "rounds": rounds + 1,
                "provider": provider,
                "model": model,
                "fallback": fallback,
            }
        message = response.message
        messages.append(message)
        return {
            "messages": messages,
            "rounds": rounds + 1,
            "provider": provider,
            "model": model,
            "fallback": fallback,
        }

    def run_tools(state: ResearchState) -> dict[str, Any]:
        messages = list(state.get("messages") or [])
        if not messages:
            return {}
        last = messages[-1]
        tool_calls = getattr(last, "tool_calls", None) or None
        tools_used = list(state.get("tools_used") or [])
        tool_msgs = _run_tool_calls(tool_calls, safe_tools, tools_used)
        messages.extend(tool_msgs)
        return {"messages": messages, "tools_used": tools_used}

    def finalize(state: ResearchState) -> dict[str, Any]:
        if state.get("ok") is False and state.get("error"):
            return {
                "ok": False,
                "summary": "",
                "findings": [],
                "open_questions": [],
                "sources": [],
            }
        messages = list(state.get("messages") or [])
        raw = ""
        if messages:
            last = messages[-1]
            raw = (getattr(last, "content", None) or "").strip()
            if isinstance(last, dict):
                raw = str(last.get("content") or "").strip()
        report = parse_specialist_report(raw)
        return {
            "ok": True,
            "summary": report["summary"],
            "findings": report["findings"],
            "open_questions": report["open_questions"],
            "sources": report["sources"],
            "error": "",
        }

    def route_after_model(state: ResearchState) -> str:
        if state.get("ok") is False and state.get("error"):
            return "finalize"
        if int(state.get("rounds") or 0) >= _MAX_ROUNDS:
            return "finalize"
        messages = state.get("messages") or []
        if not messages:
            return "finalize"
        last = messages[-1]
        tool_calls = getattr(last, "tool_calls", None) or None
        if tool_calls:
            return "tools"
        return "finalize"

    graph = StateGraph(ResearchState)
    graph.add_node("call_model", call_model)
    graph.add_node("tools", run_tools)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "call_model")
    graph.add_conditional_edges(
        "call_model",
        route_after_model,
        {"tools": "tools", "finalize": "finalize"},
    )
    graph.add_edge("tools", "call_model")
    graph.add_edge("finalize", END)
    return graph.compile()


def run_research_graph(
    *,
    brief: str,
    cfg: dict,
    tools: dict[str, Callable[..., Any]],
    router: Any | None = None,
    llm: Any | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Entry used by ask_specialist / run_job for role=research."""
    from agents.model_router import ModelRouter

    text = (brief or "").strip()
    if not text:
        return {"ok": False, "error": "brief is required", "role": "research"}

    router = router or ModelRouter(cfg)
    ref, client, note = router.resolve_client("research")
    if llm is not None:
        client = llm
    use_model = model or ref.model or MODEL
    safe = filter_safe_tools(tools)
    # Ensure allowlist is honored even if filter missed something.
    safe = {k: v for k, v in safe.items() if k in SAFE_TOOL_NAMES}

    system = _role_system_prompt("research")
    if note:
        system += f"\n(Runtime note for coordinator: {note})"

    provider = (
        "ollama" if note and "ollama" in note else (ref.provider or "ollama")
    )
    compiled = build_research_graph(
        client=client,
        model=use_model,
        safe_tools=safe,
        system=system,
        provider=provider,
        fallback=note,
        num_ctx=ref.num_ctx,
    )
    initial: ResearchState = {
        "brief": text,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ],
        "tools_used": [],
        "rounds": 0,
        "ok": True,
        "error": "",
        "summary": "",
        "findings": [],
        "open_questions": [],
        "sources": [],
        "provider": provider,
        "model": use_model,
        "fallback": note,
    }
    final = compiled.invoke(initial)
    if final.get("ok") is False:
        return {
            "ok": False,
            "role": "research",
            "error": final.get("error") or "research graph failed",
            "provider": final.get("provider") or provider,
            "model": final.get("model") or use_model,
            "fallback": final.get("fallback") or note,
            "tools_used": list(final.get("tools_used") or []),
        }
    if int(final.get("rounds") or 0) >= _MAX_ROUNDS and not (
        final.get("summary") or ""
    ).strip():
        return {
            "ok": False,
            "role": "research",
            "error": "specialist exceeded max rounds",
            "provider": final.get("provider") or provider,
            "model": final.get("model") or use_model,
            "fallback": final.get("fallback") or note,
            "tools_used": list(final.get("tools_used") or []),
        }
    return {
        "ok": True,
        "role": "research",
        "summary": final.get("summary")
        or "The specialist finished without a summary.",
        "findings": list(final.get("findings") or []),
        "open_questions": list(final.get("open_questions") or []),
        "sources": list(final.get("sources") or []),
        "provider": final.get("provider") or provider,
        "model": final.get("model") or use_model,
        "fallback": final.get("fallback") or note,
        "tools_used": list(final.get("tools_used") or []),
        "engine": "langgraph",
    }
