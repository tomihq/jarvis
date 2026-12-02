"""http_chat client + ModelRouter wiring (vendor-agnostic)."""

from __future__ import annotations

import json

from agents.http_chat import HttpChatClient, message_from_completion
from agents.llm_client import ModelRef
from agents.model_router import ModelRouter


def test_tool_results_match_provider_call_ids():
    from agents.http_chat import _normalize_messages

    messages = [
        {"role": "tool", "tool_name": "lookup", "content": "orphan"},
        {
            "role": "assistant",
            "tool_calls": [
                {"id": "first", "function": {"name": "lookup"}},
                {"id": "second", "function": {"name": "lookup"}},
            ],
        },
        {"role": "tool", "tool_name": "lookup", "tool_call_id": "second", "content": "2"},
        {"role": "tool", "tool_name": "lookup", "tool_call_id": "first", "content": "1"},
    ]

    wire = _normalize_messages(messages)
    assert [message["role"] for message in wire] == ["assistant", "tool", "tool"]
    assert [message["tool_call_id"] for message in wire[1:]] == ["second", "first"]


def test_message_from_completion_tool_calls():
    msg = message_from_completion(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "web_search",
                        "arguments": '{"query": "TCP"}',
                    },
                }
            ],
        }
    )
    assert msg.tool_calls
    assert msg.tool_calls[0].function.name == "web_search"
    assert msg.tool_calls[0].function.arguments["query"] == "TCP"


def test_http_chat_posts(monkeypatch):
    captured: dict = {}

    def fake_urlopen(req, timeout=120.0):
        captured["url"] = req.full_url
        body = json.loads(req.data.decode("utf-8"))
        captured["body"] = body

        class Resp:
            def read(self):
                return json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "hello from local",
                                }
                            }
                        ]
                    }
                ).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return Resp()

    import agents.http_chat as hc

    monkeypatch.setattr(hc.urllib.request, "urlopen", fake_urlopen)
    client = HttpChatClient(base_url="http://127.0.0.1:11434/v1")
    out = client.chat(
        [{"role": "user", "content": "hi"}],
        model="local-model",
    )
    assert out.message.content == "hello from local"
    assert captured["url"].endswith("/chat/completions")
    assert captured["body"]["model"] == "local-model"


def test_router_http_chat_requires_base_url():
    cfg = {
        "models": {
            "specialists": {
                "research": {
                    "provider": "http_chat",
                    "model": "big-local",
                }
            }
        }
    }
    router = ModelRouter(cfg)
    _ref, client, note = router.resolve_client("research")
    assert note is not None
    assert "base_url" in note
    assert client.__class__.__name__ == "OllamaClient"


def test_router_http_chat_with_base_url():
    cfg = {
        "models": {
            "specialists": {
                "research": {
                    "provider": "http_chat",
                    "model": "big-local",
                    "base_url": "http://127.0.0.1:8000/v1",
                }
            }
        }
    }
    router = ModelRouter(cfg)
    ref, client, note = router.resolve_client("research")
    assert note is None
    assert ref.base_url == "http://127.0.0.1:8000/v1"
    assert isinstance(client, HttpChatClient)


def test_model_ref_parses_base_url_and_key_env():
    ref = ModelRef.from_mapping(
        {
            "provider": "http_chat",
            "model": "x",
            "base_url": "http://localhost:11434/v1",
            "api_key_env": "JARVIS_LLM_API_KEY",
        },
        fallback_model="fallback",
    )
    assert ref.base_url == "http://localhost:11434/v1"
    assert ref.api_key_env == "JARVIS_LLM_API_KEY"


def test_model_ref_parses_num_ctx():
    ref = ModelRef.from_mapping(
        {"provider": "ollama", "model": "big", "num_ctx": 8192},
        fallback_model="fallback",
    )
    assert ref.num_ctx == 8192


def test_http_chat_sends_bearer_when_key_env_set(monkeypatch):
    monkeypatch.setenv("JARVIS_LLM_API_KEY", "secret-token")
    captured: dict = {}

    def fake_urlopen(req, timeout=120.0):
        captured["auth"] = req.get_header("Authorization")

        class Resp:
            def read(self):
                return json.dumps(
                    {
                        "choices": [
                            {"message": {"role": "assistant", "content": "ok"}}
                        ]
                    }
                ).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return Resp()

    import agents.http_chat as hc

    monkeypatch.setattr(hc.urllib.request, "urlopen", fake_urlopen)
    cfg = {
        "models": {
            "specialists": {
                "research": {
                    "provider": "http_chat",
                    "model": "m",
                    "base_url": "http://127.0.0.1:8000/v1",
                    "api_key_env": "JARVIS_LLM_API_KEY",
                }
            }
        }
    }
    router = ModelRouter(cfg)
    _ref, client, note = router.resolve_client("research")
    assert note is None
    client.chat([{"role": "user", "content": "hi"}], model="m")
    assert captured["auth"] == "Bearer secret-token"
