"""Derived coordinator model: tools rendered once in the cached prefix.

Host-side regression for the per-turn prefill cost: the stock llama3.1
template puts ~2.7k tokens of tool schemas in the last user message, after
everything that changes per turn, so the KV cache never covered them.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from agents import ollama_models
from agents.llm_client import OllamaClient
from agents.ollama_models import (
    COORDINATOR_TEMPLATE,
    derived_name,
    needs_template_fix,
    resolve_ollama_model,
)

STOCK_LLAMA31_TEMPLATE = (
    "{{- if or .System .Tools }}<|start_header_id|>system<|end_header_id|>"
    "...{{- if and $.Tools $last }}\n\nGiven the following functions, please "
    "respond with a JSON for a function call ...Question: {{ .Content }}"
)


class _FakeOllama:
    def __init__(self, models: dict[str, str]):
        self.models = dict(models)
        self.created: list[dict] = []

    def show(self, model: str):
        if model not in self.models:
            raise RuntimeError(f"model '{model}' not found")
        return SimpleNamespace(template=self.models[model])

    def create(self, *, model: str, from_: str, template: str):
        assert from_ in self.models
        self.models[model] = template
        self.created.append({"model": model, "from_": from_})
        return SimpleNamespace(status="success")


@pytest.fixture(autouse=True)
def _fresh_cache():
    ollama_models.reset_cache()
    yield
    ollama_models.reset_cache()


def test_template_moves_tools_into_system_block():
    """Tools must come before .System (the per-turn tail) and never in the user turn."""
    assert not needs_template_fix(COORDINATOR_TEMPLATE)
    tools_at = COORDINATOR_TEMPLATE.index("{{ range .Tools }}")
    system_at = COORDINATOR_TEMPLATE.index("{{ .System }}")
    user_at = COORDINATOR_TEMPLATE.index('eq .Role "user"')
    assert tools_at < system_at < user_at
    # Same tool-call wire format as stock, so Ollama keeps parsing tool_calls.
    assert (
        '{"name": "{{ .Function.Name }}", "parameters": '
        "{{ .Function.Arguments }}}"
    ) in COORDINATOR_TEMPLATE


def test_stock_llama_template_is_detected():
    assert needs_template_fix(STOCK_LLAMA31_TEMPLATE)
    assert not needs_template_fix("{{ .System }}{{ .Prompt }}")
    assert not needs_template_fix(None)


def test_derived_name_keeps_tag():
    assert derived_name("llama3.1:8b") == "jarvis-llama3.1:8b"
    assert derived_name("jarvis-llama3.1:8b") == "jarvis-llama3.1:8b"


def test_resolve_creates_derived_once_and_memoises():
    fake = _FakeOllama({"llama3.1:8b": STOCK_LLAMA31_TEMPLATE})
    logs: list[str] = []
    name = resolve_ollama_model("llama3.1:8b", client=fake, log=logs.append)
    assert name == "jarvis-llama3.1:8b"
    assert fake.created == [{"model": "jarvis-llama3.1:8b", "from_": "llama3.1:8b"}]
    assert fake.models["jarvis-llama3.1:8b"] == COORDINATOR_TEMPLATE
    assert logs and "prepared" in logs[0]

    # Second call: memoised, no more round-trips.
    again = resolve_ollama_model("llama3.1:8b", client=None, log=logs.append)
    assert again == name
    assert len(fake.created) == 1


def test_resolve_reuses_existing_up_to_date_variant():
    fake = _FakeOllama(
        {
            "llama3.1:8b": STOCK_LLAMA31_TEMPLATE,
            "jarvis-llama3.1:8b": COORDINATOR_TEMPLATE,
        }
    )
    name = resolve_ollama_model("llama3.1:8b", client=fake, log=lambda _: None)
    assert name == "jarvis-llama3.1:8b"
    assert fake.created == []


def test_resolve_recreates_when_template_changed():
    fake = _FakeOllama(
        {
            "llama3.1:8b": STOCK_LLAMA31_TEMPLATE,
            "jarvis-llama3.1:8b": "old template",
        }
    )
    resolve_ollama_model("llama3.1:8b", client=fake, log=lambda _: None)
    assert len(fake.created) == 1
    assert fake.models["jarvis-llama3.1:8b"] == COORDINATOR_TEMPLATE


def test_resolve_leaves_non_llama_templates_alone():
    fake = _FakeOllama({"qwen3:4b": "{{ .System }} <chatml stuff>"})
    assert resolve_ollama_model("qwen3:4b", client=fake, log=lambda _: None) == "qwen3:4b"
    assert fake.created == []


def test_resolve_falls_back_to_base_when_ollama_unavailable():
    class _Down:
        def show(self, model):
            raise ConnectionError("ollama not running")

    logs: list[str] = []
    assert resolve_ollama_model("llama3.1:8b", client=_Down(), log=logs.append) == "llama3.1:8b"
    assert logs and "as-is" in logs[0]
    assert resolve_ollama_model(None, client=_Down()) is None


def test_ollama_client_swaps_model_name(monkeypatch):
    """Every local call goes through OllamaClient, so the swap happens once there."""
    fake = _FakeOllama({"llama3.1:8b": STOCK_LLAMA31_TEMPLATE})
    real_resolve = ollama_models.resolve_ollama_model
    monkeypatch.setattr(
        ollama_models,
        "resolve_ollama_model",
        lambda base, **_: real_resolve(base, client=fake, log=lambda _: None),
    )
    seen: dict = {}

    def _chat(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None))

    import ollama

    monkeypatch.setattr(ollama, "chat", _chat)
    OllamaClient().chat([{"role": "user", "content": "hi"}], model="llama3.1:8b")
    assert seen["model"] == "jarvis-llama3.1:8b"
    assert fake.created and fake.created[0]["from_"] == "llama3.1:8b"
