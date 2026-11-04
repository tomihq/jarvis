#!/usr/bin/env python3
"""Map changed paths → test domains and optionally run pytest.

Usage:
  python scripts/test_domains.py list          # print domains for git diff
  python scripts/test_domains.py run           # pytest those domains
  python scripts/test_domains.py run memory    # pytest one or more domains
  python scripts/test_domains.py all           # pytest entire tests/ tree
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DOMAINS = (
    "memory",
    "health",
    "tasks",
    "computer",
    "agents",
    "session",
    "integrations",
    "system",
    "audio",
    "profiles",
    "stress",
)

# Core domains for cross-cutting agent / entrypoint changes (not computer/stress).
CROSS_CUTTING_DOMAINS = ("agents", "tasks", "session", "memory")

# First matching rule wins for a path. Order: more specific before broad prefixes.
_PATH_RULES: list[tuple[str, tuple[str, ...]]] = [
    # Explicit test domain folders
    *[(f"tests/{d}/", (d,)) for d in DOMAINS],
    *[(f"tests/{d}", (d,)) for d in DOMAINS],
    # Memory
    ("state/long_term_memory.py", ("memory",)),
    ("state/session_memory.py", ("memory", "session")),
    ("state/turn_gate.py", ("session", "audio")),
    ("state/barge_config.py", ("session", "audio")),
    ("state/session_history.py", ("memory",)),
    ("state/understanding_policy.py", ("memory",)),
    ("state/understanding.py", ("memory", "agents", "health")),
    ("state/episode_index.py", ("memory",)),
    ("state/models.py", ("memory", "tasks")),
    ("tools/memory_tools.py", ("memory",)),
    ("tools/session_search_tools.py", ("memory",)),
    # Tasks / scheduling
    ("scheduling/", ("tasks",)),
    ("state/task_store.py", ("tasks",)),
    ("state/task_reminder_use_cases.py", ("tasks",)),
    ("state/delayed_job_store.py", ("tasks",)),
    ("state/delivery_ledger.py", ("tasks",)),
    ("state/pending_confirm_store.py", ("tasks",)),
    ("state/action_coordinator.py", ("tasks",)),
    ("state/due_utterance_policy.py", ("tasks",)),
    ("state/confirm_args.py", ("tasks",)),
    ("state/confirmation.py", ("tasks", "agents")),
    ("state/confirm_resolution.py", ("tasks", "agents")),
    ("state/store_intent_policy.py", ("tasks",)),
    ("state/store_ops.py", ("tasks", "memory")),
    ("state/jarvis_state.py", ("tasks", "memory", "session")),
    ("tools/task_tools.py", ("tasks",)),
    ("tools/reminder_tools.py", ("tasks",)),
    ("tools/datetime_convert.py", ("tasks",)),
    # Computer
    ("computer/", ("computer",)),
    ("agents/screen_safety.py", ("computer",)),
    # Agents / prompts (screen_safety already matched)
    ("agents/", CROSS_CUTTING_DOMAINS),
    ("prompts/", ("agents",)),
    ("tools/web_search.py", ("agents",)),
    ("tools/web_fetch.py", ("agents",)),
    ("tools/specialist_tools.py", ("agents",)),
    ("agents/specialist.py", ("agents",)),
    ("agents/research_graph.py", ("agents",)),
    ("agents/http_chat.py", ("agents",)),
    ("prompts/tools/research.txt", ("agents",)),
    ("prompts/tools/specialists.txt", ("agents",)),
    ("tools/plan_tools.py", ("agents",)),
    ("state/plan_store.py", ("agents",)),
    # Session
    ("features/session/", ("session",)),
    ("features/ui/", ("session",)),
    ("scripts/wait_core.py", ("session",)),
    # Integrations
    ("tools/browser.py", ("system", "agents")),
    ("tools/spotify.py", ("integrations",)),
    ("tools/tv.py", ("integrations",)),
    ("tools/scene.py", ("integrations",)),
    # System
    ("system/", ("system",)),
    # Audio
    ("features/audio/", ("audio",)),
    ("features/plain_text.py", ("audio",)),
    # Profiles / config
    ("jarvis_profile.py", ("profiles",)),
    ("jarvis_cli/", ("profiles",)),
    ("config.py", ("profiles", "agents")),
    # Cross-cutting entrypoints / registry
    ("jarvis.py", CROSS_CUTTING_DOMAINS),
    ("tools/registry.py", CROSS_CUTTING_DOMAINS),
    ("commands.py", CROSS_CUTTING_DOMAINS),
    ("utils.py", CROSS_CUTTING_DOMAINS),
    # Test infra itself
    ("tests/conftest.py", CROSS_CUTTING_DOMAINS),
    ("pytest.ini", CROSS_CUTTING_DOMAINS),
    ("scripts/test_domains.py", ()),
]


def _normalize(path: str) -> str:
    path = path.replace("\\", "/").lstrip("./")
    if path.startswith(str(REPO_ROOT)):
        path = path[len(str(REPO_ROOT)) :].lstrip("/")
    return path


def domains_for_path(path: str) -> set[str]:
    path = _normalize(path)
    if path.startswith("scripts/manual/"):
        return set()
    for prefix, domains in _PATH_RULES:
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return set(domains)
    if path.startswith("tests/") and path.endswith(".py"):
        # Unknown test file at tests root — skip
        return set()
    return set()


def changed_paths() -> list[str]:
    """Working tree + index + commits ahead of main/master (if any)."""
    paths: set[str] = set()

    def _run(*args: str) -> list[str]:
        try:
            out = subprocess.check_output(
                args,
                cwd=REPO_ROOT,
                text=True,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.CalledProcessError:
            return []
        return [line.strip() for line in out.splitlines() if line.strip()]

    paths.update(_run("git", "diff", "--name-only"))
    paths.update(_run("git", "diff", "--name-only", "--cached"))
    paths.update(_run("git", "ls-files", "--others", "--exclude-standard"))

    for base in ("main", "master", "origin/main", "origin/master"):
        try:
            subprocess.check_output(
                ["git", "rev-parse", "--verify", base],
                cwd=REPO_ROOT,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.CalledProcessError:
            continue
        paths.update(_run("git", "diff", "--name-only", f"{base}...HEAD"))
        break

    return sorted(paths)


def resolve_domains(paths: list[str] | None = None) -> list[str]:
    if paths is None:
        paths = changed_paths()
    found: set[str] = set()
    for p in paths:
        found |= domains_for_path(p)
    return [d for d in DOMAINS if d in found]


def pytest_cmd(domains: list[str] | None = None) -> list[str]:
    python = REPO_ROOT / ".venv" / "bin" / "python"
    exe = str(python) if python.is_file() else sys.executable
    if domains is None:
        return [exe, "-m", "pytest", "tests/"]
    targets = [f"tests/{d}/" for d in domains]
    return [exe, "-m", "pytest", *targets]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("list", "run", "all"),
        help="list domains, run changed/named domains, or run all tests",
    )
    parser.add_argument(
        "domains",
        nargs="*",
        help="optional domain names (for run); default = from git diff",
    )
    args = parser.parse_args(argv)

    if args.action == "all":
        cmd = pytest_cmd(None)
        print("→", " ".join(cmd), flush=True)
        return subprocess.call(cmd, cwd=REPO_ROOT)

    if args.domains:
        unknown = [d for d in args.domains if d not in DOMAINS]
        if unknown:
            print(f"Unknown domain(s): {', '.join(unknown)}", file=sys.stderr)
            print(f"Known: {', '.join(DOMAINS)}", file=sys.stderr)
            return 2
        domains = [d for d in DOMAINS if d in set(args.domains)]
    else:
        domains = resolve_domains()

    if args.action == "list":
        if not domains:
            print("(no domains matched)")
            return 0
        print(" ".join(domains))
        return 0

    # run
    if not domains:
        print("No test domains matched changed paths; nothing to run.")
        print("Use: make test-<domain>  or  make test-all")
        return 0

    cmd = pytest_cmd(domains)
    print(f"→ domains: {' '.join(domains)}", flush=True)
    print("→", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=REPO_ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
