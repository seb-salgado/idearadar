"""Starting a loop without the chat: the loop, its Activity line and its first run, or nothing."""
import json
import sqlite3

import pytest

from backend import api, runs, storage as s
from tests.test_agent_run import db, stubbed, make_loop, SUPPCO, YUKA
from tests.test_loop_reads import limits
from tests.test_run_actions import client, plan, card_url, race

URL = "/api/loops/start"


def app(app_id, name="Yuka"):
    return {"id": app_id, "name": name, "icon_url": "a.png"}


def body(**changes):
    return {"name": "Food", "category": "food", "apps": [app(YUKA), app(SUPPCO, "SuppCo")],
            "limits": limits(100), "schedule": "off", "price_usd": 0.46, **changes}


def saved(db):
    with s.get_connection(db) as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("loops", "loop_events", "runs", "run_app_results")}


def test_creates_loop_event_and_run_together(client):
    answer = client.post(URL, json=body(name="  Food ", category=" food ", schedule="weekly"))
    assert answer.status_code == 200
    run = answer.json()
    loop, = s.get_loops()
    assert (loop["name"], loop["category"], loop["curated_apps"]) == ("Food", "food", [YUKA, SUPPCO])
    assert loop["app_names"] == {YUKA: "Yuka", SUPPCO: "SuppCo"} and loop["app_icons"][YUKA] == "a.png"
    assert loop["limits"] == limits(100)
    assert loop["schedule_enabled"] and loop["schedule_interval"] == "weekly"
    event, = s.get_loop_events(loop["id"])
    assert (event["what"], event["chat_id"]) == ("created", None)
    assert run == runs.get(run["id"])
    assert (run["loop_id"], run["trigger"], run["scope"], run["chat"], run["state"]) == (
        loop["id"], "button", "full", None, "starting")
    assert [a["app_id"] for a in run["apps"]] == [YUKA, SUPPCO]
    assert client.launches == [run["id"]]


def test_repeated_apps_count_once(client):
    run = client.post(URL, json=body(apps=[app(YUKA)] * 9, price_usd=.28)).json()
    assert [a["app_id"] for a in run["apps"]] == [YUKA]
    assert s.get_loops()[0]["curated_apps"] == [YUKA]


@pytest.mark.parametrize("changes, status, code", [
    ({"name": " SUPPLEMENTS "}, 409, "name_taken"),
    ({"price_usd": 0.45}, 409, "price_changed"),
    ({"price_usd": None}, 422, "invalid_price"),
    ({"price_usd": "0.46"}, 422, "invalid_price"),
    ({"apps": [app(str(n)) for n in range(1, 10)], "price_usd": 9}, 409, "loop_full"),
    ({"apps": []}, 422, "no_apps"),
    ({"limits": limits(7)}, 422, "invalid_limits"),
    ({"limits": {**limits(100), "max_stars": 6}}, 422, "invalid_limits"),
    ({"limits": None}, 422, "invalid_limits"),
    ({"schedule": "daily"}, 422, "invalid_schedule"),
    ({"schedule": ""}, 422, "invalid_schedule"),
    ({"name": "  "}, 422, "invalid_loop"),
    ({"category": " "}, 422, "invalid_loop"),
    ({"apps": [app("12a")]}, 422, "invalid_loop"),
    ({"apps": [app("²")]}, 422, "invalid_loop"),
    ({"apps": [app(YUKA, " ")]}, 422, "invalid_loop"),
])
def test_refusal_leaves_nothing_and_names_no_loop(client, db, changes, status, code):
    make_loop()
    before = saved(db)
    answer = client.post(URL, json=body(**changes))
    detail = answer.json()["detail"]
    assert (answer.status_code, detail["code"]) == (status, code)
    assert detail["message"] and detail["loop_id"] is None and detail["run_id"] is None
    if code == "price_changed":
        assert detail["price_usd"] == 0.46
    assert saved(db) == before and client.launches == []


@pytest.mark.parametrize("changes", [
    {"name": "\ud800"}, {"category": "a\ud800"}, {"apps": [app(YUKA, "\ud800")]},
    {"apps": [{**app(YUKA), "icon_url": "\ud800"}]},
    {"name": "a" * 101}, {"category": "a" * 101}, {"apps": [app(YUKA, "a" * 301)]},
    {"apps": [app("1" * 21)]}, {"apps": [{**app(YUKA), "icon_url": "a" * 2001}]},
])
def test_text_that_cannot_be_saved_or_is_too_long(client, db, changes):
    before = saved(db)
    # As a browser sends it: httpx itself can't write half a character.
    answer = client.post(URL, content=json.dumps(body(**changes)), headers={"Content-Type": "application/json"})
    detail = answer.json()["detail"]
    assert (answer.status_code, detail["code"], detail["loop_id"]) == (422, "invalid_loop", None)
    assert saved(db) == before and client.launches == []


def test_longest_name_and_category_fit(client):
    assert client.post(URL, json=body(name=" " + "é" * 100, category="a" * 100)).status_code == 200


def test_a_dead_run_does_not_block_a_new_loop(client, db):
    dead = client.post(f"/api/loops/{make_loop()}/run").json()
    with s.get_connection(db) as conn:
        conn.execute("UPDATE runs SET heartbeat_at='2025-01-01T00:00:00+00:00'")
    assert client.post(URL, json=body()).status_code == 200
    assert runs.get(dead["id"])["state"] == "interrupted"


def test_another_run_names_the_other_loop(client, db):
    other = make_loop()
    going = client.post(f"/api/loops/{other}/run").json()
    before = saved(db)
    answer = client.post(URL, json=body())
    detail = answer.json()["detail"]
    assert (answer.status_code, detail["code"]) == (409, "another_run")
    assert (detail["loop_id"], detail["run_id"]) == (other, going["id"])
    assert detail["message"] == "Supplements is running. Start this when it's done."
    assert saved(db) == before and client.launches == [going["id"]]


def test_chat_card_refusal_names_no_rolled_back_loop(client):
    detail = client.post(card_url(client, plan()), json={"price_usd": .1}).json()["detail"]
    assert (detail["code"], detail["loop_id"], detail["price_usd"]) == ("price_changed", None, .28)
    card = detail["chat"]["turns"][0]["cards"][0]
    assert (card["state"], card["loop_id"]) == ("open", None) and s.get_loops() == []


def test_launches_only_after_commit(client, db, monkeypatch):
    seen = []

    def worker(run_id):
        with sqlite3.connect(db, timeout=0) as conn:
            conn.execute("BEGIN IMMEDIATE")    # Fails while the request still writes.
            seen.append(conn.execute("SELECT l.name FROM runs r JOIN loops l ON l.id=r.loop_id WHERE r.run_id=?",
                                     (run_id,)).fetchone())
    monkeypatch.setattr(api, "_start_run", worker)
    run = client.post(URL, json=body()).json()
    assert seen == [("Food",)] and run["state"] == "starting"


def test_failed_launch_keeps_the_loop(client, monkeypatch):
    def broken(run_id):
        raise OSError("no process")
    monkeypatch.setattr(api, "_start_run", broken)
    answer = client.post(URL, json=body())
    run = answer.json()
    assert answer.status_code == 200
    assert (run["state"], run["error"]["code"]) == ("interrupted", "launch_failed")
    loop, = s.get_loops()
    assert loop["id"] == run["loop_id"]


def test_two_identical_requests_make_one_loop(client):
    answers = race(*[lambda: client.post(URL, json=body())] * 2)
    first, second = sorted(answers, key=lambda a: a.status_code)
    assert (first.status_code, second.status_code) == (200, 409)
    assert second.json()["detail"]["code"] == "name_taken"
    assert len(s.get_loops()) == 1 and client.launches == [first.json()["id"]]


def test_defaults_without_any_loop(client):
    answer = client.get("/api/loops/defaults")
    assert (answer.status_code, answer.json()) == (200, {"limits": limits(100)})
