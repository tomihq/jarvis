"""LLMClient abstraction."""

from types import SimpleNamespace

from agents.llm_client import (
    FakeLLMClient,
    ModelRef,
    coordinator_model_ref,
    default_client_for_provider,
)
from config import MODEL, default_models_config


def test_coordinator_model_ref_from_config():
    cfg = {"models": default_models_config()}
    ref = coordinator_model_ref(cfg, fallback=MODEL)
    assert ref.provider == "ollama"
    assert ref.model == MODEL


def test_model_ref_fallback():
    ref = ModelRef.from_mapping(None, fallback_model="x:1b")
    assert ref.model == "x:1b"
    assert ref.provider == "ollama"


def test_fake_client_records_calls():
    fake = FakeLLMClient(
        responses=[
            SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None))
        ]
    )
    fake.chat(
        [{"role": "user", "content": "hi"}],
        model="m1",
        options={"temperature": 0.0},
        format="json",
    )
    assert fake.calls[0]["model"] == "m1"
    assert fake.calls[0]["format"] == "json"
    assert fake.calls[0]["options"]["temperature"] == 0.0


def test_default_client_ollama():
    client = default_client_for_provider("ollama")
    assert client.__class__.__name__ == "OllamaClient"
