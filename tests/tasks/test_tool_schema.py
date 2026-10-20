"""Ollama tool schemas preserve due_type enum and OMIT descriptions."""

from agents.tool_schema import convert_function_to_tool
from ollama._utils import convert_function_to_tool as ollama_stock_convert
from tools import reminder_tools, task_tools


def test_propose_schema_has_due_type_enum():
    tool = convert_function_to_tool(task_tools.tasks_propose_deadline)
    props = tool.function.parameters.properties
    assert props["due_type"].enum == ["absolute", "relative"]
    assert props["relative_unit"].enum == [
        "seconds",
        "minutes",
        "hours",
        "days",
        "weeks",
        "months",
        "years",
    ]
    assert "title" in (tool.function.parameters.required or [])
    assert "due_type" in (tool.function.parameters.required or [])
    assert "relative_amount" not in (tool.function.parameters.required or [])
    assert "local_datetime" not in (tool.function.parameters.required or [])


def test_propose_schema_omit_language_in_descriptions():
    tool = convert_function_to_tool(task_tools.tasks_propose_deadline)
    props = tool.function.parameters.properties
    assert "OMIT" in (props["relative_amount"].description or "")
    assert "Do NOT send 0" in (props["relative_amount"].description or "")
    assert "OMIT" in (props["relative_unit"].description or "")
    assert "placeholder" in (props["relative_unit"].description or "").lower()
    assert "OMIT" in (props["local_datetime"].description or "")
    desc = tool.function.description or ""
    assert "Optional does NOT mean" in desc
    assert "ABSOLUTE" in desc
    assert "RELATIVE" in desc


def test_reminders_propose_schema_has_enum():
    tool = convert_function_to_tool(reminder_tools.reminders_propose)
    props = tool.function.parameters.properties
    assert props["due_type"].enum == ["absolute", "relative"]
    assert "OMIT" in (props["relative_amount"].description or "")


def test_revise_schema_due_type_enum_when_present():
    tool = convert_function_to_tool(task_tools.tasks_revise_pending)
    props = tool.function.parameters.properties
    assert props["due_type"].enum == ["absolute", "relative"]
    assert (tool.function.parameters.required or []) == []


def test_tasks_create_schema_hides_due_type():
    """due_type is swallowed as **kwargs, not advertised on the undated tool."""
    tool = convert_function_to_tool(task_tools.tasks_create)
    props = tool.function.parameters.properties
    assert "due_type" not in props
    assert "kwargs" not in props
    assert "local_datetime" not in props


def test_stock_ollama_convert_drops_enum_regression():
    """Document why we use agents.tool_schema instead of stock ollama."""
    from typing import Literal

    def sample(due_type: Literal["absolute", "relative"]) -> None:
        """Sample.
        Args:
            due_type: absolute or relative.
        """

    stock = ollama_stock_convert(sample)
    assert stock.function.parameters.properties["due_type"].enum is None
    ours = convert_function_to_tool(sample)
    assert ours.function.parameters.properties["due_type"].enum == [
        "absolute",
        "relative",
    ]
