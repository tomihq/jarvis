"""Convert Python tool callables to Ollama Tool schemas.

Ollama's stock ``convert_function_to_tool`` rebuilds each property as
``{type, description}`` only and **drops ``enum``**. We preserve enums
(from ``Literal[...]``) so discriminators like ``due_type`` stay tight.
"""

from __future__ import annotations

import inspect
import re
from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import Any, get_type_hints

import pydantic
from ollama import Tool


def _parse_docstring(doc_string: str | None) -> dict[str, str]:
    parsed: dict[str, str] = defaultdict(str)
    if not doc_string:
        return parsed

    key = str(hash(doc_string))
    for line in doc_string.splitlines():
        lowered = line.lower().strip()
        if lowered.startswith("args:"):
            key = "args"
        elif lowered.startswith(("returns:", "yields:", "raises:")):
            key = "_"
        else:
            parsed[key] += f"{line.strip()}\n"

    last_key = None
    for line in parsed["args"].splitlines():
        line = line.strip()
        if ":" in line:
            parts = re.split(r"(?:\(([^)]*)\)|:)\s*", line, maxsplit=1)
            arg_name = parts[0].strip()
            last_key = arg_name
            arg_description = parts[-1].strip()
            if len(parts) > 2 and parts[1]:
                arg_description = parts[-1].split(":", 1)[-1].strip()
            parsed[last_key] = arg_description
        elif last_key and line:
            parsed[last_key] += " " + line
    return parsed


def _property_from_schema(
    raw: dict[str, Any],
    *,
    description: str,
) -> dict[str, Any]:
    """Flatten optional/null unions; keep type + enum + description."""
    enum = raw.get("enum")
    typ = raw.get("type")

    if "anyOf" in raw:
        non_null = [t for t in raw["anyOf"] if t.get("type") != "null"]
        if len(non_null) == 1:
            branch = non_null[0]
            typ = branch.get("type", typ)
            enum = branch.get("enum", enum)
        else:
            typ = ", ".join(
                sorted(
                    {
                        t.get("type", "string")
                        for t in non_null
                        if t.get("type")
                    }
                )
            ) or "string"

    if typ is None:
        typ = "string"

    out: dict[str, Any] = {
        "type": typ,
        "description": description,
    }
    if enum is not None:
        out["enum"] = list(enum)
    return out


def convert_function_to_tool(func: Callable[..., Any]) -> Tool:
    """Like ollama._utils.convert_function_to_tool, but keeps ``enum``."""
    doc = inspect.getdoc(func)
    parsed = _parse_docstring(doc)
    doc_hash = str(hash(doc)) if doc else ""

    sig = inspect.signature(func)
    try:
        resolved = get_type_hints(func)
    except Exception:
        resolved = {}
    annotations = {}
    # Hide *args/**kwargs from the model schema so undated tools can
    # swallow misaimed dated fields without advertising them.
    kept: list[inspect.Parameter] = []
    for name, param in sig.parameters.items():
        if param.kind in (
            inspect.Parameter.VAR_KEYWORD,
            inspect.Parameter.VAR_POSITIONAL,
        ):
            continue
        kept.append(param)
        if name in resolved:
            annotations[name] = resolved[name]
        elif param.annotation != inspect._empty:
            annotations[name] = param.annotation
        else:
            annotations[name] = str
    clean_sig = sig.replace(parameters=kept)
    model = type(
        func.__name__,
        (pydantic.BaseModel,),
        {
            "__annotations__": annotations,
            "__signature__": clean_sig,
            "__doc__": parsed.get(doc_hash, "") or (doc or ""),
        },
    )
    schema = model.model_json_schema()

    required = list(schema.get("required") or [])
    properties: dict[str, Any] = {}
    for name, raw in (schema.get("properties") or {}).items():
        nullable = False
        if "anyOf" in raw:
            types = {t.get("type") for t in raw["anyOf"]}
            nullable = "null" in types
        if nullable and name in required:
            required.remove(name)

        properties[name] = _property_from_schema(
            raw,
            description=parsed.get(name, "") or "",
        )

    tool = Tool(
        type="function",
        function=Tool.Function(
            name=func.__name__,
            description=(schema.get("description") or "").strip(),
            parameters=Tool.Function.Parameters(
                type="object",
                required=required,
                properties=properties,
            ),
        ),
    )
    return Tool.model_validate(tool)


def tools_for_ollama(
    tools: Mapping[str, Callable[..., Any]],
) -> list[Tool]:
    """Build Ollama Tool list from name→callable map (execution stays separate)."""
    return [convert_function_to_tool(fn) for fn in tools.values()]
