"""HTTP chat-completions client for any local or remote OpenAPI-style endpoint.

Provider-agnostic: configure ``base_url`` (+ optional ``api_key_env``).
Works with common self-hosted servers that expose ``/chat/completions``.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import Any, Callable, Iterator

from agents.llm_client import ModelCredentialsError


def _headers() -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    return headers


def _normalize_messages(messages: list[Any]) -> list[dict[str, Any]]:
    from agents.llm_client import messages_for_llm

    out: list[dict[str, Any]] = []
    pending_calls: dict[str, str] = {}
    for raw in messages_for_llm(messages):
        role = raw.get("role") or "user"
        msg: dict[str, Any] = {"role": role, "content": raw.get("content") or ""}
        if role == "tool":
            call_id = raw.get("tool_call_id")
            if not call_id:
                tool_name = raw.get("tool_name") or raw.get("name")
                call_id = next(
                    (key for key, name in pending_calls.items() if name == tool_name),
                    None,
                )
            # Interrupted sessions may retain a tool result without its call.
            if call_id not in pending_calls:
                continue
            del pending_calls[call_id]
            msg["tool_call_id"] = call_id
        else:
            pending_calls.clear()
        tool_calls = raw.get("tool_calls")
        if tool_calls:
            msg["tool_calls"] = tool_calls_to_wire(tool_calls)
            pending_calls.update(
                (call["id"], call["function"]["name"]) for call in msg["tool_calls"]
            )
            if not msg["content"]:
                msg["content"] = None
        out.append(msg)
    return out


def tool_calls_to_wire(tool_calls: Any) -> list[dict[str, Any]]:
    mapped: list[dict[str, Any]] = []
    for i, call in enumerate(tool_calls or []):
        if isinstance(call, dict):
            fn = call.get("function") or {}
            name = fn.get("name") or call.get("name")
            args = fn.get("arguments") or call.get("arguments") or {}
            call_id = call.get("id") or f"call_{i}"
        else:
            fn_obj = getattr(call, "function", None)
            name = getattr(fn_obj, "name", None) if fn_obj else None
            args = getattr(fn_obj, "arguments", None) if fn_obj else {}
            call_id = getattr(call, "id", None) or f"call_{i}"
        if isinstance(args, dict):
            args_s = json.dumps(args)
        else:
            args_s = str(args or "{}")
        mapped.append(
            {
                "id": str(call_id),
                "type": "function",
                "function": {"name": name, "arguments": args_s},
            }
        )
    return mapped


def tools_to_wire(tools: Any) -> list[dict[str, Any]] | None:
    """Accept Ollama-style tool schemas or flat function definitions."""
    if not tools:
        return None
    out: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "function" and "function" in tool:
            out.append(tool)
            continue
        fn = tool.get("function")
        if isinstance(fn, dict) and fn.get("name"):
            out.append({"type": "function", "function": fn})
            continue
        name = tool.get("name")
        if name:
            out.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": tool.get("description") or "",
                        "parameters": tool.get("parameters")
                        or {"type": "object", "properties": {}},
                    },
                }
            )
    return out or None


def parse_tool_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def message_from_completion(choice_message: dict[str, Any]) -> SimpleNamespace:
    content = choice_message.get("content") or ""
    raw_calls = choice_message.get("tool_calls") or []
    tool_calls = []
    for call in raw_calls:
        fn = call.get("function") or {}
        tool_calls.append(
            SimpleNamespace(
                id=call.get("id"),
                function=SimpleNamespace(
                    name=fn.get("name"),
                    arguments=parse_tool_args(fn.get("arguments")),
                ),
            )
        )
    return SimpleNamespace(
        role=choice_message.get("role") or "assistant",
        content=content,
        tool_calls=tool_calls or None,
    )


class HttpChatStatusError(RuntimeError):
    """HTTP failure with a status safe to display to the user."""

    def __init__(self, status: int):
        self.status = status
        super().__init__(f"http_chat HTTP {status}")


class HttpChatClient:
    """POST ``{base_url}/chat/completions`` — vendor-neutral HTTP LLM."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        api_key_loader: Callable[[], str] | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key
        self.api_key_loader = api_key_loader
        self.timeout = timeout

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self.base_url:
            raise RuntimeError("http_chat base_url is required")
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers=_headers(),
            method="POST",
        )
        api_key = self.api_key_loader() if self.api_key_loader else self.api_key
        if api_key:
            req.add_unredirected_header("Authorization", f"Bearer {api_key}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            exc.close()
            if api_key and exc.code in (401, 403):
                raise ModelCredentialsError(status=exc.code) from None
            raise HttpChatStatusError(exc.code) from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise TimeoutError("http_chat request timed out") from None
            raise RuntimeError(
                f"http_chat request failed: {exc.reason}"
            ) from exc
        return json.loads(raw)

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
        del options, keep_alive, format
        body: dict[str, Any] = {
            "model": model,
            "messages": _normalize_messages(messages),
        }
        wire_tools = tools_to_wire(tools)
        if wire_tools:
            body["tools"] = wire_tools
        payload = self._post("/chat/completions", body)
        choices = payload.get("choices") or []
        if not choices:
            raise RuntimeError("http_chat returned no choices")
        message = message_from_completion(choices[0].get("message") or {})
        return SimpleNamespace(message=message)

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
        response = self.chat(
            messages,
            tools=tools,
            model=model,
            options=options,
            keep_alive=keep_alive,
            format=format,
        )
        message = response.message
        content = getattr(message, "content", None) or ""
        if content:
            yield SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=None)
            )
        yield SimpleNamespace(
            message=SimpleNamespace(
                content="",
                tool_calls=getattr(message, "tool_calls", None),
            )
        )
