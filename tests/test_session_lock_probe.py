"""Session lock probe picks the graphical session, not manager."""

from scheduling.execution_policy import SessionLockProbe, may_deliver


def test_may_deliver_respects_locked_probe():
    class Locked(SessionLockProbe):
        def is_unlocked(self) -> bool:
            return False

    assert (
        may_deliver(
            require_unlocked=True,
            require_user_present=False,
            probe=Locked(),
        )
        is False
    )


def test_may_deliver_when_unlocked():
    class Open(SessionLockProbe):
        def is_unlocked(self) -> bool:
            return True

    assert (
        may_deliver(
            require_unlocked=True,
            require_user_present=False,
            probe=Open(),
        )
        is True
    )


def test_require_unlocked_false_skips_probe():
    class Locked(SessionLockProbe):
        def is_unlocked(self) -> bool:
            return False

    assert (
        may_deliver(
            require_unlocked=False,
            require_user_present=False,
            probe=Locked(),
        )
        is True
    )


def test_graphical_session_prefers_display(monkeypatch):
    probe = SessionLockProbe()
    monkeypatch.setattr(
        probe, "_user_display_session", lambda user: "4"
    )
    assert probe._graphical_session_id() == "4"


def test_graphical_session_skips_manager(monkeypatch):
    probe = SessionLockProbe()
    monkeypatch.setattr(probe, "_user_display_session", lambda user: None)

    def fake_list():
        class R:
            returncode = 0
            stdout = (
                "1 1000 tomihq -     -\n"
                "4 1000 tomihq seat0 -\n"
            )

        return R()

    def fake_meta(session: str):
        if session == "1":
            return {
                "class": "manager",
                "type": "unspecified",
                "seat": "",
                "active": "yes",
            }
        return {
            "class": "user",
            "type": "x11",
            "seat": "seat0",
            "active": "yes",
        }

    monkeypatch.setattr(
        "scheduling.execution_policy.subprocess.run",
        lambda *a, **k: fake_list(),
    )
    monkeypatch.setattr(probe, "_session_meta", fake_meta)
    assert probe._graphical_session_id() == "4"
