"""Extractor JSON parsing — no Ollama."""

from agents.store_extractor import parse_store_plan
from agents.store_narrator import narrator_invented_titles


def test_parse_except_keep_from_json():
    plan = parse_store_plan(
        '{"intent": "delete_reminders_except", "keep_title": "Talk to Claude"}',
        user_text="Remove every of these except Talk to Claude",
    )
    assert plan.intent == "delete_reminders_except"
    assert plan.keep_title == "Talk to Claude"
    assert plan.is_store


def test_create_intents_never_run_a_store_action():
    """The extractor may name creates explicitly; the host maps them to
    general so "create a task to …" reaches the coordinator's propose."""
    for intent in ("create", "create_task", "add_reminder", "remember"):
        plan = parse_store_plan(
            f'{{"intent": "{intent}"}}',
            user_text="create a task to hang out with Thomy tomorrow night",
        )
        assert plan.intent == "general", intent
        assert not plan.is_store


def test_parse_garbage_is_general():
    plan = parse_store_plan("not json", user_text="hello")
    assert plan.intent == "general"
    assert not plan.is_store


def test_host_upgrades_delete_all_when_utterance_has_except():
    plan = parse_store_plan(
        '{"intent": "delete_reminders"}',
        user_text="Remove every of these except Talk to Claude",
    )
    assert plan.intent == "delete_reminders_except"
    assert plan.keep_title == "Talk to Claude"


def test_host_keep_overrides_invented_json_title():
    plan = parse_store_plan(
        '{"intent": "delete_reminders_except", "keep_title": "Buy gifts"}',
        user_text="Remove every of these except Talk to Claude",
    )
    assert plan.keep_title == "Talk to Claude"


def test_except_without_keep_title_falls_through():
    plan = parse_store_plan(
        '{"intent": "delete_reminders_except", "keep_title": null}',
        user_text="delete some reminders",
    )
    assert plan.intent == "general"


def test_list_reminders_intent():
    plan = parse_store_plan(
        '{"intent": "list_reminders"}',
        user_text="Show my reminders",
    )
    assert plan.is_store
    assert plan.intent == "list_reminders"


def test_narrator_flags_quoted_invented_title():
    result = {
        "deleted_titles": ["Go to class"],
        "remaining_reminders": [{"title": "Talk to Claude"}],
        "cancelled_jobs": [{"title": "Go to class"}],
        "remaining": [{"title": "Talk to Claude"}],
    }
    assert narrator_invented_titles(
        'I removed "Go to class" and "Buy gifts".',
        result,
    )
    assert not narrator_invented_titles(
        'I removed "Go to class". "Talk to Claude" is still pending.',
        result,
    )
