#!/usr/bin/env python3
"""Poll GET /api/ready until the Jarvis core signals startup is finished.

Exit 0 when ready. Exit 1 on timeout or if the process died (optional PID).

Usage:
  python scripts/wait_core.py
  python scripts/wait_core.py --url http://127.0.0.1:8765/api/ready --timeout 120
  python scripts/wait_core.py --pidfile .jarvis.pid
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request


DEFAULT_URL = "http://127.0.0.1:8765/api/ready"
DEFAULT_TIMEOUT = 120.0
POLL_INTERVAL = 0.25


def _pid_alive(pidfile: str | None) -> bool:
    if not pidfile:
        return True
    try:
        with open(pidfile, encoding="utf-8") as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def wait_until_ready(
    url: str = DEFAULT_URL,
    timeout: float = DEFAULT_TIMEOUT,
    pidfile: str | None = None,
    profile: str | None = None,
) -> bool:
    deadline = time.monotonic() + timeout
    last_stage = ""
    while time.monotonic() < deadline:
        if not _pid_alive(pidfile):
            print("✗ Jarvis process died before becoming ready.", file=sys.stderr)
            return False
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    if profile is not None and _response_payload(resp).get("profile") != profile:
                        print(
                            f"✗ The running Jarvis does not match profile {profile}. "
                            "Stop it with make stop, then start this profile.",
                            file=sys.stderr,
                        )
                        return False
                    return True
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code == 503:
                    stage = _response_payload(exc).get("stage")
                    if isinstance(stage, str) and stage != last_stage:
                        print(f"  {stage}…", flush=True)
                        last_stage = stage
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(POLL_INTERVAL)
    print(
        f"✗ Jarvis did not finish starting within {timeout:.0f}s. "
        "Run ./bin/jarvis doctor and make logs.",
        file=sys.stderr,
    )
    return False


def _response_payload(response) -> dict:
    try:
        payload = json.load(response)
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="Seconds to wait (default: %(default)s)",
    )
    parser.add_argument(
        "--pidfile",
        default=None,
        help="If set, abort early when this PID is no longer alive",
    )
    parser.add_argument("--profile", default=None, help="Expected runtime profile")
    args = parser.parse_args(argv)
    return 0 if wait_until_ready(args.url, args.timeout, args.pidfile, args.profile) else 1


if __name__ == "__main__":
    raise SystemExit(main())
