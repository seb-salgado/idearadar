"""Eval 5: the ratings made in the app, against Claude's levels. Free, no network."""
from evals import level_agreement
from evals.level_agreement import agreement, current


def rated(*pairs):
    return [{"level": user, "claude_score": claude} for user, claude in pairs]


def test_it_counts_matches_near_misses_and_which_way_claude_was_off():
    result = agreement(rated((2, 2), (3, 2), (0, 4), (1, 1)))
    assert result == {"n": 4, "enough": False, "exact_pct": 50.0, "within_1_pct": 75.0, "too_high": 1, "too_low": 1}


def test_a_finding_claude_left_unscored_is_left_out():
    assert agreement(rated((2, None))) == {"n": 0}


def test_without_a_database_or_ratings_it_waits(tmp_path):
    missing = tmp_path / "none.db"
    assert current(missing)["status"] == "pending"
    assert not missing.exists()


def test_a_saved_rating_counts_at_once(tmp_path, monkeypatch):
    db = tmp_path / "ideas.db"
    db.touch()
    monkeypatch.setattr(level_agreement, "get_level_ratings", lambda path: [{"rating": r} for r in rated((4, 2))])
    found = current(db)
    assert found["status"] == "ok" and found["result"]["too_low"] == 1
    assert "only 1 ratings" in found["reason"]
