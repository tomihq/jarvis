"""The confirmation layer is domain-agnostic: freeze args, host yes/no."""

from state.confirmation import confirm, discard, propose, register
from state.confirm_args import args_fingerprint
from state.jarvis_state import JarvisState


def _bind(tmp_path) -> JarvisState:
    return JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )


def test_unrelated_domain_freezes_args_and_ignores_kwargs(tmp_path):
    state = _bind(tmp_path)
    applied: list[dict] = []

    def apply_send(args, pending):
        applied.append(dict(args))
        return {"ok": True, "to": args["to"]}

    register(
        "send_message",
        apply=apply_send,
        speech_confirmed=lambda _s, result: f'Sent to {result["to"]}.',
        speech_discarded=lambda _s: "Okay, I won't send that.",
    )
    proposed = propose(
        kind="send_message",
        args={"kind": "send_message", "to": "mom", "body": "hi"},
        ask='I\'ll send "hi" to mom. Is that correct?',
    )
    assert proposed["proposed"] is True
    assert applied == []
    assert state.session.pending_confirmation is not None
    frozen = dict(state.session.pending_confirmation["args"])
    assert frozen["to"] == "mom"
    assert frozen["body"] == "hi"
    assert (
        state.session.pending_confirmation["args_fingerprint"]
        == args_fingerprint(frozen)
    )

    result = confirm(to="dad", body="bye")
    assert result["ok"] is True
    assert result["confirmed"] is True
    assert applied == [{"kind": "send_message", "to": "mom", "body": "hi"}]
    assert result["args"]["to"] == "mom"
    assert state.session.pending_confirmation is None


def test_unrelated_domain_reject_does_not_apply(tmp_path):
    _bind(tmp_path)
    applied: list[dict] = []

    def apply_send(args, pending):
        applied.append(dict(args))
        return {"ok": True}

    register("send_message", apply=apply_send)
    propose(
        kind="send_message",
        args={"kind": "send_message", "to": "mom", "body": "hi"},
        ask='I\'ll send "hi" to mom. Is that correct?',
    )
    discarded = discard()
    assert discarded["ok"] is True
    assert discarded["discarded"] is True
    assert applied == []
