"""CLI entry: ``python -m jarvis_cli …``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _ensure_repo_on_path() -> None:
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


def _apply_cli_profile(profile: str | None) -> None:
    if profile:
        os.environ["JARVIS_PROFILE"] = profile
    from config import apply_profile

    apply_profile(profile)


def cmd_onboard(args: argparse.Namespace) -> int:
    _apply_cli_profile(args.profile)
    from config import CONFIG_PATH, PERSONALITY_PATH, default_config, ensure_dirs

    if not args.non_interactive:
        print(
            "Interactive onboard is not implemented yet. "
            "Use --non-interactive with --name --city --timezone.",
            file=sys.stderr,
        )
        return 2

    if not args.name or not args.city or not args.timezone:
        print(
            "onboard --non-interactive requires --name, --city, and --timezone",
            file=sys.stderr,
        )
        return 2

    ensure_dirs()
    cfg = default_config()
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass

    cfg["user_name"] = args.name.strip()
    cfg["home_city"] = args.city.strip()
    cfg["calendar_timezone"] = args.timezone.strip()
    if args.country:
        cfg["home_country"] = args.country.strip()
    if "models" not in cfg:
        from config import default_models_config

        cfg["models"] = default_models_config()

    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    # ensure_dirs already seeds personality.md from bundled prompts/personality.txt
    print(f"Onboarded profile {os.environ.get('JARVIS_PROFILE', 'default')}")
    print(f"  user_name={cfg['user_name']}")
    print(f"  config={CONFIG_PATH}")
    print(f"  personality={PERSONALITY_PATH}")
    return 0


def cmd_print_config(args: argparse.Namespace) -> int:
    _apply_cli_profile(args.profile)
    from config import (
        CONFIG_PATH,
        DATA_DIR,
        DEFAULT_USER_NAME,
        MEMORY_DIR,
        PERSONALITY_PATH,
        PROFILE_ID,
        TASKS_DIR,
        VOICE_DIR,
        default_config,
        default_models_config,
        ensure_dirs,
    )

    ensure_dirs()
    cfg = default_config()
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    if not (cfg.get("user_name") or "").strip():
        cfg["user_name"] = DEFAULT_USER_NAME
    models = cfg.get("models") or default_models_config()

    out = {
        "profile": PROFILE_ID,
        "user_name": cfg.get("user_name"),
        "home_city": cfg.get("home_city"),
        "calendar_timezone": cfg.get("calendar_timezone"),
        "paths": {
            "DATA_DIR": str(DATA_DIR),
            "CONFIG_PATH": str(CONFIG_PATH),
            "VOICE_DIR": str(VOICE_DIR),
            "MEMORY_DIR": str(MEMORY_DIR),
            "TASKS_DIR": str(TASKS_DIR),
            "PERSONALITY_PATH": str(PERSONALITY_PATH),
        },
        "models": models,
    }
    print(json.dumps(out, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarvis_cli",
        description="Jarvis profile / onboard helpers (chat TUI is Go: make chat)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    onboard = sub.add_parser(
        "onboard", help="Write profile config + seed personality"
    )
    onboard.add_argument(
        "--profile",
        default=None,
        help="Profile id (default: JARVIS_PROFILE or 'default')",
    )
    onboard.add_argument("--non-interactive", action="store_true")
    onboard.add_argument("--name", default=None, help="Owner display name")
    onboard.add_argument("--city", default=None)
    onboard.add_argument("--timezone", default=None)
    onboard.add_argument("--country", default=None)
    onboard.set_defaults(func=cmd_onboard)

    pc = sub.add_parser("print-config", help="Print user_name, paths, models")
    pc.add_argument(
        "--profile",
        default=None,
        help="Profile id (default: JARVIS_PROFILE or 'default')",
    )
    pc.set_defaults(func=cmd_print_config)

    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_repo_on_path()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
