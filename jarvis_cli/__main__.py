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


def cmd_capabilities_show(args: argparse.Namespace) -> int:
    _apply_cli_profile(args.profile)
    from jarvis_cli.setup.capabilities import capabilities_as_dict

    print(json.dumps(capabilities_as_dict(), indent=2))
    return 0


def cmd_setup_progress(args: argparse.Namespace) -> int:
    _apply_cli_profile(args.profile)
    from jarvis_cli.setup.progress import setup_progress

    print(json.dumps(setup_progress(args.mode)))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    _apply_cli_profile(args.profile)
    from jarvis_cli.setup.doctor import run_doctor

    return run_doctor(check_model=args.check_model)


def cmd_setup(args: argparse.Namespace) -> int:
    from jarvis_cli.setup import events

    if args.events:
        events.enable_events(True)

    action = args.setup_action
    if action == "model":
        _apply_cli_profile(args.profile)
        from jarvis_cli.setup.model import configure_model

        return configure_model()

    if action in ("core", "base"):
        from jarvis_cli.setup.deps import SetupError, install_core_deps

        try:
            install_core_deps()
        except SetupError as exc:
            events.phase_failed(exc.phase or "core_deps", exc.message)
            events.done(False, exc.message)
            if not events.events_enabled():
                print(exc.message, file=sys.stderr)
            return 1
        events.done(True, "Core environment ready")
        return 0

    if action == "chat":
        _apply_cli_profile(args.profile)
        from jarvis_cli.setup.chat import ChatSetup

        return ChatSetup().run()

    if action == "voice":
        _apply_cli_profile(args.profile)
        from jarvis_cli.setup.voice import VoiceSetup

        install: bool | None = None
        if args.force_install:
            install = True
        if args.enroll_only:
            install = False
        enroll = not args.install_only
        return VoiceSetup().run(install=install, enroll=enroll)

    if action == "has-valid":
        _apply_cli_profile(args.profile)
        from jarvis_cli.setup.capabilities import has_valid_initial_config

        return 0 if has_valid_initial_config() else 1

    print(f"unknown setup action: {action}", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarvis_cli",
        description="Jarvis profile / setup helpers (product TUI is Go: bin/jarvis)",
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

    caps = sub.add_parser("capabilities", help="Inspect capability state")
    caps_sub = caps.add_subparsers(dest="caps_action", required=True)
    caps_show = caps_sub.add_parser("show", help="Print capabilities JSON")
    caps_show.add_argument("--profile", default=None)
    caps_show.set_defaults(func=cmd_capabilities_show)

    progress = sub.add_parser("setup-progress", help="Read or write first-run progress")
    progress.add_argument("--profile", default=None)
    progress.add_argument("--mode", choices=("chat", "voice", "voice+chat", "complete"))
    progress.set_defaults(func=cmd_setup_progress)

    doctor = sub.add_parser("doctor", help="Diagnose the active profile")
    doctor.add_argument("--profile", default=None)
    doctor.add_argument("--check-model", action="store_true", help="Send a synthetic test message")
    doctor.set_defaults(func=cmd_doctor)

    setup = sub.add_parser("setup", help="Run composable setup phases")
    setup.add_argument(
        "setup_action",
        choices=("core", "base", "chat", "voice", "model", "has-valid"),
        help="core (alias: base) | chat | voice | model | has-valid",
    )
    setup.add_argument("--profile", default=None)
    setup.add_argument(
        "--force-install",
        action="store_true",
        help="(voice) reinstall voice deps even if marker exists",
    )
    setup.add_argument(
        "--install-only",
        action="store_true",
        help="(voice) install deps without enrollment",
    )
    setup.add_argument(
        "--enroll-only",
        action="store_true",
        help="(voice) skip dep install; run enrollment only",
    )
    setup.add_argument(
        "--events",
        action="store_true",
        help="Emit NDJSON events on stdout for bin/jarvis (no human UI)",
    )
    setup.set_defaults(func=cmd_setup)

    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_repo_on_path()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
