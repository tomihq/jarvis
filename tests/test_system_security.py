from system.security import (
    CommandValidationError,
    parse_command,
    validate_launch_argv,
    validate_readonly_argv,
)


def test_parse_which_brave():
    assert parse_command("which brave") == ["which", "brave"]


def test_parse_rejects_pipe():
    try:
        parse_command("ls | rm -rf /")
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_parse_rejects_semicolon_token():
    try:
        parse_command("ls ; rm -rf /")
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_readonly_allows_which():
    argv = validate_readonly_argv(["which", "brave-browser"])
    assert argv[0] == "which"


def test_readonly_rejects_rm():
    try:
        validate_readonly_argv(["rm", "-rf", "/tmp/x"])
        assert False, "expected CommandValidationError"
    except CommandValidationError as exc:
        assert "not allowed" in str(exc)


def test_readonly_flatpak_list_ok():
    validate_readonly_argv(["flatpak", "list"])


def test_readonly_flatpak_install_rejected():
    try:
        validate_readonly_argv(["flatpak", "install", "flathub", "app"])
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_readonly_snap_list_ok():
    validate_readonly_argv(["snap", "list"])


def test_launch_rejects_rm():
    try:
        validate_launch_argv(["rm", "-rf", "/tmp/x"])
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_launch_rejects_bash_c():
    try:
        validate_launch_argv(["bash", "-c", "echo hi"])
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_launch_rejects_sudo():
    try:
        validate_launch_argv(["sudo", "firefox"])
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_launch_rejects_bare_shell():
    try:
        validate_launch_argv(["bash"])
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_launch_flatpak_run_shape():
    argv = validate_launch_argv(["flatpak", "run", "com.spotify.Client"])
    assert argv == ["flatpak", "run", "com.spotify.Client"]


def test_launch_snap_run_shape():
    argv = validate_launch_argv(["snap", "run", "spotify"])
    assert argv == ["snap", "run", "spotify"]


def test_launch_flatpak_without_run_rejected():
    try:
        validate_launch_argv(["flatpak", "install", "app"])
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass


def test_printenv_rejects_sensitive():
    try:
        validate_readonly_argv(["printenv", "API_KEY"])
        assert False, "expected CommandValidationError"
    except CommandValidationError:
        pass
