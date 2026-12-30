"""The user's agree / disagree on a finding's opportunity potential (2026-10-27): the user's
level is what the finding shows from then on, and it's kept as ground truth."""
import pytest

import backend.storage as storage_module

from backend.storage import (clear_level_rating, get_grouping_state, get_level_ratings, get_people, reset_grouping,
                             save_grouping_state, set_level_rating, set_level_rating_note, validate_level_rating)
from tests.test_grouping_view import BITE, CAL, JUDGED, LOOP, MFP, SCAN, client, db, grouped, shown  # noqa: F401 (fixtures)


def rescore(score):
    """What a later run does: Claude gives every row and need a new level."""
    state = get_grouping_state(LOOP)
    for r in state["rows"]:
        r["score"] = score
    for o in state["opportunities"]:
        o["score"] = o["display_score"] = score
    save_grouping_state(LOOP, state, removed_opportunity_ids=[])


def test_unrated_findings_show_claudes_level(grouped):
    judged = grouped[JUDGED]
    assert (judged["score"], judged["claude_score"], judged["rating"]) == (5, 5, None)


def test_agree_keeps_claudes_level_as_the_users(grouped):
    rating = set_level_rating(grouped[JUDGED]["id"], "agree", note="  spot on  ")
    # 5, the merged finding's level: neither app's own row has it.
    assert (rating["verdict"], rating["level"], rating["claude_score"], rating["note"]) == ("agree", 5, 5, "spot on")
    assert shown()[JUDGED]["score"] == 5 and shown()[JUDGED]["rating"]["verdict"] == "agree"


def test_disagree_shows_the_users_level_and_keeps_claudes(grouped):
    set_level_rating(grouped[SCAN]["id"], "disagree", level=5)
    scan = shown()[SCAN]
    assert (scan["score"], scan["claude_score"], scan["rating"]["level"]) == (5, 2, 5)


def test_a_later_rescore_never_changes_the_users_level(grouped):
    set_level_rating(grouped[SCAN]["id"], "disagree", level=4)
    rescore(1)
    scan = shown()[SCAN]
    assert (scan["score"], scan["claude_score"], scan["rating"]["claude_score"]) == (4, 1, 2)


def test_agreeing_holds_too_when_claude_later_scores_the_merged_need_zero(grouped):
    set_level_rating(grouped[JUDGED]["id"], "agree")
    state = get_grouping_state(LOOP)
    for o in state["opportunities"]:
        o["score"] = o["display_score"] = 0
    save_grouping_state(LOOP, state, removed_opportunity_ids=[])
    assert shown()[JUDGED]["score"] == 5


def test_not_an_opportunity_hides_the_finding_and_can_be_undone(grouped):
    judged = grouped[JUDGED]["id"]
    set_level_rating(judged, "disagree", level=0)
    assert JUDGED not in shown()
    # Its panel is still open, so the user can rate it again.
    assert set_level_rating(judged, "disagree", level=3)["level"] == 3
    assert shown()[JUDGED]["score"] == 3


def test_clearing_goes_back_to_claudes_level(grouped):
    set_level_rating(grouped[SCAN]["id"], "disagree", level=0)
    assert clear_level_rating(grouped[SCAN]["id"]) is True
    assert shown()[SCAN]["score"] == 2 and shown()[SCAN]["rating"] is None


def test_rerating_replaces_the_rating_and_keeps_when_it_was_first_made(grouped):
    first = set_level_rating(grouped[SCAN]["id"], "disagree", level=4, note="n")
    second = set_level_rating(grouped[SCAN]["id"], "agree")
    assert (second["verdict"], second["level"], second["note"]) == ("agree", 2, None)
    assert second["created_at"] == first["created_at"]


def test_a_note_alone_keeps_an_agree_made_before_a_rescore(grouped):
    set_level_rating(grouped[SCAN]["id"], "agree")
    rescore(1)
    rating = set_level_rating_note(grouped[SCAN]["id"], " later thought ")
    assert (rating["level"], rating["claude_score"], rating["note"]) == (2, 2, "later thought")
    assert set_level_rating_note(grouped[JUDGED]["id"], "x") is None  # not rated


@pytest.mark.parametrize("verdict, level, claude, message", [
    ("up", None, 2, "verdict"),
    ("disagree", None, 2, "needs the level"),
    ("disagree", 2, 2, "that's agree"),
    ("disagree", 6, 2, "0-5"),
    ("disagree", True, 2, "0-5"),
    ("agree", 3, 2, "Claude's level"),
    ("agree", None, None, "unscored"),
])
def test_ratings_that_dont_fit_are_refused(verdict, level, claude, message):
    with pytest.raises(ValueError, match=message):
        validate_level_rating(verdict, level, claude)


def test_a_missing_finding_says_so(db):
    assert set_level_rating(999, "agree") is None
    assert clear_level_rating(999) is False


def test_ratings_list_the_finding_as_the_usersaw_it(grouped):
    set_level_rating(grouped[SCAN]["id"], "disagree", level=0, note="it's a bug")
    set_level_rating(grouped[JUDGED]["id"], "agree")
    scan, judged = get_level_ratings()
    assert (scan["loop_id"], scan["name"], scan["apps"], scan["rating"]["claude_score"], scan["rating"]["level"],
            scan["rating"]["note"]) == (LOOP, SCAN, [{"app_id": CAL, "app_name": "Cal AI"}], 2, 0, "it's a bug")
    assert [a["app_id"] for a in judged["apps"]] == [BITE, MFP]
    assert len(judged["finding_ids"]) == 3  # two runs in BitePal, one in MyFitnessPal


def test_ratings_outlive_a_clean_start(grouped):
    set_level_rating(grouped[SCAN]["id"], "disagree", level=4, note="keep me")
    reset_grouping(LOOP)
    assert get_people(LOOP) == []
    from evals.export_level_ratings import export
    data = export(storage_module.DB_PATH)
    assert [f["name"] for f in data["findings"]] == [SCAN]
    assert [r["source_id"] for r in data["findings"][0]["reviews"]] == ["c2", "c1"]
    assert data["ratings"][str(grouped[SCAN]["id"])]["note"] == "keep me"


def test_api_rates_and_clears_a_finding(grouped, client):
    scan = grouped[SCAN]["id"]
    res = client.put(f"/api/people/{scan}/rating", json={"verdict": "disagree", "level": 1, "note": "thin"})
    assert res.status_code == 200 and res.json()["level"] == 1
    assert (shown()[SCAN]["score"], shown()[SCAN]["claude_score"]) == (1, 2)
    assert client.put(f"/api/people/{scan}/rating/note", json={"note": "y"}).json()["note"] == "y"
    assert client.delete(f"/api/people/{scan}/rating").status_code == 200
    assert shown()[SCAN]["rating"] is None


def test_api_refuses_a_rating_that_doesnt_fit_or_a_missing_finding(grouped, client):
    scan = grouped[SCAN]["id"]
    assert client.put(f"/api/people/{scan}/rating", json={"verdict": "disagree"}).status_code == 422
    assert client.put("/api/people/999/rating", json={"verdict": "agree"}).status_code == 404
    assert client.delete("/api/people/999/rating").status_code == 404
    assert client.put(f"/api/people/{scan}/rating/note", json={"note": "x"}).status_code == 404


def test_export_keeps_each_rating_with_its_evidence(grouped):
    from evals.export_level_ratings import export, summary
    set_level_rating(grouped[SCAN]["id"], "disagree", level=0, note="it's a bug")
    set_level_rating(grouped[JUDGED]["id"], "agree")
    data = export(storage_module.DB_PATH)
    assert data["version"] == "v1" and data["blind"] is False
    scan, judged = data["findings"]
    assert data["ratings"][str(scan["id"])]["level"] == 0  # hidden ones are kept
    assert [r["source_id"] for r in scan["reviews"]] == ["c2", "c1"]
    assert sorted(r["source_id"] for r in judged["reviews"]) == ["b1", "b2", "b3", "m1"]
    assert summary(data) == ["2 rated findings: Claude matched you on 1 (50%).", "Misses: 1 too high, 0 too low.",
                             "  Cal AI: people who scan labels. Claude Low, you Not an opportunity. it's a bug"]
