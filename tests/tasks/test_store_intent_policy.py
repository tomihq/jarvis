"""Host overlay: tasks vs reminders, except-today vs except-title."""

from agents.store_extractor import parse_store_plan
from state.store_intent_policy import (
    except_keep_is_today,
    looks_like_list_followup,
    overlay_delete_plan,
    overlay_list_plan,
    store_domain_from_utterance,
)


def test_domain_from_utterance():
    assert store_domain_from_utterance("Remove ALL the TASKS") == "tasks"
    assert store_domain_from_utterance("borrá las tareas") == "tasks"
    assert store_domain_from_utterance("cancel all my reminders") == "reminders"
    assert store_domain_from_utterance("Remove every of these except Talk to Claude") is None


def test_except_today_is_not_a_title():
    text = "Remove ALL the TASKS except the TODAY TASKS."
    assert except_keep_is_today(text)
    overlay = overlay_delete_plan(
        intent="delete_reminders_except",
        keep_title="the TODAY TASKS",
        user_text=text,
    )
    assert overlay.intent == "delete_tasks_except"
    assert overlay.keep_today is True
    assert overlay.keep_title is None


def test_remove_all_tasks_is_not_delete_reminders():
    overlay = overlay_delete_plan(
        intent="delete_reminders",
        keep_title=None,
        user_text="Remove all teh tasks",
    )
    assert overlay.intent == "delete_tasks"
    assert overlay.keep_today is False


def test_except_named_reminder_stays_on_reminders():
    overlay = overlay_delete_plan(
        intent="delete_reminders",
        keep_title="Buy gifts",
        user_text="Remove every of these except Talk to Claude",
    )
    assert overlay.intent == "delete_reminders_except"
    assert overlay.keep_title == "Talk to Claude"


def test_parse_plan_tasks_except_today():
    plan = parse_store_plan(
        '{"intent": "delete_reminders_except", "keep_title": "the TODAY TASKS"}',
        user_text="Remove ALL the TASKS except the TODAY TASKS.",
    )
    assert plan.intent == "delete_tasks_except"
    assert plan.keep_today is True
    assert plan.keep_title is None


def test_list_those_is_a_followup():
    for text in (
        "List those",
        "list them",
        "Show them.",
        "What are they?",
        "list those tasks",
        "mostramelas",
        "cuáles son",
    ):
        assert looks_like_list_followup(text), text
    for text in (
        "List those today",
        "show my pending tasks",
        "What I've to do today?",
        "tell me a joke",
        "list my reminders",
    ):
        assert not looks_like_list_followup(text), text


def test_list_those_inherits_lifetime_not_today():
    overlay = overlay_list_plan(
        intent="list_tasks",
        local_date="2026-10-14",
        user_text="List those",
        last_intent="list_tasks",
        last_local_date=None,
    )
    assert overlay.inherited is True
    assert overlay.intent == "list_tasks"
    assert overlay.local_date is None


def test_list_those_after_today_keeps_the_day():
    overlay = overlay_list_plan(
        intent="list_tasks",
        local_date=None,
        user_text="List those",
        last_intent="list_tasks",
        last_local_date="2026-10-14",
    )
    assert overlay.inherited is True
    assert overlay.local_date == "2026-10-14"


def test_list_those_without_prior_list_does_not_invent_scope():
    overlay = overlay_list_plan(
        intent="list_tasks",
        local_date="2026-10-14",
        user_text="List those",
        last_intent=None,
        last_local_date=None,
    )
    assert overlay.inherited is False
    assert overlay.local_date == "2026-10-14"
