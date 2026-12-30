"""The Activity tab: the history of a loop's runs, and what the user does to its apps."""
import json
import sqlite3
import sys

import pytest
from fastapi.testclient import TestClient

import backend.storage as storage
from backend.activity import get_activity, opening
from backend.agent import blocked_apps, build_run_config, next_agent_state

A, B, C = "111", "222", "333"


def init(path):
    storage.init_db(path)
    storage.migrate_v2(path)
    storage.init_findings_db(path)
    storage.init_runs_db(path)
    storage.init_loops_db(path)
    storage.migrate_loop_id_columns(path)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    init(path)
    monkeypatch.setattr(storage, "DB_PATH", path)
    return path


@pytest.fixture
def client(db):
    from backend.api import app
    return TestClient(app)


def make_loop(apps=(A, B), **state):
    return storage.create_loop({"name": "Sleep", "category": "sleep", "curated_apps": list(apps),
                                "app_names": {a: f"App {a}" for a in apps}, "agent_state": state})


def make_run(loop_id, run_id="2026-01-01T00:00:00+00:00", log="Starting scrape...\n90 raw reviews fetched", apps=(), **end):
    storage.create_run(run_id, run_id, loop_id=loop_id)
    storage.append_run_log(run_id, log)
    for app_id, reviews, findings in apps:
        storage.save_run_app_result({"run_id": run_id, "app_id": app_id, "app_name": f"App {app_id}",
                                     "reviews_scraped": reviews, "reviews_passed": reviews, "findings_count": findings,
                                     "status": "ok", "error_message": None, "scraped_at": run_id, "loop_id": loop_id})
    storage.finish_run(run_id, **{"status": "done", "findings_count": sum(a[2] for a in apps), **end})
    return run_id


def make_finding(loop_id, run_id, app_id=A, need="a need", score=3, reviews=()):
    fid = storage.save_finding({"run_id": run_id, "app_name": f"App {app_id}", "app_id": app_id, "domain": "sleep",
                                "need": need, "description": "d", "evidence_quotes": '["q"]', "frequency": 1,
                                "scraped_at": run_id, "loop_id": loop_id, "opportunity_score": score})
    for source_id in reviews:
        storage.save_raw_review({"source_id": source_id, "url": f"https://x/id{app_id}", "body": "b", "star_rating": 1,
                                 "post_created_at": "2026-01-01"}, True, run_id, loop_id=loop_id)
    storage.save_finding_reviews(fid, list(reviews))
    return fid


def make_row(db, loop_id, finding_ids, app_id=A, name="a row", score=3, into=None):
    """A row in an app, under a merged finding of its own or `into` one. Returns the merged finding's id."""
    with sqlite3.connect(db) as conn:
        oid = into or conn.execute("INSERT INTO opportunities (loop_id, name, description, score, display_score) "
                                   "VALUES (?, ?, 'd', ?, ?)", (loop_id, name, score, score)).lastrowid
        pid = conn.execute("INSERT INTO app_people (loop_id, app_id, app_name, name, description, score, "
                           "opportunity_id) VALUES (?, ?, 'x', ?, 'd', ?, ?)",
                           (loop_id, app_id, name, score, oid)).lastrowid
        conn.executemany("INSERT INTO app_people_findings VALUES (?, ?)", [(pid, f) for f in finding_ids])
    return oid


def activity(loop_id):
    return get_activity(storage.get_loop(loop_id))


# --- runs ---

def test_a_run_lists_the_findings_the_table_holds_once_each(db):
    loop_id = make_loop()
    run_id = make_run(loop_id, apps=[(A, 12, 2), (B, 5, 1)])
    merged = [make_finding(loop_id, run_id), make_finding(loop_id, run_id)]
    hidden = make_finding(loop_id, run_id, B, score=0)
    row = make_row(db, loop_id, merged, name="cut back without shame")
    make_row(db, loop_id, [hidden], B, score=0)
    run = activity(loop_id)["runs"][0]
    assert run["findings"] == [{"finding_id": row, "detail": None, "name": "cut back without shame", "description": "d", "score": 3,
                                "apps": [{"app_id": A, "app_name": "App 111"}]}]
    assert run["findings_count"] == 1
    assert [(a["app_id"], a["reviews"], a["findings"]) for a in run["apps"]] == [(A, 12, 1), (B, 5, 0)]
    assert (run["kind"], run["fetched"], run["reviews"]) == ("scrape", 90, 17)


def test_a_finding_in_two_apps_is_listed_once_and_counts_for_both(db):
    loop_id = make_loop()
    first = make_run(loop_id, "2026-01-01", apps=[(A, 12, 1), (B, 5, 1)])
    later = make_run(loop_id, "2026-01-08", apps=[(A, 3, 1)])
    merged = make_row(db, loop_id, [make_finding(loop_id, first), make_finding(loop_id, later)])
    make_row(db, loop_id, [make_finding(loop_id, first, B)], B, into=merged)
    data = activity(loop_id)
    new, old = data["runs"]
    assert [(f["finding_id"], [a["app_id"] for a in f["apps"]]) for f in old["findings"]] == [(merged, [A, B])]
    assert old["findings_count"] == 1
    assert {a["app_id"]: a["findings"] for a in old["apps"]} == {A: 1, B: 1}
    # The later run found it in one app only.
    assert [a["app_id"] for a in new["findings"][0]["apps"]] == [A]
    assert [a["findings"] for a in data["apps"]] == [1, 1]


def test_an_old_run_has_no_fetched_count_per_app(db):
    loop_id = make_loop()
    make_run(loop_id, apps=[(A, 12, 0)])
    assert activity(loop_id)["runs"][0]["apps"][0]["fetched"] is None


def test_a_run_keeps_its_log_and_what_each_app_gave_before_merging(db):
    loop_id = make_loop()
    log = "Starting scrape...\n90 raw reviews fetched\nFatal error: Client error\nFor more information check: x\n\n"
    run_id = make_run(loop_id, log=log, apps=[(A, 12, 2)])
    make_row(db, loop_id, [make_finding(loop_id, run_id), make_finding(loop_id, run_id)])
    run, = activity(loop_id)["runs"]
    assert run["log_lines"] == log.strip().split("\n")
    assert [(a["found"], a["findings"]) for a in run["apps"]] == [(2, 1)]


def test_the_fetched_counts_add_up_to_the_total(db):
    # C's reviews were all too old or too short, so the run has no result for it.
    loop_id = make_loop(apps=(A, B, C))
    run_id = make_run(loop_id, apps=[(A, 12, 0), (B, 0, 0)])
    storage.save_run_fetched(run_id, {A: 50, B: 30, C: 10})
    run = activity(loop_id)["runs"][0]
    assert [(a["name"], a["fetched"], a["reviews"]) for a in run["apps"]] == [
        ("App 111", 50, 12), ("App 222", 30, 0), ("App 333", 10, 0)]
    assert sum(a["fetched"] for a in run["apps"]) == run["fetched"]


def test_a_finding_in_no_row_carries_its_own_details(db):
    loop_id = make_loop()
    run_id = make_run(loop_id, apps=[(A, 1, 1)])
    fid = make_finding(loop_id, run_id, reviews=["r1", "r2"])
    found, = activity(loop_id)["runs"][0]["findings"]
    assert found["finding_id"] is None
    assert found["detail"]["id"] == -fid
    assert found["detail"]["review_count"] == 2
    assert found["detail"]["apps"][0]["evidence_quotes"] == ["q"]


def test_a_run_whose_findings_are_gone_keeps_its_count(db):
    loop_id = make_loop()
    make_run(loop_id, apps=[(A, 10, 4)])
    run = activity(loop_id)["runs"][0]
    assert (run["findings_count"], run["findings"], run["apps"][0]["findings"]) == (4, [], 4)


def test_a_reread_is_told_apart_and_a_running_run_is_left_out(db):
    loop_id = make_loop()
    make_run(loop_id, log="Re-reading stored reviews...\nGrouped 5 findings by person on resume")
    storage.create_run("2026-02-01", "2026-02-01", loop_id=loop_id)
    run, = activity(loop_id)["runs"]
    assert (run["kind"], run["fetched"], run["grouped"], run["grouping_problem"]) == ("reread", None, 5, "resumed")


def test_runs_come_newest_first_and_only_from_this_loop(db):
    loop_id, other = make_loop(), storage.create_loop({"name": "Other"})
    make_run(loop_id, "2026-01-01")
    make_run(loop_id, "2026-01-08", log="Grouping failed (1 in a row), will retry next run: x", status="error",
             error_message="boom")
    make_run(other, "2026-01-09")
    runs = activity(loop_id)["runs"]
    assert [r["run_id"] for r in runs] == ["2026-01-08", "2026-01-01"]
    assert (runs[0]["error_message"], runs[0]["grouping_problem"]) == ("boom", "failed")


@pytest.mark.parametrize("notes, shown", [
    ("Run summary: A quiet run, 3.5 a day. Three apps gave nothing.\n\nCal AI: 0", "A quiet run, 3.5 a day."),
    ("Run 2026-12-17: A strong run. More.", "A strong run."),
    ("Running apps did well.", "Running apps did well."),
    ("  ", None), (None, None),
])
def test_only_the_notes_opening_is_shown(notes, shown):
    assert opening(notes) == shown


def test_old_notes_go_to_the_run_that_wrote_them(tmp_path):
    path = tmp_path / "old.db"
    init(path)
    loop_id = storage.create_loop({"name": "x", "agent_state": {"observations": "N", "last_run": "2026-01-02T05"}}, path)
    for start, end in (("2026-01-01T00", "2026-01-01T09"), ("2026-01-02T00", "2026-01-02T09")):
        storage.create_run(start, start, path, loop_id)
        storage.finish_run(start, "done", finished_at=end, db_path=path)
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE runs DROP COLUMN notes")
    storage.init_runs_db(path)
    assert [r["notes"] for r in storage.get_run_history(loop_id, path)] == ["N", None]


# --- findings a re-read replaced ---

def test_archived_findings_stay_with_their_run_and_nowhere_else(db):
    loop_id = make_loop()
    run_id = make_run(loop_id, apps=[(A, 2, 1)])
    fid = make_finding(loop_id, run_id, need="old need", reviews=["r1"])
    assert storage.archive_findings(loop_id) == 1
    assert storage.get_findings(loop_id=loop_id) == []
    assert storage.get_ungrouped_findings(loop_id) == []
    found, = activity(loop_id)["runs"][0]["findings"]
    assert (found["name"], found["detail"]["id"]) == ("old need", -fid)
    assert [r["source_id"] for r in found["detail"]["apps"][0]["source_reviews"]] == ["r1"]


def test_deleting_a_loop_deletes_its_history(db):
    loop_id = make_loop()
    make_finding(loop_id, make_run(loop_id), reviews=["r1"])
    storage.archive_findings(loop_id)
    storage.add_loop_change(loop_id, "removed", A, "App", {})
    storage.delete_loop(loop_id)
    with sqlite3.connect(db) as conn:
        for table in ("past_findings", "loop_changes", "raw_reviews"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table


# --- the user's changes to the apps ---

def post(client, action, loop_id, **body):
    return client.post(f"/api/apps/{action}?loop_id={loop_id}", json=body)


def state_of(loop_id):
    loop = storage.get_loop(loop_id)
    return loop["curated_apps"], {k: v for k, v in loop["agent_state"].items() if v}


@pytest.mark.parametrize("action, body, what", [
    ("remove", {"id": A}, "removed"),
    ("dismiss", {"id": C}, "declined"),
    ("add", {"id": "444", "name": "New"}, "added"),
    ("add", {"id": C, "name": "C"}, "added"),
    ("restore", {"id": "999"}, "restored"),
    ("add", {"id": "999", "name": "Old"}, "restored"),
])
def test_each_change_is_remembered_and_undo_puts_everything_back(client, action, body, what):
    loop_id = make_loop(apps_to_try_next=[{"id": C, "name": "C"}, {"id": "5", "name": "E"}], excluded_apps=["999", "998"],
                        consecutive_low_signal={A: {"name": "x", "count": 2}})
    before = state_of(loop_id)
    change_id = post(client, action, loop_id, **body).json()["change_id"]
    change, = activity(loop_id)["changes"]
    assert (change["id"], change["what"], change["app_id"]) == (change_id, what, body["id"])
    assert state_of(loop_id) != before
    assert post(client, "undo", loop_id, change_id=change_id).status_code == 200
    after = state_of(loop_id)
    assert after[0] == before[0]
    assert {k: sorted(v, key=str) if isinstance(v, list) else v for k, v in after[1].items()} \
        == {k: sorted(v, key=str) if isinstance(v, list) else v for k, v in before[1].items()}
    assert activity(loop_id)["changes"] == []


def test_undo_leaves_what_a_run_did_meanwhile(client):
    loop_id = make_loop()
    change_id = post(client, "remove", loop_id, id=A).json()["change_id"]
    storage.update_loop(loop_id, curated_apps=[B, C])
    post(client, "undo", loop_id, change_id=change_id)
    assert storage.get_loop(loop_id)["curated_apps"] == [A, B, C]


def test_only_the_last_change_can_be_undone(client):
    loop_id = make_loop()
    first = post(client, "remove", loop_id, id=A).json()["change_id"]
    post(client, "remove", loop_id, id=B)
    assert post(client, "undo", loop_id, change_id=first).status_code == 409


def test_a_change_that_changes_nothing_is_not_remembered(client):
    loop_id = make_loop()
    assert post(client, "add", loop_id, id=A, name="A").json()["change_id"] is None
    assert activity(loop_id)["changes"] == []


def test_a_full_loop_takes_no_more_apps(client):
    loop_id = make_loop([str(n) for n in range(storage.MAX_APPS_PER_LOOP)], excluded_apps=["99"])
    assert post(client, "add", loop_id, id="77", name="x").status_code == 409
    assert post(client, "restore", loop_id, id="99").status_code == 409
    removed = post(client, "remove", loop_id, id="0").json()["change_id"]
    storage.update_loop(loop_id, curated_apps=[str(n) for n in range(1, 9)])  # a run filled the place
    assert post(client, "undo", loop_id, change_id=removed).status_code == 409


def test_the_apps_come_with_their_names(client):
    loop_id = make_loop(apps_to_try_next=[{"id": C, "name": "Suggested"}], excluded_apps=["999"])
    post(client, "remove", loop_id, id=A)
    now = client.get(f"/api/activity?loop_id={loop_id}").json()
    assert [a["name"] for a in now["apps"]] == ["App 222"]
    suggested = client.get(f"/api/apps/suggested?loop_id={loop_id}").json()
    assert [(a["name"], a["reason"], a["reviews"]) for a in suggested] == [("Suggested", None, [])]
    assert [a["name"] for a in now["removed"]] == ["App 111", "999"]
    assert now["app_limit"] == 8


def test_app_search(client, monkeypatch):
    import backend.api as api
    monkeypatch.setattr(api, "search_apps", lambda q: [{"id": "1", "name": q}])
    assert client.get("/api/appstore/search?q= noom ").json() == [{"id": "1", "name": "noom"}]
    assert client.get("/api/appstore/search?q= ").json() == []

    def down(q):
        raise RuntimeError("no network")
    monkeypatch.setattr(api, "search_apps", down)
    assert client.get("/api/appstore/search?q=noom").status_code == 502


# --- the agent ---

def test_a_declined_app_is_never_suggested_or_added_again():
    state = {"excluded_apps": [A], "declined_apps": [B]}
    assert blocked_apps(state) == {A, B}
    loop = {"curated_apps": [], "agent_state": state}
    later = next_agent_state(loop, [], observations="", apps_to_try_next=[{"id": B}, {"id": C}], last_run="t")
    assert [a["id"] for a in later["apps_to_try_next"]] == [C]
    assert loop["curated_apps"] == []


def test_the_prompt_does_not_see_declined_apps():
    assert "declined_apps" not in build_run_config({"agent_state": {"declined_apps": [A]}}, {})["agent_state"]


def test_suggestions_stay_queued_even_with_room():
    seven = [str(n) for n in range(1, 8)]
    queue = [{"id": "8", "name": "H"}, "1", "not-an-id", {"id": "9", "name": "I"}, "9"]
    loop = {"curated_apps": seven}
    state = next_agent_state(loop, [], observations="", apps_to_try_next=queue, last_run="t")
    assert state["apps_to_try_next"] == [{"id": "8", "name": "H"}, {"id": "9", "name": "I"}]
    assert loop["curated_apps"] == seven


def test_suggestions_never_shrink_a_loop_over_the_limit():
    nine = [str(n) for n in range(1, 10)]
    loop = {"curated_apps": nine, "agent_state": {"apps_to_try_next": [{"id": "40", "name": "D"}]}}
    assert build_run_config(loop, {})["appstore"]["curated_lists"]["supplements"] == nine
