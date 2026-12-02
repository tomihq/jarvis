"""LLM client abstraction — coordinator uses this; specialists later too."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Protocol


class ModelCredentialsError(RuntimeError):
    """A configured provider cannot authenticate the request."""

    def __init__(self, *, status: int | None = None) -> None:
        self.status = status
        super().__init__(
            "Jarvis couldn't authenticate with the cloud model. Check the API key "
            "or unlock the Linux keyring. To change the model or key, run make config, "
            "choose Model, then run make restart."
        )


@dataclass
class ModelRef:
    provider: str
    model: str
    base_url: str | None = None
    api_key_env: str | None = None
    num_ctx: int | None = None
    api_key_keyring: bool = False

    @classmethod
    def from_mapping(cls, data: dict | None, *, fallback_model: str) -> ModelRef:
        data = data or {}
        base = data.get("base_url")
        key_env = data.get("api_key_env")
        raw_ctx = data.get("num_ctx")
        num_ctx = None
        if raw_ctx is not None:
            try:
                num_ctx = int(raw_ctx)
            except (TypeError, ValueError):
                num_ctx = None
        return cls(
            provider=str(data.get("provider") or "ollama"),
            model=str(data.get("model") or fallback_model),
            base_url=str(base).strip() if base else None,
            api_key_env=str(key_env).strip() if key_env else None,
            num_ctx=num_ctx,
            api_key_keyring=data.get("api_key_keyring") is True,
        )


class LLMClient(Protocol):
    def chat(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
        format: Any = None,
    ) -> Any: ...

    def chat_stream(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
        format: Any = None,
    ) -> Iterator[Any]: ...


def coerce_chat_message(
    message: Any,
    *,
    default_role: str = "assistant",
) -> dict[str, Any]:
    """Normalize chat messages to plain dicts for the Ollama client.

    Streamed rounds used to append ``SimpleNamespace`` assistant messages
    without ``role``. The next request then crashed with
    ``'types.SimpleNamespace' object is not iterable`` — which surfaced
    to the user as \"I couldn't process that request.\"
    """
    if isinstance(message, dict):
        out = dict(message)
        if not out.get("role"):
            out["role"] = default_role
        if out.get("content") is None:
            out["content"] = ""
        return out

    role = getattr(message, "role", None) or default_role
    content = getattr(message, "content", None)
    if content is None:
        content = ""
    out = {"role": str(role), "content": content}
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        out["tool_calls"] = tool_calls
    # Ollama tool results sometimes use tool_name on the message object.
    tool_name = getattr(message, "tool_name", None)
    if tool_name and "tool_name" not in out:
        out["tool_name"] = tool_name
    return out


def messages_for_llm(messages: list[Any]) -> list[dict[str, Any]]:
    return [coerce_chat_message(m) for m in messages]


# Ollama reports these on every response (and on the final streamed chunk),
# all durations in nanoseconds. They are the only honest way to tell a cold
# prefill / model reload apart from slow generation.
_STAT_FIELDS = (
    "load_duration",
    "prompt_eval_count",
    "prompt_eval_duration",
    "eval_count",
    "eval_duration",
    "total_duration",
)


def inference_stats(response: Any) -> dict[str, int] | None:
    """Extract Ollama timing counters from a response / final chunk.

    Returns ``None`` when the object carries none of them (fakes, other
    providers), so callers can log wall time only.
    """
    if response is None:
        return None
    stats: dict[str, int] = {}
    for key in _STAT_FIELDS:
        if isinstance(response, dict):
            value = response.get(key)
        else:
            value = getattr(response, key, None)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            stats[key] = int(value)
    return stats or None


def format_inference_stats(
    stats: dict[str, int] | None,
    *,
    wall_seconds: float,
) -> str:
    """One-line human summary: ``load=0.00s prefill=890tok/0.55s gen=109tok/2.29s wall=2.84s``.

    ``prefill`` reports the prompt size and the time Ollama spent on it. A
    9k-token prompt that prefills in <0.1s means the KV-cache prefix hit;
    the same prompt taking seconds means a cold cache (or a model reload,
    which shows up in ``load``).
    """
    if not stats:
        return f"wall={wall_seconds:.2f}s"

    def secs(key: str) -> float:
        return stats.get(key, 0) / 1e9

    parts = []
    if "load_duration" in stats:
        parts.append(f"load={secs('load_duration'):.2f}s")
    if "prompt_eval_count" in stats or "prompt_eval_duration" in stats:
        parts.append(
            f"prefill={stats.get('prompt_eval_count', 0)}tok/"
            f"{secs('prompt_eval_duration'):.2f}s"
        )
    if "eval_count" in stats or "eval_duration" in stats:
        parts.append(
            f"gen={stats.get('eval_count', 0)}tok/"
            f"{secs('eval_duration'):.2f}s"
        )
    parts.append(f"wall={wall_seconds:.2f}s")
    return " ".join(parts)


def _chat_kwargs(
    *,
    messages: list[Any],
    tools: Any,
    model: str | None,
    options: dict | None,
    keep_alive: str | None,
    format: Any = None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages_for_llm(messages),
    }
    if options is not None:
        kwargs["options"] = options
    if keep_alive is not None:
        kwargs["keep_alive"] = keep_alive
    if tools:
        kwargs["tools"] = tools
    if format is not None:
        kwargs["format"] = format
    return kwargs


class OllamaClient:
    """Thin wrapper around ollama.chat (current production path).

    Every local call funnels through here, so this is also where the
    configured model name is swapped for its prompt-cache-friendly variant
    (see ``agents.ollama_models``). Doing it in one place keeps the
    coordinator, extractor, narrator and specialists on the *same* loaded
    runner instead of two models that happen to share weights.
    """

    @staticmethod
    def _model_name(model: str | None) -> str | None:
        from agents.ollama_models import resolve_ollama_model

        return resolve_ollama_model(model)

    def chat(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
        format: Any = None,
    ) -> Any:
        import ollama

        return ollama.chat(
            **_chat_kwargs(
                messages=messages,
                tools=tools,
                model=self._model_name(model),
                options=options,
                keep_alive=keep_alive,
                format=format,
            )
        )

    def chat_stream(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
        format: Any = None,
    ) -> Iterator[Any]:
        import ollama

        kwargs = _chat_kwargs(
            messages=messages,
            tools=tools,
            model=self._model_name(model),
            options=options,
            keep_alive=keep_alive,
            format=format,
        )
        kwargs["stream"] = True
        return ollama.chat(**kwargs)


@dataclass
class FakeLLMClient:
    """Deterministic client for tests — no network."""

    responses: list[Any] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    # When set, chat_stream yields these content pieces then the response head.
    stream_pieces: list[str] | None = None

    def chat(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
        format: Any = None,
    ) -> Any:
        self.calls.append(
            {
                "messages": messages,
                "tools": tools,
                "model": model,
                "options": options,
                "keep_alive": keep_alive,
                "format": format,
                "stream": False,
            }
        )
        if not self.responses:
            raise RuntimeError("FakeLLMClient has no responses left")
        return self.responses.pop(0)

    def chat_stream(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
        format: Any = None,
    ) -> Iterator[Any]:
        self.calls.append(
            {
                "messages": messages,
                "tools": tools,
                "model": model,
                "options": options,
                "keep_alive": keep_alive,
                "format": format,
                "stream": True,
            }
        )
        if not self.responses:
            raise RuntimeError("FakeLLMClient has no responses left")
        response = self.responses.pop(0)
        message = getattr(response, "message", response)
        content = getattr(message, "content", None) or ""
        tool_calls = getattr(message, "tool_calls", None)
        pieces = self.stream_pieces
        # stream_pieces is only a hint for the matching content; later
        # rounds (post-tool) must use that response's own content.
        if pieces is None or (
            content and "".join(pieces) != content
        ):
            pieces = [content] if content else [""]
        for piece in pieces:
            yield SimpleNamespace(
                message=SimpleNamespace(content=piece, tool_calls=None)
            )
        # Final chunk may carry tool_calls (ollama-style).
        yield SimpleNamespace(
            message=SimpleNamespace(content="", tool_calls=tool_calls)
        )


def coordinator_model_ref(cfg: dict | None, *, fallback: str) -> ModelRef:
    models = (cfg or {}).get("models") or {}
    return ModelRef.from_mapping(models.get("coordinator"), fallback_model=fallback)


def default_client_for_provider(provider: str) -> LLMClient:
    if provider == "ollama":
        return OllamaClient()
    if provider == "fake":
        return FakeLLMClient()
    # Unknown / unfinished providers fall back to Ollama.
    return OllamaClient()
