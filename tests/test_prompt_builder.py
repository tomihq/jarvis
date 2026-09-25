from agents.prompt_builder import (
    TOOL_PROMPT_PACKS,
    build_system_prompt,
    enabled_packs,
    filter_tools,
)


def test_build_system_prompt_includes_core():
    prompt = build_system_prompt()
    assert "You are Jarvis" in prompt
    assert "AGENT LOOP" in prompt
    assert "PERSONALITY" in prompt or "casual" in prompt.lower()


def test_spotify_pack_gates_rules(monkeypatch=None):
    # Packs declare their own enable hooks; just sanity-check structure.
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
    assert system.prompt_file == "tools/system.txt"

    scene = next(p for p in TOOL_PROMPT_PACKS if p.id == "scene")
    assert "scene_spawn" in scene.tools
    assert scene.prompt_file == "tools/scene.txt"

    memory = next(p for p in TOOL_PROMPT_PACKS if p.id == "memory")
    assert "memory_remember" in memory.tools
    assert memory.prompt_file == "tools/memory.txt"

    tasks = next(p for p in TOOL_PROMPT_PACKS if p.id == "tasks")
    assert "tasks_complete" in tasks.tools
    assert "current_time" in tasks.tools
    assert tasks.prompt_file == "tools/tasks.txt"

    spotify = next(p for p in TOOL_PROMPT_PACKS if p.id == "spotify")
    assert "spotify_play" in spotify.tools
    assert spotify.prompt_file == "tools/spotify.txt"

    tv = next(p for p in TOOL_PROMPT_PACKS if p.id == "tv")
    assert "tv_launch_app" in tv.tools
    assert tv.prompt_file == "tools/tv.txt"


def test_filter_tools_respects_enabled_packs():
    fake = {
        "weather": lambda: None,
        "spotify_play": lambda q: None,
        "computer_find": lambda: None,
        "system_info": lambda: None,
        "execute": lambda c: None,
        "calendar_events": lambda a, b: None,
    }
    filtered = filter_tools(fake)
    # Always-on packs should keep weather + computer + system.
    assert "weather" in filtered
    assert "computer_find" in filtered
    assert "system_info" in filtered
    assert "execute" in filtered
    # Spotify / calendar only if configured on this machine.
    enabled = {p.id for p in enabled_packs()}
    if "spotify" in enabled:
        assert "spotify_play" in filtered
    else:
        assert "spotify_play" not in filtered
