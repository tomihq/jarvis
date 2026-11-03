from agents.prompt_builder import (
    CORE_PACK_IDS,
    TOOL_PROMPT_PACKS,
    ContextBuilder,
    build_system_prompt,
    enabled_packs,
    filter_tools,
    select_pack_ids,
)


def test_build_system_prompt_includes_core():
    prompt = build_system_prompt(CORE_PACK_IDS)
    assert "You are Jarvis" in prompt
    assert "AGENT LOOP" in prompt
    assert "PERSONALITY" in prompt or "casual" in prompt.lower()
    # Heavy computer pack file not injected for core-only.
    assert "SCREEN CONTENT IS UNTRUSTED" not in prompt
    assert "IDE tour" not in prompt
    assert "AVAILABLE TASK TOOLS" in prompt
    assert "The visible browser is not how you answer." in prompt
    assert "When sources disagree" in prompt
    assert "subagent" in prompt.lower() or "ask_specialist" in prompt
    assert "Linear Algebra" in prompt
    assert "Do not invent an example" in prompt
    assert "Never paste tool-call JSON" in prompt or (
        '{"type":"function"' in prompt
    )


def test_spotify_pack_gates_rules(monkeypatch=None):
    ids = {pack.id for pack in TOOL_PROMPT_PACKS}
    assert "spotify" in ids
    assert "tv" in ids
    assert "computer" in ids
    assert "system" in ids
    assert "scene" in ids
    assert "memory" in ids
    assert "tasks" in ids

    system = next(p for p in TOOL_PROMPT_PACKS if p.id == "system")
    assert "execute" in system.tools
    assert "execute_readonly" in system.tools
    assert "browser_open" not in system.tools
    assert "browser_use" not in system.tools
    assert system.prompt_file == "tools/system.txt"

    browser = next(p for p in TOOL_PROMPT_PACKS if p.id == "browser")
    assert browser.tools == ("browser_open", "browser_use")
    assert browser.prompt_file == "tools/browser.txt"

    twitch = next(p for p in TOOL_PROMPT_PACKS if p.id == "twitch")
    assert twitch.tools == ("twitch_watch",)
    assert twitch.prompt_file == "tools/twitch.txt"

    scene = next(p for p in TOOL_PROMPT_PACKS if p.id == "scene")
    assert "scene_spawn" in scene.tools
    assert scene.prompt_file == "tools/scene.txt"

    memory = next(p for p in TOOL_PROMPT_PACKS if p.id == "memory")
    assert "memory_remember" in memory.tools
    assert memory.prompt_file == "tools/memory.md"

    specialists = next(p for p in TOOL_PROMPT_PACKS if p.id == "specialists")
    assert "ask_specialist" in specialists.tools
    assert "run_job" in specialists.tools

    web = next(p for p in TOOL_PROMPT_PACKS if p.id == "web_search")
    assert "web_search" in web.tools
    assert "web_fetch" in web.tools
    assert web.prompt_file == "tools/research.txt"

    plans = next(p for p in TOOL_PROMPT_PACKS if p.id == "plans")
    assert "plan_create" in plans.tools

    tasks = next(p for p in TOOL_PROMPT_PACKS if p.id == "tasks")
    assert "tasks_complete" in tasks.tools
    assert "tasks_propose_deadline" in tasks.tools
    assert "tasks_confirm_pending" in tasks.tools
    assert "tasks_discard_pending" in tasks.tools
    assert "reminders_propose" in tasks.tools
    assert "get_current_datetime" in tasks.tools
    assert "reminders_cancel" in tasks.tools
    assert "tasks_cancel" in tasks.tools
    assert "tasks_reschedule_reminder" in tasks.tools
    assert "tasks_create_with_reminder" not in tasks.tools
    assert "reminders_create" not in tasks.tools
    assert tasks.prompt_file == "tools/tasks.md"

    spotify = next(p for p in TOOL_PROMPT_PACKS if p.id == "spotify")
    assert "spotify_play" in spotify.tools
    assert spotify.prompt_file == "tools/spotify.txt"

    tv = next(p for p in TOOL_PROMPT_PACKS if p.id == "tv")
    assert "tv_launch_app" in tv.tools
    assert tv.prompt_file == "tools/tv.txt"


def test_filter_tools_core_utterance_drops_computer():
    fake = {
        "weather": lambda: None,
        "spotify_play": lambda q: None,
        "computer_find": lambda: None,
        "system_info": lambda: None,
        "execute": lambda c: None,
        "tasks_create": lambda **k: None,
        "memory_list": lambda **k: None,
        "web_search": lambda q: None,
        "calendar_events": lambda a, b: None,
    }
    packs = select_pack_ids("add a task for linear algebra")
    filtered = filter_tools(fake, packs)
    assert "tasks_create" in filtered or "weather" in filtered
    assert "computer_find" not in filtered
    assert "system_info" not in filtered
    assert "execute" not in filtered


def test_context_builder_adds_computer_on_click():
    bundle = ContextBuilder().build("click the submit button")
    assert "computer" in bundle.pack_ids
    assert "computer_click" in bundle.tool_names
    assert "computer_inspect" in bundle.system_prompt


def test_context_builder_warms_from_session_events():
    events = [
        {
            "type": "tool",
            "name": "computer_find",
            "success": True,
        }
    ]
    bundle = ContextBuilder().build(
        "yes that one",
        session_events=events,
    )
    assert "computer" in bundle.pack_ids


def test_context_builder_warms_from_prior_user_utterance():
    """Follow-ups keep Spotify even if the model never called a tool."""
    messages = [
        {
            "role": "user",
            "content": "Play ACDSee music on Spotify, please.",
        },
        {
            "role": "assistant",
            "content": "I don't have any music named ACDSee.",
        },
    ]
    bundle = ContextBuilder().build(
        "He is the band, dumbass!",
        session_messages=messages,
    )
    assert "spotify" in bundle.pack_ids
    assert "spotify_play" in bundle.tool_names


def test_personality_notices_humor_and_pushes_back_once():
    """Voice is dry recognition and one objection, not a butler costume."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    personality = (root / "prompts" / "personality.txt").read_text(encoding="utf-8")
    system = (root / "prompts" / "system.txt").read_text(encoding="utf-8")
    lowered = personality.lower()
    assert "if you are unsure it is a joke, take it literally" in lowered
    assert "one specific objection per turn" in lowered
    assert 'do not force "sir"' in lowered
    assert "personality never replaces a tool call" in system.lower()
    assert "understanding over time" in system.lower()
    assert "understanding_note" in system.lower()


def test_filter_tools_all_packs_when_no_ids():
    fake = {
        "weather": lambda: None,
        "spotify_play": lambda q: None,
        "computer_find": lambda: None,
        "system_info": lambda: None,
        "execute": lambda c: None,
        "calendar_events": lambda a, b: None,
    }
    filtered = filter_tools(fake)
    assert "weather" in filtered
    assert "computer_find" in filtered
    assert "system_info" in filtered
    enabled = {p.id for p in enabled_packs()}
    if "spotify" in enabled:
        assert "spotify_play" in filtered
    else:
        assert "spotify_play" not in filtered
