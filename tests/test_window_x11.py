from pathlib import Path

from system.window_x11 import (
    MonitorGeom,
    WindowInfo,
    _intersects_monitor,
    _pick_window,
    descendant_pids,
    launch_hints,
)


def test_launch_hints_brave():
    hints = launch_hints(["/usr/bin/brave-browser"])
    assert "brave-browser" in hints
    assert "brave" in hints
    assert "browser" not in hints
    assert "gnome" not in launch_hints(["gnome-calculator"])


def test_descendant_pids(tmp_path: Path):
    root = tmp_path / "proc"

    def write(pid: int, ppid: int, name: str = "x") -> None:
        d = root / str(pid)
        d.mkdir(parents=True)
        (d / "status").write_text(
            f"Name:\t{name}\nPPid:\t{ppid}\n",
            encoding="utf-8",
        )

    write(1, 0, "init")
    write(100, 1, "parent")
    write(101, 100, "child")
    write(102, 101, "grandchild")
    write(200, 1, "other")

    assert descendant_pids(100, proc_root=root) == {100, 101, 102}
    assert descendant_pids(200, proc_root=root) == {200}


def test_intersects_and_pick():
    primary = MonitorGeom(left=0, top=0, width=1920, height=1080)
    secondary = WindowInfo(
        wid=1,
        pid=10,
        x=2000,
        y=10,
        width=800,
        height=600,
        wm_class="brave-browser Brave-browser",
    )
    terminal = WindowInfo(
        wid=2,
        pid=11,
        x=100,
        y=100,
        width=400,
        height=300,
        wm_class="org.gnome.Terminal Gnome-terminal",
    )
    assert not _intersects_monitor(secondary, primary)
    assert _intersects_monitor(terminal, primary)

    chosen = _pick_window(
        [secondary, terminal],
        pids={10},
        hints={"brave", "brave-browser"},
        before_ids=set(),
    )
    assert chosen is not None
    assert chosen.wid == 1

    # Hint-only must not steal an existing unrelated window.
    assert (
        _pick_window(
            [terminal],
            pids={12345},
            hints={"calculator"},
            before_ids={2},
        )
        is None
    )

    new_brave = WindowInfo(
        wid=99,
        pid=999,
        x=1920,
        y=0,
        width=1920,
        height=1080,
        wm_class="brave-browser Brave-browser",
    )
    chosen2 = _pick_window(
        [secondary, new_brave],
        pids={12345},
        hints={"brave", "brave-browser"},
        before_ids={1},
    )
    assert chosen2 is not None
    assert chosen2.wid == 99
