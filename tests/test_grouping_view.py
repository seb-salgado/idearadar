"""The Findings table as the dashboard reads it (2026-12-21): one finding is one
unmet need, with the apps it was found in. The matcher's per-app rows stay in the
database."""
import json

import pytest
from fastapi.testclient import TestClient

import backend.storage as storage_module
from backend.storage import (create_loop, get_grouping_state, get_loop, get_people, init_findings_db,
                             init_loops_db, init_runs_db, mark_people_seen, migrate_loop_id_columns,
                             save_finding, save_finding_reviews, save_grouping_state, save_raw_review)

LOOP = 3
BITE, MFP, CAL = "6479529917", "341232718", "6480417616"
JUDGED = "people who feel judged"
SCAN = "people who scan labels"


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    init_findings_db(path)
    init_runs_db(path)
    init_loops_db(path)
    migrate_loop_id_columns(path)
    monkeypatch.setattr(storage_module, "DB_PATH", path)
    return path


def add_finding(app_id, app_name, reviews, *, score=2, scraped_at="2026-10-01T10:00:00+00:00",
                quotes=("q",), signals=None, loop_id=LOOP):
    """A finding citing `reviews` ((source_id, posted) pairs), saved the way a run saves it."""
    for source_id, posted in reviews:
        save_raw_review({"source_id": source_id, "channel": app_name,
                         "url": f"https://apps.apple.com/app/id{app_id}", "body": f"body {source_id}",
                         "title": f"title {source_id}", "star_rating": 2, "post_created_at": posted},
                        passed_prefilter=True, run_id="run1", loop_id=loop_id)
    finding_id = save_finding({
        "run_id": "run1", "app_name": app_name, "app_id": app_id, "domain": "calories", "need": "n",
        "description": "d", "evidence_quotes": json.dumps(list(quotes)), "frequency": len(reviews),
        "scraped_at": scraped_at, "loop_id": loop_id, "opportunity_score": score,
        "opportunity_signals": json.dumps(signals or {"user": f"a {app_name} user"})})
    save_finding_reviews(finding_id, [source_id for source_id, _ in reviews])
    return finding_id


def row(key, app_id, app_name, finding_ids, opportunity_key, *, name, score=2,
        last_new="2026-10-02T12:00:00+00:00"):
    return {"key": key, "id": None, "app_id": app_id, "app_name": app_name, "name": name,
            "description": f"about {name}", "score": score, "rationale": f"why {key}",
            "opportunity_key": opportunity_key, "manual": False, "last_new_review_at": last_new,
            "seen_at": None, "finding_ids": finding_ids, "review_ids": []}


def person(key, row_keys, *, name, score, display_score, rationale="r", signals=None):
    return {"key": key, "id": None, "name": name, "description": f"about {name}", "score": score,
            "display_score": display_score, "rationale": rationale, "signals": signals or {}, "manual": False,
            "row_keys": row_keys}


@pytest.fixture
def grouped(db):
    """One need in BitePal (found by two runs) and MyFitnessPal; another in Cal AI
    alone; and a Cal AI row scored 0, which is hidden. Returns the shown findings
    by name."""
    old = add_finding(BITE, "Food Calorie Tracker: BitePal", [("b1", "2026-09-01"), ("b2", "2026-09-03")],
                      score=3, quotes=("judged",), signals={"user": "from the 3"})
    new = add_finding(BITE, "BitePal: Food Calorie Tracker", [("b2", "2026-09-03"), ("b3", "2026-09-05")],
                      scraped_at="2026-10-02T10:00:00+00:00", quotes=("judged", "raccoon"),
                      signals={"user": "from the 2"})
    mfp = add_finding(MFP, "MyFitnessPal", [("m1", "2026-09-02")])
    cal = add_finding(CAL, "Cal AI", [("c1", "2026-09-02"), ("c2", "2026-09-04")])
    crash = add_finding(CAL, "Cal AI", [("c3", "2026-09-06")], score=0)
    save_grouping_state(LOOP, {
        "rows": [row("r1", BITE, "Food Calorie Tracker: BitePal", [old, new], "o1", name=JUDGED, score=3),
                 row("r2", MFP, "MyFitnessPal", [mfp], "o1", name=JUDGED, score=1),
                 row("r3", CAL, "Cal AI", [cal], "o2", name=SCAN),
                 row("r4", CAL, "Cal AI", [crash], "o3", name="the app crashes", score=0)],
        "opportunities": [person("o1", ["r1", "r2"], name=JUDGED, score=4, display_score=5),
                          person("o2", ["r3"], name=SCAN, score=2, display_score=2),
                          person("o3", ["r4"], name="the app crashes", score=0, display_score=0)],
    }, removed_opportunity_ids=[])
    return shown()


def shown():
    return {p["name"]: p for p in get_people(LOOP)}


def save(rows, opportunities):
    save_grouping_state(LOOP, {"rows": rows, "opportunities": opportunities}, removed_opportunity_ids=[])


def test_a_need_in_two_apps_is_one_finding(grouped):
    assert sorted(grouped) == [JUDGED, SCAN]  # the crash is scored 0
    judged = grouped[JUDGED]
    # The merged finding's own level, not either app's (3 and 1).
    assert (judged["score"], judged["claude_score"], judged["description"], judged["rationale"]) == (
        5, 5, f"about {JUDGED}", "r")
    # Most reviews first, and an app the App Store renamed goes by its newest name.
    assert [(a["app_id"], a["app_name"], a["review_count"]) for a in judged["apps"]] == [
        (BITE, "BitePal: Food Calorie Tracker", 3), (MFP, "MyFitnessPal", 1)]
    assert judged["review_count"] == 4


def test_each_app_keeps_its_own_reviews_once_newest_first(grouped):
    bite, mfp = grouped[JUDGED]["apps"]
    assert [r["source_id"] for r in bite["source_reviews"]] == ["b3", "b2", "b1"]
    assert bite["source_reviews"][0] == {"source_id": "b3", "star_rating": 2, "title": "title b3",
                                         "body": "body b3", "post_created_at": "2026-09-05", "country": None}
    assert bite["evidence_quotes"] == ["judged", "raccoon"]
    assert [r["source_id"] for r in mfp["source_reviews"]] == ["m1"]
    assert grouped[JUDGED]["updated_at"] == "2026-10-02T10:00:00+00:00"


def test_a_need_in_one_row_keeps_that_rows_words_and_signals(grouped):
    scan = grouped[SCAN]
    assert (scan["score"], scan["rationale"], scan["signals"]) == (2, "why r3", {"user": "a Cal AI user"})
    assert [a["app_id"] for a in scan["apps"]] == [CAL]


def test_new_reviews_show_until_the_finding_is_opened(grouped):
    judged = grouped[JUDGED]["id"]
    assert grouped[JUDGED]["is_new"] is True  # never opened
    assert mark_people_seen([judged], "2026-10-02T13:00:00+00:00") == 1
    assert shown()[JUDGED]["is_new"] is False
    # A later run adds reviews in one of its apps, so the marker comes back.
    state = get_grouping_state(LOOP)
    next(r for r in state["rows"] if r["app_id"] == MFP)["last_new_review_at"] = "2026-10-09T12:00:00+00:00"
    save_grouping_state(LOOP, state, removed_opportunity_ids=[])
    assert shown()[JUDGED]["is_new"] is True


def test_many_findings_are_marked_opened_then_new_at_once(grouped):
    ids = [p["id"] for p in grouped.values()]
    # 999 is no finding, so only the two real ones count.
    assert mark_people_seen(ids + [999], "2026-10-02T13:00:00+00:00") == 2
    assert [p["is_new"] for p in shown().values()] == [False, False]
    assert mark_people_seen(ids[:1], None) == 1
    assert [p["is_new"] for p in get_people(LOOP) if p["id"] == ids[0]] == [True]


def test_other_loops_findings_are_not_shown(grouped):
    assert get_people(LOOP + 1) == []


def test_a_need_claude_scored_zero_is_hidden_with_all_its_rows(db):
    a = add_finding(BITE, "BitePal", [("b1", "2026-09-01")])
    b = add_finding(MFP, "MyFitnessPal", [("m1", "2026-09-02")])
    save([row("r1", BITE, "BitePal", [a], "o1", name=JUDGED, score=2),
          row("r2", MFP, "MyFitnessPal", [b], "o1", name=JUDGED, score=1)],
         [person("o1", ["r1", "r2"], name=JUDGED, score=0, display_score=0)])
    assert get_people(LOOP) == []


def test_a_row_scored_zero_adds_no_app_and_no_review(db):
    a = add_finding(BITE, "BitePal", [("b1", "2026-09-01")])
    b = add_finding(MFP, "MyFitnessPal", [("m1", "2026-09-02")])
    c = add_finding(CAL, "Cal AI", [("c1", "2026-09-03")])
    save([row("r1", BITE, "BitePal", [a], "o1", name=JUDGED, score=3),
          row("r2", MFP, "MyFitnessPal", [b], "o1", name=JUDGED, score=0),
          row("r3", CAL, "Cal AI", [c], "o1", name=JUDGED, score=1)],
         [person("o1", ["r1", "r2", "r3"], name=JUDGED, score=3, display_score=3)])
    [judged] = get_people(LOOP)
    assert [a["app_id"] for a in judged["apps"]] == [BITE, CAL]
    assert judged["review_count"] == 2


def test_findings_with_the_same_score_give_the_newest_ones_signals(db):
    # The newer finding is saved first, so it is the older id: the date decides, not the id.
    newer = add_finding(BITE, "BitePal", [("b1", "2026-09-01")], score=2,
                        scraped_at="2026-10-02T10:00:00+00:00", signals={"user": "newer"})
    older = add_finding(BITE, "BitePal", [("b2", "2026-09-02")], score=2,
                        scraped_at="2026-10-01T10:00:00+00:00", signals={"user": "older"})
    save([row("r1", BITE, "BitePal", [newer, older], "o1", name=JUDGED, score=2)],
         [person("o1", ["r1"], name=JUDGED, score=2, display_score=2)])
    assert get_people(LOOP)[0]["signals"] == {"user": "newer"}


def test_two_rows_in_one_app_are_one_app_and_a_shared_review_counts_once(db):
    one = add_finding(BITE, "BitePal", [("b1", "2026-09-01")])
    three = add_finding(BITE, "BitePal", [("b1", "2026-09-01"), ("b2", "2026-09-02"), ("b3", "2026-09-03")])
    mfp = add_finding(MFP, "MyFitnessPal", [("m1", "2026-09-01")])
    cal = add_finding(CAL, "calorie mama", [("c1", "2026-09-01")])
    # The matcher's keys (backend/matcher.py, SIGNAL_KEYS): a merged need's signals have no user.
    signals = {"hard_to_fix": {"test": "different_user", "why": "w"}, "workaround": "a paper diary",
               "pay_or_switch": None, "intensity": "cries over the numbers", "counter_evidence": None}
    save([row("r1", BITE, "BitePal", [one], "o1", name=JUDGED),
          row("r2", BITE, "BitePal", [three], "o1", name="people who feel watched"),
          row("r3", MFP, "MyFitnessPal", [mfp], "o1", name=JUDGED),
          row("r4", CAL, "calorie mama", [cal], "o1", name=JUDGED)],
         [person("o1", ["r1", "r2", "r3", "r4"], name=JUDGED, score=3, display_score=4,
                 rationale="hard to fix, in three apps", signals=signals)])
    [judged] = get_people(LOOP)
    assert (judged["score"], judged["rationale"], judged["signals"]) == (4, "hard to fix, in three apps", signals)
    # Tied on reviews, so by name, ignoring case.
    assert [(a["app_id"], a["review_count"]) for a in judged["apps"]] == [(BITE, 3), (CAL, 1), (MFP, 1)]
    assert [r["source_id"] for r in judged["apps"][0]["source_reviews"]] == ["b3", "b2", "b1"]
    assert judged["review_count"] == 5


def test_a_merged_need_with_no_signals_has_none(grouped):
    # The matcher saves some with signals {}: nothing to show, not an empty box.
    assert grouped[JUDGED]["signals"] is None


@pytest.fixture
def client():
    from backend.api import app
    return TestClient(app)  # no `with`: startup (real ideas.db, scheduler) never runs


def test_api_lists_findings(grouped, client, db):
    with storage_module.get_connection(db) as conn:
        conn.execute("INSERT INTO loops(id,name,name_key,created_at) VALUES (?, 'Food', 'food', '2026-10-01')",
                     (LOOP,))
    found = {p["name"]: p for p in client.get(f"/api/people?loop_id={LOOP}").json()}
    assert sorted(found) == [JUDGED, SCAN]
    assert [a["app_id"] for a in found[JUDGED]["apps"]] == [BITE, MFP]


def test_api_marks_a_finding_seen(grouped, client):
    judged = grouped[JUDGED]["id"]
    response = client.post(f"/api/people/{judged}/seen")
    assert response.status_code == 200 and response.json()["id"] == judged
    assert shown()[JUDGED]["is_new"] is False and shown()[SCAN]["is_new"] is True
    assert client.post("/api/people/999/seen").status_code == 404


def test_api_marks_many_findings_opened_or_new(grouped, client):
    ids = [p["id"] for p in grouped.values()]
    response = client.post("/api/people/seen", json={"ids": ids, "seen": True})
    assert response.status_code == 200 and response.json() == {"updated": 2}
    assert not any(p["is_new"] for p in shown().values())
    assert client.post("/api/people/seen", json={"ids": ids, "seen": False}).json() == {"updated": 2}
    assert all(p["is_new"] for p in shown().values())


def test_api_with_no_loop_returns_nothing(db, client):
    assert client.get("/api/people").json() == []


def test_grouping_status_counts_ungrouped_findings_and_can_resume(db, client):
    loop_id = create_loop({"name": "Calories", "category": "calories",
                           "agent_state": {"grouping_failures": 3, "observations": "keep me"}})
    add_finding(BITE, "BitePal", [("b1", "2026-09-01")], loop_id=loop_id)
    assert client.get(f"/api/grouping?loop_id={loop_id}").json() == {
        "ungrouped": 1, "failures": 3, "paused": True, "regroup": None}
    resumed = client.post(f"/api/grouping/resume?loop_id={loop_id}").json()
    # One more try, not three: a failure on that try pauses grouping again.
    assert resumed == {"ungrouped": 1, "failures": 2, "paused": False}
    assert get_loop(loop_id)["agent_state"]["observations"] == "keep me"


def test_grouping_status_with_no_loop(db, client):
    assert client.get("/api/grouping").json() == {"ungrouped": 0, "failures": 0, "paused": False, "regroup": None}


def test_the_score_comes_with_the_signals_it_was_given_for(db):
    # Reading the reviews called it a different user; scoring the grouped need
    # called it fixable. The score shown is the second, so its signals are too.
    first = {"user": "a cook", "hard_to_fix": {"test": "different_user", "why": "w"}}
    final = {"hard_to_fix": {"test": "none", "why": "a feature"}}
    cal = add_finding(CAL, "Cal AI", [("c1", "2026-09-02")], signals=first)
    save([row("r1", CAL, "Cal AI", [cal], "o1", name=SCAN)],
         [person("o1", ["r1"], name=SCAN, score=2, display_score=2, signals=final)])
    [scan] = get_people(LOOP)
    assert (scan["score_signals"], scan["signals"]) == (final, first)
