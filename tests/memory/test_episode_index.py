"""Episodes are real turns, retrieved when a later conversation needs them."""

from state.episode_index import EpisodeIndex
from state.session_history import SessionHistoryStore
from state.understanding import HashingEncoder

_USER = (
    "I want to keep Twitch and Kick integrations isolated from the "
    "Live Engine. We designed the original event ingestion architecture."
)
_QUERY = "I'm thinking about changing the architecture of the Live Engine."


def test_substantive_turn_is_retrievable_later(tmp_path):
    history = SessionHistoryStore(tmp_path / "history.db")
    history.append("user", _USER)
    history.append(
        "assistant",
        "I still think keeping those integrations outside the engine was right.",
    )
    history.append("user", "hola")
    history.append("assistant", "Hola.")

    index = EpisodeIndex(
        tmp_path / "episodes.sqlite",
        history,
        encoder=HashingEncoder(),
    )
    hits = index.search(_QUERY)
    assert len(hits) == 1
    assert "Twitch" in hits[0].snippet
    assert "Live Engine" in hits[0].snippet
    assert hits[0].created_at

    fox = index.search("Abrí Firefox")
    assert fox == []
    index.close()
    history.close()


def test_backfill_is_bounded(tmp_path):
    history = SessionHistoryStore(tmp_path / "history.db")
    for i in range(30):
        history.append(
            "user",
            f"Decision number {i} about the Live Engine architecture and isolation",
        )
        history.append("assistant", "Noted.")
    index = EpisodeIndex(
        tmp_path / "episodes.sqlite",
        history,
        encoder=HashingEncoder(),
    )
    added = index.backfill(limit=5)
    assert added == 5
    added_again = index.backfill(limit=5)
    assert added_again == 5
    index.close()
    history.close()
