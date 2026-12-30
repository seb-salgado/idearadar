import json
import sqlite3
from contextlib import closing

import pytest

from backend.matcher import apply_match
from backend.storage import (_parse_quotes, get_grouping_state, get_ungrouped_findings, init_findings_db,
                             reset_grouping, save_finding, save_finding_reviews, save_grouping_state)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    init_findings_db(path)
    return path


def add_finding(db, app_id="1", app_name="BitePal", loop_id=3, reviews=("s1",), quotes=None):
    fid = save_finding({"run_id": "run1", "app_name": app_name, "app_id": app_id, "domain": "d",
                        "need": "people who feel judged", "description": "desc",
                        "evidence_quotes": json.dumps(["q"]) if quotes is None else quotes,
                        "frequency": len(reviews), "scraped_at": "t", "loop_id": loop_id, "opportunity_score": 2,
                        "opportunity_signals": json.dumps({"user": "u", "hard_to_fix": {"test": "none", "why": "w"}})},
                       db_path=db)
    save_finding_reviews(fid, list(reviews), db_path=db)
    return fid


def new_state(fid):
    return {"rows": [{"key": "r1", "id": None, "app_id": "1", "app_name": "BitePal", "name": "people who feel judged",
                      "description": "d", "score": 2, "rationale": "r", "opportunity_key": "o1", "manual": False,
                      "last_new_review_at": "t1", "seen_at": None, "finding_ids": [fid], "review_ids": ["s1"]}],
            "opportunities": [{"key": "o1", "id": None, "name": "people who feel judged", "description": "d",
                               "score": 2, "display_score": 2, "rationale": "r", "signals": {"workaround": None},
                               "manual": False, "row_keys": ["r1"]}]}


def test_ungrouped_findings_have_the_matcher_shape(db):
    fid = add_finding(db, reviews=("s1", "s2"))
    add_finding(db, loop_id=9)
    [f] = get_ungrouped_findings(3, db_path=db)
    assert f["id"] == fid and f["app_id"] == "1" and f["evidence_quotes"] == ["q"]
    assert f["score"] == 2 and f["signals"]["user"] == "u" and sorted(f["review_ids"]) == ["s1", "s2"]


def test_an_empty_loop_has_an_empty_state(db):
    assert get_grouping_state(3, db_path=db) == {"rows": [], "opportunities": []}


def test_saved_state_round_trips_and_its_findings_are_grouped(db):
    fid = add_finding(db)
    save_grouping_state(3, new_state(fid), removed_opportunity_ids=[], db_path=db)
    state = get_grouping_state(3, db_path=db)
    [r], [o] = state["rows"], state["opportunities"]
    assert r["key"] == f"r{r['id']}" and r["finding_ids"] == [fid] and r["review_ids"] == ["s1"]
    assert r["opportunity_key"] == o["key"] and o["row_keys"] == [r["key"]]
    assert o["signals"] == {"workaround": None} and r["last_new_review_at"] == "t1"
    assert get_ungrouped_findings(3, db_path=db) == []


def test_saving_again_updates_rows_and_deletes_removed_people(db):
    fid = add_finding(db)
    save_grouping_state(3, new_state(fid), removed_opportunity_ids=[], db_path=db)
    state = get_grouping_state(3, db_path=db)
    fid2 = add_finding(db, reviews=("s2",))
    r = state["rows"][0]
    r.update(name="renamed", finding_ids=[fid, fid2], review_ids=["s1", "s2"], opportunity_key="o99")
    old = state["opportunities"][0]
    replacement = {**old, "key": "o99", "id": None, "name": "new person", "row_keys": [r["key"]]}
    save_grouping_state(3, {"rows": [r], "opportunities": [replacement]},
                        removed_opportunity_ids=[old["id"]], db_path=db)
    after = get_grouping_state(3, db_path=db)
    assert [o["name"] for o in after["opportunities"]] == ["new person"]
    assert after["rows"][0]["name"] == "renamed" and after["rows"][0]["finding_ids"] == [fid, fid2]
    assert after["rows"][0]["opportunity_key"] == after["opportunities"][0]["key"]


def test_a_hidden_row_and_opportunity_keep_their_zero_scores(db):
    # Score 0 means "hidden" on the 0-4 scale: it must come back as 0, not None.
    fid = add_finding(db)
    state = new_state(fid)
    state["rows"][0]["score"] = 0
    state["opportunities"][0].update(score=0, display_score=0)
    save_grouping_state(3, state, removed_opportunity_ids=[], db_path=db)
    after = get_grouping_state(3, db_path=db)
    [r], [o] = after["rows"], after["opportunities"]
    assert r["score"] == 0 and o["score"] == 0 and o["display_score"] == 0


# --- helpers for the tests below -------------------------------------------------

def sql(db, query, params=()):
    """Run a query on its own connection, committing it (so writes made here stick)."""
    with closing(sqlite3.connect(db)) as conn, conn:
        return conn.execute(query, params).fetchall()


def count(db, table, loop_id=None):
    if loop_id is None:
        return sql(db, f"SELECT COUNT(*) FROM {table}")[0][0]
    return sql(db, f"SELECT COUNT(*) FROM {table} WHERE loop_id = ?", (loop_id,))[0][0]


def dangling_people(db):
    """Rows pointing at an opportunity that doesn't exist."""
    return sql(db, "SELECT id FROM app_people WHERE opportunity_id IS NOT NULL "
                   "AND opportunity_id NOT IN (SELECT id FROM opportunities)")


def person(row_keys, key="new", score=3, name="people who feel judged about their weight"):
    return {"opportunity_key": key, "row_keys": row_keys, "name": name, "description": "d",
            "hard_to_fix": {"test": "different_user", "why": "w"}, "workaround": None, "pay_or_switch": None,
            "intensity": "q", "counter_evidence": None, "score": score, "rationale": "r"}


def planned_row(key, finding_ids, score=3, name="people who feel judged about their weight"):
    return {"key": key, "finding_ids": finding_ids, "name": name, "description": "d", "score": score,
            "rationale": "r"}


def row_with(state, finding_id):
    return next(r for r in state["rows"] if finding_id in r["finding_ids"])


# --- overlapping saves fail instead of corrupting ---------------------------------

def test_a_stale_second_save_fails_and_leaves_the_first_save_intact(db):
    f1 = add_finding(db, reviews=("s1", "s2"))
    f2 = add_finding(db, app_id="2", app_name="MyFitnessPal", reviews=("s3", "s4"))
    start = get_grouping_state(3, db_path=db)
    findings = get_ungrouped_findings(3, db_path=db)
    plan = {"rows": [planned_row("new-1", [f1]), planned_row("new-2", [f2])],
            "people": [person(["new-1", "new-2"], score=4)]}
    first, removed = apply_match(start, findings, plan, now="t1")
    second, _ = apply_match(start, findings, plan, now="t2")  # built from the same stale start
    save_grouping_state(3, first, removed, db_path=db)
    before = get_grouping_state(3, db_path=db)

    with pytest.raises(sqlite3.IntegrityError):
        save_grouping_state(3, second, removed, db_path=db)

    assert get_grouping_state(3, db_path=db) == before
    assert count(db, "app_people") == 2 and count(db, "opportunities") == 1
    assert count(db, "app_people_findings") == 2
    assert dangling_people(db) == []


def test_saving_a_row_that_already_has_its_links_does_not_fail(db):
    fid = add_finding(db)
    save_grouping_state(3, new_state(fid), removed_opportunity_ids=[], db_path=db)
    state = get_grouping_state(3, db_path=db)
    save_grouping_state(3, state, removed_opportunity_ids=[], db_path=db)  # same links again
    assert get_grouping_state(3, db_path=db) == state


# --- deleted findings, and starting clean -----------------------------------------

def test_a_deleted_finding_drops_out_of_its_row(db):
    f1 = add_finding(db, reviews=("s1",))
    f2 = add_finding(db, reviews=("s2",))
    state = new_state(f1)
    state["rows"][0].update(finding_ids=[f1, f2], review_ids=["s1", "s2"])
    save_grouping_state(3, state, removed_opportunity_ids=[], db_path=db)
    assert get_grouping_state(3, db_path=db)["rows"][0]["review_ids"] == ["s1", "s2"]

    sql(db, "DELETE FROM findings WHERE id = ?", (f2,))  # leaves its link and its review links behind
    assert count(db, "app_people_findings") == 2
    [r] = get_grouping_state(3, db_path=db)["rows"]
    assert r["finding_ids"] == [f1] and r["review_ids"] == ["s1"]
    assert get_ungrouped_findings(3, db_path=db) == []


def test_reset_grouping_empties_only_that_loop(db):
    f3 = add_finding(db, loop_id=3)
    f9 = add_finding(db, loop_id=9)
    save_grouping_state(3, new_state(f3), removed_opportunity_ids=[], db_path=db)
    save_grouping_state(9, new_state(f9), removed_opportunity_ids=[], db_path=db)
    other_loop = get_grouping_state(9, db_path=db)

    reset_grouping(3, db_path=db)

    assert get_grouping_state(3, db_path=db) == {"rows": [], "opportunities": []}
    assert get_grouping_state(9, db_path=db) == other_loop
    assert count(db, "app_people_findings") == 1  # loop 9's link is still there
    assert [f["id"] for f in get_ungrouped_findings(3, db_path=db)] == [f3]
    assert get_ungrouped_findings(9, db_path=db) == []
    reset_grouping(3, db_path=db)  # nothing left to delete is fine


# --- a loop can only save its own ids -----------------------------------------------

def test_a_save_cannot_touch_another_loops_rows_or_opportunities(db):
    f9 = add_finding(db, loop_id=9)
    save_grouping_state(9, new_state(f9), removed_opportunity_ids=[], db_path=db)
    other_loop = get_grouping_state(9, db_path=db)
    [other_opp] = other_loop["opportunities"]
    [other_row] = other_loop["rows"]

    # Asking loop 3 to delete loop 9's opportunity does nothing.
    save_grouping_state(3, {"rows": [], "opportunities": []}, removed_opportunity_ids=[other_opp["id"]],
                        db_path=db)
    assert get_grouping_state(9, db_path=db) == other_loop

    # Updating loop 9's opportunity or row from loop 3 fails and saves nothing.
    hijack_opp = {"rows": [], "opportunities": [{**other_opp, "name": "hijacked"}]}
    with pytest.raises(ValueError, match="not in loop 3"):
        save_grouping_state(3, hijack_opp, removed_opportunity_ids=[], db_path=db)
    hijack_row = {"rows": [{**other_row, "name": "hijacked"}], "opportunities": []}
    with pytest.raises(ValueError, match="not in loop 3"):
        save_grouping_state(3, hijack_row, removed_opportunity_ids=[], db_path=db)
    assert get_grouping_state(9, db_path=db) == other_loop
    assert get_grouping_state(3, db_path=db) == {"rows": [], "opportunities": []}


# --- evidence quotes are read forgivingly -------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    (None, []), ("", []), ("not json", []), ("[", []), ('{"q": 1}', []), ("42", []), ("null", []), ('""', []),
    ('"a lone quote"', ["a lone quote"]), ('["a", "b"]', ["a", "b"]),
])
def test_parse_quotes(raw, expected):
    assert _parse_quotes(raw) == expected


def test_a_finding_with_unreadable_quotes_still_comes_back(db):
    fid = add_finding(db, quotes="not json")
    [f] = get_ungrouped_findings(3, db_path=db)
    assert f["id"] == fid and f["evidence_quotes"] == []


# --- the whole thing through the real matcher ---------------------------------------

def test_two_runs_through_apply_match_save_and_reload(db):
    # Another loop's grouping, to prove nothing here touches it.
    other = add_finding(db, loop_id=9, reviews=("x1",))
    save_grouping_state(9, new_state(other), removed_opportunity_ids=[], db_path=db)
    other_loop = get_grouping_state(9, db_path=db)

    # Run 1: one person in two apps, and a second person in the first app.
    f1 = add_finding(db, app_id="1", app_name="BitePal", reviews=("s1", "s2"))
    f2 = add_finding(db, app_id="2", app_name="MyFitnessPal", reviews=("s3", "s4"))
    f3 = add_finding(db, app_id="1", app_name="BitePal", reviews=("s5", "s6"))
    findings = get_ungrouped_findings(3, db_path=db)
    assert [f["id"] for f in findings] == [f1, f2, f3]
    plan = {"rows": [planned_row("new-1", [f1]), planned_row("new-2", [f2]), planned_row("new-3", [f3])],
            "people": [person(["new-1", "new-2"], score=4), person(["new-3"], score=2, name="a second need")]}
    state, removed = apply_match(get_grouping_state(3, db_path=db), findings, plan, now="t1")
    assert removed == []
    save_grouping_state(3, state, removed, db_path=db)

    state = get_grouping_state(3, db_path=db)
    assert len(state["rows"]) == 3 and len(state["opportunities"]) == 2
    a1, a2, b = row_with(state, f1), row_with(state, f2), row_with(state, f3)
    shared = next(o for o in state["opportunities"] if o["score"] == 4)
    alone = next(o for o in state["opportunities"] if o["score"] == 2)
    assert shared["row_keys"] == [a1["key"], a2["key"]] and shared["display_score"] == 5  # a 4 in two apps
    assert alone["row_keys"] == [b["key"]]
    assert [r["opportunity_key"] for r in (a1, a2, b)] == [shared["key"], shared["key"], alone["key"]]
    assert a1["review_ids"] == ["s1", "s2"] and a1["last_new_review_at"] == "t1"

    # The user opens a row in the dashboard: seen_at is set in SQL, after the state above was loaded.
    sql(db, "UPDATE app_people SET seen_at = 'opened' WHERE id = ?", (a1["id"],))
    old_alone_id = alone["id"]

    # Run 2: a new finding joins an existing row, and a saved row moves to a new person.
    f4 = add_finding(db, app_id="1", app_name="BitePal", reviews=("s7",))
    findings = get_ungrouped_findings(3, db_path=db)
    assert [f["id"] for f in findings] == [f4]
    plan = {"rows": [planned_row(a1["key"], [f4])],
            "people": [person([a1["key"], a2["key"]], key=shared["key"], score=4),
                       person([b["key"]], key="new", score=1, name="a different need")]}
    state2, removed = apply_match(state, findings, plan, now="t2")
    assert removed == [old_alone_id]  # the person b left is now empty
    save_grouping_state(3, state2, removed, db_path=db)

    after = get_grouping_state(3, db_path=db)
    assert len(after["rows"]) == 3 and len(after["opportunities"]) == 2
    assert old_alone_id not in {o["id"] for o in after["opportunities"]}
    assert shared["id"] in {o["id"] for o in after["opportunities"]}  # kept, same id
    assert row_with(after, f1)["finding_ids"] == [f1, f4]
    assert row_with(after, f2)["finding_ids"] == [f2] and row_with(after, f3)["finding_ids"] == [f3]
    assert row_with(after, f1)["review_ids"] == ["s1", "s2", "s7"]
    assert row_with(after, f1)["last_new_review_at"] == "t2" and row_with(after, f2)["last_new_review_at"] == "t1"
    moved = row_with(after, f3)
    assert moved["opportunity_key"] != alone["key"]
    new_person = next(o for o in after["opportunities"] if o["key"] == moved["opportunity_key"])
    assert new_person["name"] == "a different need" and new_person["row_keys"] == [moved["key"]]
    assert next(o for o in after["opportunities"] if o["id"] == shared["id"])["row_keys"] == [
        row_with(after, f1)["key"], row_with(after, f2)["key"]]
    assert dangling_people(db) == []
    assert get_ungrouped_findings(3, db_path=db) == []

    # seen_at was set outside the saved state, and the save did not undo it.
    assert row_with(after, f1)["seen_at"] == "opened" and row_with(after, f2)["seen_at"] is None
    # Nothing from the other loop moved.
    assert get_grouping_state(9, db_path=db) == other_loop
    assert count(db, "app_people", 9) == 1 and count(db, "opportunities", 9) == 1
    assert count(db, "app_people", 3) == 3 and count(db, "opportunities", 3) == 2


def test_a_save_drops_opportunities_no_row_points_at(db):
    fid = add_finding(db)
    save_grouping_state(3, new_state(fid), removed_opportunity_ids=[], db_path=db)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO opportunities (loop_id, name, description) VALUES (3, 'orphan', 'd')")
    state = get_grouping_state(3, db_path=db)
    save_grouping_state(3, state, removed_opportunity_ids=[], db_path=db)
    assert [o["name"] for o in get_grouping_state(3, db_path=db)["opportunities"]] == ["people who feel judged"]
