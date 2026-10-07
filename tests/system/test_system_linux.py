import sys
from pathlib import Path

from system.factory import UnsupportedOperatingSystem, get_operating_system
from system.linux import list_processes_from_proc, read_system_info


def test_read_system_info_from_os_release():
    text = """
NAME="Ubuntu"
VERSION="24.04.1 LTS (Noble Numbat)"
ID=ubuntu
VERSION_ID="24.04"
"""
    info = read_system_info(
        os_release_text=text,
        uname_system="Linux",
        uname_machine="x86_64",
    )
    assert info["os"] == "linux"
    assert info["distribution"] == "Ubuntu"
    assert info["version"] == "24.04"
    assert info["architecture"] == "x86_64"


def test_list_processes_filter(tmp_path):
    root = tmp_path / "proc"

    def _write_proc(pid: int, name: str, cmdline: str = "") -> None:
        d = root / str(pid)
        d.mkdir(parents=True)
        (d / "status").write_text(f"Name:\t{name}\n", encoding="utf-8")
        (d / "cmdline").write_bytes(cmdline.encode("utf-8") + b"\x00")

    _write_proc(100, "bash")
    _write_proc(200, "spotify", "/usr/bin/spotify")
    _write_proc(300, "brave", "/usr/bin/brave-browser")

    all_procs = list_processes_from_proc(proc_root=root)
    assert {p["name"] for p in all_procs["processes"]} == {
        "bash",
        "spotify",
        "brave",
    }

    filtered = list_processes_from_proc(proc_root=root, name_contains="spot")
    assert len(filtered["processes"]) == 1
    assert filtered["processes"][0]["name"] == "spotify"
    assert filtered["processes"][0]["pid"] == 200


def test_factory_returns_linux_on_linux():
    if not sys.platform.startswith("linux"):
        return
    os_provider = get_operating_system()
    info = os_provider.system_info()
    assert info.get("os") == "linux"
    assert "architecture" in info


def test_unsupported_os_stub():
    stub = UnsupportedOperatingSystem("darwin")
    result = stub.execute("firefox")
    assert result["error"] == "unsupported_os"
    assert result["ok"] is False
    procs = stub.processes()
    assert procs["processes"] == []
