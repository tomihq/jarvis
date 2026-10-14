"""LLMClient abstraction."""

from types import SimpleNamespace

from agents.llm_client import (
    FakeLLMClient,
    ModelRef,
    coordinator_model_ref,
    default_client_for_provider,
    format_inference_stats,
    inference_stats,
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


def test_inference_stats_from_ollama_like_response():
    response = SimpleNamespace(
        message=SimpleNamespace(content="hi", tool_calls=None),
        load_duration=0,
        prompt_eval_count=890,
        prompt_eval_duration=550_000_000,
        eval_count=109,
        eval_duration=2_290_000_000,
        total_duration=2_840_000_000,
    )
    stats = inference_stats(response)
    assert stats["prompt_eval_count"] == 890
    line = format_inference_stats(stats, wall_seconds=2.84)
    assert line == "load=0.00s prefill=890tok/0.55s gen=109tok/2.29s wall=2.84s"


def test_inference_stats_absent_falls_back_to_wall():
    """Fakes / other providers have no counters: log wall time only."""
    fake_response = SimpleNamespace(
        message=SimpleNamespace(content="hi", tool_calls=None)
    )
    assert inference_stats(fake_response) is None
    assert inference_stats(None) is None
    assert format_inference_stats(None, wall_seconds=1.5) == "wall=1.50s"


def test_inference_stats_from_dict_chunk():
    chunk = {"message": {"content": ""}, "eval_count": 3, "eval_duration": 10**9}
    stats = inference_stats(chunk)
    assert stats == {"eval_count": 3, "eval_duration": 10**9}
