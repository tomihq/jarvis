"""X11 helpers to present a launched app on the primary monitor."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

_PROC = Path("/proc")

_GENERIC_HINTS = frozenset(
    {
        "app",
        "application",
        "bin",
        "browser",
        "client",
        "com",
        "desktop",
        "flatpak",
        "gnome",
        "linux",
        "open",
        "org",
        "run",
        "snap",
        "usr",
    }
)


@dataclass(frozen=True)
class MonitorGeom:
    left: int
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class WindowInfo:
    wid: int
    pid: int
    x: int
    y: int
    width: int
    height: int
    wm_class: str


def session_is_x11() -> bool:
    return (os.environ.get("XDG_SESSION_TYPE") or "").lower() == "x11"


def primary_monitor() -> MonitorGeom | None:
    """Return primary monitor geometry via mss (same source as screenshots)."""
    try:
        import mss
    except ImportError:
        return None

    with mss.MSS() as sct:
        monitors = list(sct.monitors)
        if len(monitors) < 2:
            return None
        primary = None
        for mon in monitors[1:]:
            if mon.get("is_primary"):
                primary = mon
                break
        if primary is None:
            primary = monitors[1]
        return MonitorGeom(
            left=int(primary["left"]),
            top=int(primary["top"]),
            width=int(primary["width"]),
            height=int(primary["height"]),
        )


def descendant_pids(root_pid: int, proc_root: Path | None = None) -> set[int]:
    """root_pid plus all descendants via /proc/*/status PPid."""
    root = proc_root or _PROC
    children: dict[int, list[int]] = {}
    try:
        entries = list(root.iterdir())
    except OSError:
        return {root_pid}

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            status = (entry / "status").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        ppid = None
        for line in status.splitlines():
            if line.startswith("PPid:"):
                ppid = int(line.split(":", 1)[1].strip())
                break
        if ppid is None:
            continue
        children.setdefault(ppid, []).append(pid)

    found = {root_pid}
    stack = [root_pid]
    while stack:
        current = stack.pop()
        for child in children.get(current, []):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def launch_hints(argv: list[str]) -> set[str]:
    """Lowercase tokens useful for matching WM_CLASS to a launch argv."""
    hints: set[str] = set()
    for part in argv:
        base = Path(part).name.lower()
        if not base or base in {"flatpak", "run", "snap"}:
            continue
        if base.endswith(".desktop"):
            base = base[: -len(".desktop")]
        hints.add(base)
        for token in base.replace("_", "-").split("-"):
            if len(token) >= 4 and token not in _GENERIC_HINTS:
                hints.add(token)
    return {h for h in hints if h and h not in _GENERIC_HINTS}


def _window_matches_hints(wm_class: str, hints: set[str]) -> bool:
    if not hints or not wm_class:
        return False
    hay = wm_class.lower()
    ranked = sorted(hints, key=lambda h: (("-" in h), len(h)), reverse=True)
    return any(hint in hay for hint in ranked)


def _intersects_monitor(info: WindowInfo, monitor: MonitorGeom) -> bool:
    cx = info.x + info.width // 2
    cy = info.y + info.height // 2
    return (
        monitor.left <= cx < monitor.left + monitor.width
        and monitor.top <= cy < monitor.top + monitor.height
    )


def _pick_window(
    candidates: list[WindowInfo],
    *,
    pids: set[int],
    hints: set[str],
    before_ids: set[int],
) -> WindowInfo | None:
    if not candidates:
        return None

    new_windows = [w for w in candidates if w.wid not in before_ids]

    by_pid_new = [w for w in new_windows if w.pid in pids]
    if by_pid_new:
        pool = by_pid_new
    else:
        by_pid = [w for w in candidates if w.pid in pids]
        if by_pid:
            pool = by_pid
        else:
            # Without a live pid match, only touch brand-new windows.
            by_hint_new = [
                w for w in new_windows if _window_matches_hints(w.wm_class, hints)
            ]
            if not by_hint_new:
                return None
            pool = by_hint_new

    pool.sort(key=lambda w: w.width * w.height, reverse=True)
    return pool[0]


class X11Presenter:
    """Present windows using EWMH over python-xlib."""

    def __init__(self):
        from Xlib import display

        self.d = display.Display()
        self.root = self.d.screen().root
        self.NET_CLIENT_LIST = self.d.intern_atom("_NET_CLIENT_LIST")
        self.NET_WM_PID = self.d.intern_atom("_NET_WM_PID")
        self.NET_ACTIVE_WINDOW = self.d.intern_atom("_NET_ACTIVE_WINDOW")
        self.NET_MOVERESIZE_WINDOW = self.d.intern_atom("_NET_MOVERESIZE_WINDOW")
        self.NET_WM_STATE = self.d.intern_atom("_NET_WM_STATE")
        self.NET_WM_STATE_HIDDEN = self.d.intern_atom("_NET_WM_STATE_HIDDEN")
        self.NET_WM_DESKTOP = self.d.intern_atom("_NET_WM_DESKTOP")
        self.NET_CURRENT_DESKTOP = self.d.intern_atom("_NET_CURRENT_DESKTOP")

    def client_window_ids(self) -> set[int]:
        from Xlib import X

        prop = self.root.get_full_property(self.NET_CLIENT_LIST, X.AnyPropertyType)
        if not prop:
            return set()
        return {int(w) for w in prop.value}

    def list_windows(self) -> list[WindowInfo]:
        out: list[WindowInfo] = []
        for wid in self.client_window_ids():
            info = self._window_info(wid)
            if info is not None:
                out.append(info)
        return out

    def _window_info(self, wid: int) -> WindowInfo | None:
        from Xlib import X

        try:
            w = self.d.create_resource_object("window", wid)
            pid_prop = w.get_full_property(self.NET_WM_PID, X.AnyPropertyType)
            if not pid_prop:
                return None
            pid = int(pid_prop.value[0])
            geom = w.get_geometry()
            abs_geom = self.root.translate_coords(w, 0, 0)
            cls = w.get_wm_class()
            wm_class = " ".join(cls) if cls else ""
            return WindowInfo(
                wid=wid,
                pid=pid,
                x=int(abs_geom.x),
                y=int(abs_geom.y),
                width=int(geom.width),
                height=int(geom.height),
                wm_class=wm_class,
            )
        except Exception:
            return None

    def present(
        self,
        wid: int,
        monitor: MonitorGeom,
        *,
        preserve_size: bool = True,
    ) -> dict:
        """Move onto primary if needed, un-hide, and activate."""
        from Xlib import X
        from Xlib.protocol import event

        info = self._window_info(wid)
        if info is None:
            return {"ok": False, "error": "window_gone", "wid": wid}

        w = self.d.create_resource_object("window", wid)
        moved = False

        if not _intersects_monitor(info, monitor):
            x = monitor.left
            y = monitor.top
            width = info.width if preserve_size else monitor.width
            height = info.height if preserve_size else monitor.height
            width = min(width, monitor.width)
            height = min(height, monitor.height)
            self._moveresize(w, x, y, width, height)
            moved = True

        self._ensure_current_desktop(w)
        self._remove_hidden(w)
        try:
            w.map()
        except Exception:
            pass

        ev = event.ClientMessage(
            window=w,
            client_type=self.NET_ACTIVE_WINDOW,
            data=(32, [2, X.CurrentTime, 0, 0, 0]),
        )
        mask = X.SubstructureRedirectMask | X.SubstructureNotifyMask
        self.root.send_event(ev, event_mask=mask)
        self.d.flush()

        return {
            "ok": True,
            "wid": wid,
            "pid": info.pid,
            "wm_class": info.wm_class,
            "moved_to_primary": moved,
            "monitor": {
                "left": monitor.left,
                "top": monitor.top,
                "width": monitor.width,
                "height": monitor.height,
            },
        }

    def _moveresize(self, w, x: int, y: int, width: int, height: int) -> None:
        from Xlib import X
        from Xlib.protocol import event

        grav_flags = (1 << 8) | (1 << 9) | (1 << 10) | (1 << 11) | 0x200
        ev = event.ClientMessage(
            window=w,
            client_type=self.NET_MOVERESIZE_WINDOW,
            data=(32, [grav_flags, x, y, width, height]),
        )
        mask = X.SubstructureRedirectMask | X.SubstructureNotifyMask
        self.root.send_event(ev, event_mask=mask)
        try:
            w.configure(x=x, y=y, width=width, height=height)
        except Exception:
            pass
        self.d.flush()

    def _remove_hidden(self, w) -> None:
        from Xlib import X
        from Xlib.protocol import event

        ev = event.ClientMessage(
            window=w,
            client_type=self.NET_WM_STATE,
            data=(32, [0, self.NET_WM_STATE_HIDDEN, 0, 1, 0]),
        )
        mask = X.SubstructureRedirectMask | X.SubstructureNotifyMask
        self.root.send_event(ev, event_mask=mask)

    def _ensure_current_desktop(self, w) -> None:
        from Xlib import X
        from Xlib.protocol import event

        cur = self.root.get_full_property(self.NET_CURRENT_DESKTOP, X.AnyPropertyType)
        if not cur:
            return
        desktop = int(cur.value[0])
        ev = event.ClientMessage(
            window=w,
            client_type=self.NET_WM_DESKTOP,
            data=(32, [desktop, 1, 0, 0, 0]),
        )
        mask = X.SubstructureRedirectMask | X.SubstructureNotifyMask
        self.root.send_event(ev, event_mask=mask)


def present_launched_app(
    pid: int,
    argv: list[str],
    *,
    before_ids: set[int] | None = None,
    timeout_sec: float = 4.0,
    poll_sec: float = 0.2,
) -> dict:
    """
    After Popen, wait for a matching window and bring it to the primary monitor.

    Does not force fullscreen — preserves size when moving so the app/WM can
    keep its last saved geometry. Always tries to activate (bring to front).
    """
    if not session_is_x11():
        return {
            "ok": False,
            "skipped": True,
            "reason": "not_x11",
            "session": os.environ.get("XDG_SESSION_TYPE"),
        }

    monitor = primary_monitor()
    if monitor is None:
        return {"ok": False, "skipped": True, "reason": "no_primary_monitor"}

    try:
        presenter = X11Presenter()
    except Exception as exc:
        return {"ok": False, "skipped": True, "reason": f"x11_unavailable: {exc}"}

    before = before_ids if before_ids is not None else set()
    hints = launch_hints(argv)
    deadline = time.monotonic() + timeout_sec
    last_error = "no_window"

    while time.monotonic() < deadline:
        pids = descendant_pids(pid)
        windows = presenter.list_windows()
        chosen = _pick_window(
            windows, pids=pids, hints=hints, before_ids=before
        )
        if chosen is not None:
            result = presenter.present(chosen.wid, monitor, preserve_size=True)
            result["matched_by"] = (
                "pid"
                if chosen.pid in pids
                else ("new_window" if chosen.wid not in before else "wm_class")
            )
            return result
        time.sleep(poll_sec)
        last_error = "no_window"

    return {
        "ok": False,
        "error": last_error,
        "pid": pid,
        "hints": sorted(hints),
    }
