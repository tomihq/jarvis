"""LLM client abstraction — coordinator uses this; specialists later too."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ModelRef:
    provider: str
    model: str

    @classmethod
    def from_mapping(cls, data: dict | None, *, fallback_model: str) -> ModelRef:
        data = data or {}
        return cls(
            provider=str(data.get("provider") or "ollama"),
            model=str(data.get("model") or fallback_model),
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
    ) -> Any: ...


class OllamaClient:
    """Thin wrapper around ollama.chat (current production path)."""

    def chat(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
    ) -> Any:
        import ollama

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }
        if options is not None:
            kwargs["options"] = options
        if keep_alive is not None:
            kwargs["keep_alive"] = keep_alive
        if tools:
            kwargs["tools"] = tools
        return ollama.chat(**kwargs)


@dataclass
class FakeLLMClient:
    """Deterministic client for tests — no network."""

    responses: list[Any] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def chat(
        self,
        messages: list[Any],
        *,
        tools: Any = None,
        model: str | None = None,
        options: dict | None = None,
        keep_alive: str | None = None,
    ) -> Any:
        self.calls.append(
            {
                "messages": messages,
                "tools": tools,
                "model": model,
                "options": options,
                "keep_alive": keep_alive,
            }
        )
        if not self.responses:
            raise RuntimeError("FakeLLMClient has no responses left")
        return self.responses.pop(0)


def coordinator_model_ref(cfg: dict | None, *, fallback: str) -> ModelRef:
    models = (cfg or {}).get("models") or {}
    return ModelRef.from_mapping(models.get("coordinator"), fallback_model=fallback)


def default_client_for_provider(provider: str) -> LLMClient:
    if provider == "ollama":
        return OllamaClient()
    if provider == "fake":
        return FakeLLMClient()
    # Unknown providers fall back to Ollama until Phase 4 wires Anthropic/etc.
    return OllamaClient()
