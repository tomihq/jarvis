"""Prepare a prompt-cache-friendly variant of the local coordinator model.

Why this exists
---------------
Ollama's stock ``llama3.1`` template renders the tool schemas *inside the
last user message* ("Given the following functions ... Question: ...").
Two consequences for Jarvis, which sends ~29 tools (~2.7k tokens) per turn:

* the tool block sits after the per-turn text, so llama.cpp's KV-cache
  prefix reuse never covers it — every turn re-evaluates ~3k tokens;
* on the second round of a turn (after a tool result) the user message is
  no longer last, the block disappears, and the prefix diverges again.

The derived model below keeps the same weights (``FROM`` the base, no copy)
and only changes the template so tools are rendered once, at the very start
of the system block, before anything that changes per turn. Measured on an
RTX 3060: per-turn prefill drops from ~3.6k tokens (~2.3s) to a few hundred.

This is an implementation detail: the user keeps configuring ``llama3.1:8b``
and :func:`resolve_ollama_model` swaps in the prepared variant transparently.
Anything that is not the stock llama3.1-style template is left untouched.
"""

from __future__ import annotations

from typing import Any

# Stock Ollama llama3.x templates carry this sentence in the user turn.
STOCK_TOOLS_IN_USER_MARKER = "Given the following functions"

DERIVED_PREFIX = "jarvis-"

# Same wire format as the stock template (so Ollama's tool-call parser keeps
# working), tools moved to the head of the system block.
COORDINATOR_TEMPLATE = """{{- if or .System .Tools }}<|start_header_id|>system<|end_header_id|>
{{- if .Tools }}

Cutting Knowledge Date: December 2023

You are a helpful assistant with tool calling capabilities. You have access to the following functions. When calling a function is the right next step, respond with a JSON object in the format {"name": function name, "parameters": dictionary of argument name and its value}. Do not use variables. Only call a function when it is actually needed to fulfil the user's request; for greetings, acknowledgements and ordinary conversation answer directly in plain text. When you receive a tool call response, use the output to format an answer to the original user question.

{{ range .Tools }}
{{- . }}
{{ end }}
{{- end }}
{{- if .System }}

{{ .System }}
{{- end }}<|eot_id|>
{{- end }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 }}
{{- if eq .Role "user" }}<|start_header_id|>user<|end_header_id|>

{{ .Content }}<|eot_id|>{{ if $last }}<|start_header_id|>assistant<|end_header_id|>

{{ end }}
{{- else if eq .Role "assistant" }}<|start_header_id|>assistant<|end_header_id|>
{{- if .ToolCalls }}
{{ range .ToolCalls }}
{"name": "{{ .Function.Name }}", "parameters": {{ .Function.Arguments }}}{{ end }}
{{- else }}

{{ .Content }}
{{- end }}{{ if not $last }}<|eot_id|>{{ end }}
{{- else if eq .Role "tool" }}<|start_header_id|>ipython<|end_header_id|>

{{ .Content }}<|eot_id|>{{ if $last }}<|start_header_id|>assistant<|end_header_id|>

{{ end }}
{{- end }}
{{- end }}"""


def derived_name(base: str) -> str:
    """``llama3.1:8b`` → ``jarvis-llama3.1:8b`` (tag kept so ``ollama list`` reads well)."""
    if base.startswith(DERIVED_PREFIX):
        return base
    return f"{DERIVED_PREFIX}{base}"


def needs_template_fix(template: str | None) -> bool:
    return STOCK_TOOLS_IN_USER_MARKER in (template or "")


def _template_of(info: Any) -> str:
    if isinstance(info, dict):
        return str(info.get("template") or "")
    return str(getattr(info, "template", "") or "")


# base model name → name to actually send to Ollama. Memoised per process so
# the ``show`` round-trips happen once, including when Ollama is unreachable.
_resolved: dict[str, str] = {}


def resolve_ollama_model(
    base: str | None,
    *,
    client: Any = None,
    log: Any = print,
) -> str | None:
    """Return the model name to send to Ollama for ``base``.

    Creates ``jarvis-<base>`` (sharing the base weights) the first time a
    stock llama3.1-style model is seen, recreates it when our template
    changed, and falls back to ``base`` on any error so a missing/odd Ollama
    never blocks a turn.
    """
    if not base:
        return base
    cached = _resolved.get(base)
    if cached is not None:
        return cached

    resolved = base
    try:
        if client is None:
            import ollama

            client = ollama
        if needs_template_fix(_template_of(client.show(base))):
            name = derived_name(base)
            try:
                up_to_date = (
                    _template_of(client.show(name)).strip()
                    == COORDINATOR_TEMPLATE.strip()
                )
            except Exception:
                up_to_date = False
            if not up_to_date:
                client.create(
                    model=name,
                    from_=base,
                    template=COORDINATOR_TEMPLATE,
                )
                log(
                    f"[model] prepared {name} from {base} "
                    "(tools rendered once in the system prefix)"
                )
            resolved = name
    except Exception as exc:
        log(f"[model] using {base} as-is ({exc})")

    _resolved[base] = resolved
    return resolved


def reset_cache() -> None:
    """Tests only."""
    _resolved.clear()
