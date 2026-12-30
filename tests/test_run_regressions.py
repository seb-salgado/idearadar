import sqlite3
from threading import Event
from unittest.mock import Mock

import pytest

from backend import agent, api, appstore_scraper as scraper, cards, runs, storage as s
from tests.test_agent_run import db, stubbed, make_loop, review, YUKA, NEED, REVIEW_TIME
from tests.test_appstore_scraper import make_mock_response, review_entries
from tests.test_loop_reads import limits
from tests.test_run_actions import client, plan
from tests.test_runs_migration import old


def proposals(*loops, run=False):
    edits = []
    for i, loop in enumerate(loops):
        changes = [{"kind": "run"}] if run else [
            {"kind": "add", "app": {"id": str(i), "name": "New", "icon_url": None}}]
        edits.append(dict(loop_id=loop, loop_name=s.get_loop(loop)["name"], changes=changes, base_revision=1))
    cid = s.create_chat("Test", [dict(kind="assistant", text="OK", edits=edits)])
    return f"/api/chats/{cid}/actions/"


@pytest.mark.parametrize("delete", [False, True])
def test_read_now_is_bound_to_the_approved_addition(client, delete):
    first, second = make_loop(), s.create_loop({"name": "Other"})
    url = proposals(first, second)
    client.post(url + "c_0_0")
    turns = client.post(url + "c_0_1").json()["turns"]
    if delete:
        client.delete(f"/api/loops/{first}")
        offers = [t for t in s.get_chats()[0]["turns"] if t.get("choices")]
        assert [[c["used"] for c in t["choices"]] for t in offers] == [[True, True], [False, False]]
    client.post(url + turns[-1]["choices"][0]["action_id"])
    run = runs.get(client.launches[0])
    assert run["loop_id"] == second and [a["app_id"] for a in run["apps"]] == ["1"]


def test_timeout(db):
    with s.get_connection(db) as conn:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 30000


def test_heartbeat_survives_lock(client, stubbed):
    loop = make_loop()
    rid = client.post(f"/api/loops/{loop}/run").json()["id"]
    recovered = Event()
    transaction = s.transaction
    attempts = []

    def busy():
        attempts.append(1)
        if len(attempts) == 1:
            raise sqlite3.OperationalError("database is locked")
        recovered.set()
        return transaction()

    stubbed.setattr(s, "transaction", busy)
    stubbed.setattr(runs, "HEARTBEAT_SECONDS", .005)
    with runs.heartbeat(rid):
        assert recovered.wait(1)
    assert s.get_current_run()["heartbeat_at"] > rid


def test_retry_save_without_repeating_read(client, stubbed):
    loop = s.create_loop(dict(name="A", curated_apps=[YUKA]))
    analyze = Mock(return_value={})
    save = agent.save_run_app_result
    attempts = []

    def locked(row, **kwargs):
        save(row, **kwargs)
        if row["state"] == "nothing_found":
            attempts.append(True)
            if len(attempts) == 1:
                raise sqlite3.OperationalError("database is locked")

    stubbed.setattr(agent, "analyze_app_batch", analyze)
    stubbed.setattr(agent, "save_run_app_result", locked)
    agent.run(loop)
    assert len(attempts) == 2 and analyze.call_count == 1
    assert s.get_read_review_counts(loop) == {YUKA: 1}


def test_restart_fails_pending(client, stubbed):
    cid = s.create_chat("A", [dict(cards.assistant(""), status="pending")])
    stubbed.setattr(api, "start", lambda: None)
    api.startup()
    turn, = s.get_chat(cid)["turns"]
    assert turn["status"] == "failed" and turn["error"]["code"] and turn["error"]["message"]


def test_reply_fills_only_its_turn(client, stubbed):
    cid = s.create_chat("A", [dict(cards.assistant(""), status="pending", turn_id="older")])
    stubbed.setattr(api, "create_client", lambda *a: object())
    stubbed.setattr(api, "next_turn", lambda *a: dict(title="", cancel=[], turn=cards.assistant("OK")))
    pending = client.post(f"/api/chats/{cid}/messages", json={"text": "Hi"}).json()["turns"][-1]
    old_turn, _, new = s.get_chat(cid)["turns"]
    assert old_turn["text"] == "" and new["text"] == "OK"
    assert new["turn_id"] == pending["turn_id"] != "older"


@pytest.mark.parametrize("mixed", [False, True])
def test_high_ratings_never_stored_or_counted(client, db, stubbed, mixed):
    loop = s.create_loop(dict(name="A", curated_apps=[YUKA]))
    entries = review_entries(1, 3 if mixed else 2)
    for entry, stars in zip(entries, "452"):
        entry.update(updated={"label": REVIEW_TIME}, content={"label": "word " * 25})
        entry["im:rating"]["label"] = stars
    stubbed.setattr(scraper, "fetch_app_info", lambda *a: {})
    stubbed.setattr(scraper, "fetch_reviews_page", lambda *a, **k: entries)
    stubbed.setattr(agent, "scrape_appstore", scraper.scrape_appstore)
    agent.run(loop)
    row = s.get_run_history(loop)[0]
    assert row["apps"][0]["state"] == ("nothing_found" if mixed else "no_recent_reviews")
    with s.get_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM raw_reviews").fetchone()[0] == int(mixed)
        assert conn.execute("SELECT reviews_scraped FROM runs").fetchone()[0] == int(mixed)


def test_a_loop_set_to_five_stars_reads_praise(client, db, stubbed):
    loop = s.create_loop(dict(name="A", curated_apps=[YUKA],
                              limits={"max_stars": 5, "max_age_days": 180, "max_reviews_per_app": 100}))
    entries = review_entries(1, 3)
    for entry, stars in zip(entries, "452"):
        entry.update(updated={"label": REVIEW_TIME}, content={"label": "word " * 25})
        entry["im:rating"]["label"] = stars
    told = []
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: told.append((len(a[3]), k["stars"])) or {"unmet_needs": [], "triage": []})
    stubbed.setattr(scraper, "fetch_app_info", lambda *a: {})
    stubbed.setattr(scraper, "fetch_reviews_page", lambda *a, **k: entries)
    stubbed.setattr(agent, "scrape_appstore", scraper.scrape_appstore)
    agent.run(loop)
    assert told == [(3, (1, 5))]


def test_suggestions_do_not_age_cards(client):
    loop = make_loop()
    url = proposals(loop)
    s.update_loop(loop, agent_state={"apps_to_try_next": [{"id": "8", "name": "New"}]})
    assert s.get_loop(loop)["revision"] == 1
    assert client.post(url + "c_0_0").status_code == 200


def test_since_includes_settled_run(client):
    loop = make_loop()
    turn = client.post(proposals(loop, run=True) + "c_0_0").json()["turns"][0]
    at = turn["edits"][0]["settled"]["at"]
    assert client.get("/api/runs/since", params=dict(loop_id=loop, at=at)).json()["status"] == "running"


def test_page_retries_twice(monkeypatch):
    get = Mock(side_effect=[OSError(), OSError(), make_mock_response({"feed": {"entry": review_entries(1, 1)}})])
    monkeypatch.setattr("httpx.Client.get", get)
    pause = Mock()
    monkeypatch.setattr(scraper.time, "sleep", pause)
    assert scraper.fetch_reviews_page("1", 1).status == "ok"
    # The waits are slept a second at a time, so a stopped run ends soon.
    assert get.call_count == 3 and sum(c.args[0] for c in pause.call_args_list) == sum(scraper.RETRY_WAITS[:2])


@pytest.mark.parametrize("step", ["get_reviews", "read_reviews"])
def test_failed_run_names_failed_step(client, stubbed, step):
    loop = make_loop()
    if step == "get_reviews":
        stubbed.setattr(agent, "scrape_appstore", lambda *a: [])
    stubbed.setattr(agent, "analyze_app_batch", Mock(side_effect=OSError()))
    rid = client.post(f"/api/loops/{loop}/run").json()["id"]
    agent.work(rid)
    run = runs.get(rid)
    assert run["state"] == "failed"
    assert [st["key"] for st in run["steps"] if st["state"] == "failed"] == [step]
    assert run["error"]["code"] and run["error"]["message"] and run["error"]["step"] == step


@pytest.mark.parametrize("new", [limits(200), limits(100, 30)])
def test_read_now_requotes_changed_limits(client, new):
    loop = make_loop()
    url = proposals(loop)
    first = client.post(url + "c_0_0").json()["turns"][-1]["choices"][0]
    s.update_loop(loop, limits=new)
    dearer = new == limits(200)
    # A click at the old price: refused when it's now too low, and nothing is added to the chat.
    if dearer:
        response = client.post(url + first["action_id"], json={"price_usd": first["price_usd"]})
        assert response.status_code == 409 and not client.launches
        assert response.json()["detail"]["code"] == "price_changed"
        same = response.json()["detail"]["chat"]["turns"][-1]["choices"][0]
        assert same == dict(first, price_usd=0.46)
    # The price is the current one whenever the chat is read, so one click runs it.
    now = client.get("/api/chats").json()[0]["turns"][-1]["choices"][0]
    assert now == dict(first, price_usd=0.46 if dearer else .28)
    assert client.post(url + now["action_id"], json={"price_usd": now["price_usd"]}).status_code == 200
    assert runs.get(client.launches[0])["limits"] == new


def test_no_empty_replacement(client):
    loop = make_loop()
    url = proposals(loop)
    s.update_loop(loop, curated_apps=["0"])
    detail = client.post(url + "c_0_0").json()["detail"]
    turn = detail["chat"]["turns"][-1]
    assert not turn["cards"] and "already" in turn["text"].lower()


@pytest.mark.parametrize("method,path", [
    ("get", "loops/999"), ("patch", "loops/999"), ("post", "loops/999/run"),
    ("get", "agent-state?loop_id=999"), ("get", "runs?loop_id=999"),
    ("get", "runs/since?loop_id=999&at=a"), ("get", "activity?loop_id=999"),
    ("delete", "loops/999"),
])
def test_unknown_loop(client, method, path):
    response = client.request(method, "/api/" + path, json={})
    assert response.status_code == 404
    assert response.json()["detail"] == runs.Refused("not_found", 999).detail


def test_deleted_loop(client):
    loop = make_loop()
    url = f"/api/loops/{loop}"
    client.delete(url)
    assert client.get(url).json()["detail"] == runs.Refused("loop_deleted", loop).detail


def test_stop_at_planning_boundary(client, stubbed):
    loop = make_loop()
    rid = client.post(f"/api/loops/{loop}/run").json()["id"]
    advance = runs.advance

    def stop_after_advance(run_id, key, previous="done"):
        advance(run_id, key, previous)
        if key == "finish_up":
            client.post(f"/api/runs/{rid}/stop")

    stubbed.setattr(runs, "advance", stop_after_advance)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: pytest.fail("Planning after Stop"))
    agent.work(rid)
    assert runs.get(rid)["state"] == "stopped"


def test_retry_uses_current_limits(client, stubbed):
    loop = make_loop()
    url = f"/api/loops/{loop}/run"
    rid = client.post(url).json()["id"]
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [])
    agent.work(rid)
    s.update_loop(loop, limits=limits(50))
    assert client.post(url, json=dict(retry_of=rid)).json()["limits"] == limits(50)


@pytest.mark.parametrize("reason", ["partial", "ungrouped"])
def test_gaps_even_when_every_app_was_read(client, stubbed, reason):
    loop = make_loop()
    if reason == "partial":
        def partial(config):
            config["report"]["failed"] = True
            return [review(app, 1) for app in config["selection"]["seen"]]
        stubbed.setattr(agent, "scrape_appstore", partial)
    else:
        stubbed.setattr(agent, "analyze_app_batch", Mock(return_value={"unmet_needs": [NEED]}))
        stubbed.setattr(agent, "match_findings", Mock(side_effect=ValueError()))
    rid = client.post(f"/api/loops/{loop}/run").json()["id"]
    agent.work(rid)
    run = runs.get(rid)
    assert run["result"]["apps_read"] == 2
    assert run["state"] == "finished_with_gaps"


def test_a_full_loop_is_not_called_done(client):
    loop = make_loop()
    url = proposals(loop)
    s.update_loop(loop, curated_apps=list("12345678"))
    turn = client.post(url + "c_0_0").json()["detail"]["chat"]["turns"][-1]
    assert not turn["cards"] and turn["text"] == "Supplements is full, at 8 apps. Remove one to make room."


def test_every_read_failed_beside_an_app_with_nothing_new(client, stubbed):
    """The run has gaps instead of failing, but the read step failed all the same."""
    loop = make_loop()
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(YUKA, 1)])
    agent.run(loop)
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(YUKA, 1), review("6504838951", 1)])
    stubbed.setattr(agent, "analyze_app_batch", Mock(side_effect=OSError("boom")))
    rid = client.post(f"/api/loops/{loop}/run").json()["id"]
    agent.work(rid)
    run = runs.get(rid)
    assert run["state"] == "finished_with_gaps" and run["steps"][1]["state"] == "failed"
    assert run["error"] == dict(code="read_failed", message="I couldn't read any reviews.", step="read_reviews")


def test_errors_are_plain_in_the_run_and_its_log(client, stubbed):
    loop = make_loop()
    stubbed.setattr(agent, "create_client", Mock(side_effect=KeyError("ANTHROPIC_API_KEY")))
    rid = client.post(f"/api/loops/{loop}/run").json()["id"]
    with pytest.raises(KeyError):
        agent.work(rid)
    assert runs.get(rid)["error"]["message"] == "Something went wrong during the run."
    log = s.get_run_history(loop)[0]["log"]
    assert "Something went wrong during the run." in log and "ANTHROPIC_API_KEY" not in log


def test_choices_keep_what_they_start_on_the_server(client):
    turn = client.post(proposals(make_loop()) + "c_0_0").json()["turns"][-1]
    assert all(set(c) == {"action_id", "label", "kind", "price_usd", "used"} for c in turn["choices"])


def test_loops_deleted_before_the_upgrade_count_as_deleted(tmp_path):
    path = tmp_path / "db"
    s.startup_db(path)
    kept, gone = (s.create_loop({"name": n}, path) for n in "ab")
    with s.get_connection(path) as conn:
        conn.execute("DELETE FROM loops WHERE id=?", (gone,))
        conn.execute("DROP TABLE deleted_loops")
    s.startup_db(path)
    with s.get_connection(path) as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM deleted_loops")] == [gone]


def test_retry_costs_what_it_shows(client, stubbed):
    """The price follows the loop's limits of today, not those of the run it retries."""
    url = f"/api/chats/{plan()}/actions/"
    client.post(url + "c_0_plan")
    first, = client.launches
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [])
    agent.work(first)
    loop, = s.get_loops()
    offered = client.get("/api/chats").json()[0]["turns"][-1]["choices"][0]
    assert offered["price_usd"] == runs.get(first)["result"]["retry"]["estimate_usd"] == .28
    s.update_loop(loop["id"], limits=limits(200))
    for path in (f"runs/{first}", f"loops/{loop['id']}/runs"):
        body = client.get("/api/" + path).json()
        assert (body["runs"][0] if "runs" in body else body)["result"]["retry"]["estimate_usd"] == 0.46
    stale = client.post(url + offered["action_id"], json={"price_usd": .28})
    assert stale.status_code == 409 and len(client.launches) == 1
    again = stale.json()["detail"]["chat"]["turns"][-1]["choices"][0]
    assert again == dict(offered, price_usd=0.46) == client.get("/api/chats").json()[0]["turns"][-1]["choices"][0]
    turns = client.post(url + again["action_id"], json={"price_usd": 0.46}).json()["turns"]
    second = runs.get(client.launches[1])
    assert turns[-1]["run_id"] == second["id"]
    assert (second["retry_of"], second["scope"], second["limits"]) == (first, "subset", limits(200))


def test_a_run_never_costs_more_than_was_shown(client, stubbed):
    loop = make_loop()
    url = f"/api/loops/{loop}/run"
    shown = client.get(f"/api/loops/{loop}").json()["full_run_estimate_usd"]
    s.update_loop(loop, limits=limits(200))
    refused = client.post(url, json={"price_usd": shown})
    assert refused.status_code == 409 and not client.launches
    now = client.get(f"/api/loops/{loop}").json()["full_run_estimate_usd"]
    assert (refused.json()["detail"]["code"], refused.json()["detail"]["price_usd"]) == ("price_changed", now)
    s.update_loop(loop, limits=limits(50))
    # Cheaper than shown is fine.
    first = client.post(url, json={"price_usd": shown}).json()["id"]
    stubbed.setattr(agent, "analyze_app_batch", Mock(return_value={"unmet_needs": [NEED]}))
    stubbed.setattr(agent, "match_findings", Mock(side_effect=ValueError()))
    agent.work(first)
    regroup = f"/api/runs/{first}/regroup"
    assert client.post(regroup, json={"price_usd": .1}).json()["detail"]["code"] == "price_changed"
    assert client.post(regroup, json={"price_usd": .55}).status_code == 200


def fail(marker="SECRET-MARKER"):
    return Mock(side_effect=OSError(marker))


FAILURES = {
    "fetch": lambda p: p.setattr(agent, "scrape_appstore", fail()),
    "read": lambda p: p.setattr(agent, "analyze_app_batch", fail()),
    "group": lambda p: (p.setattr(agent, "analyze_app_batch", Mock(return_value={"unmet_needs": [NEED]})),
                        p.setattr(agent, "match_findings", fail())),
    "plan": lambda p: p.setattr(agent, "run_meta_analysis", fail()),
    "suggestion": lambda p: (p.setattr(agent, "run_meta_analysis", lambda *a:
                             "agent_state: {apps_to_try_next: [{id: '999999999', name: New App}]}"),
                             p.setattr(agent, "lookup_app_name", fail())),
    "worker": lambda p: p.setattr(agent, "create_client", fail()),
    "launch": lambda p: p.setattr(api, "_start_run", fail()),
    "reply": lambda p: p.setattr(api, "next_turn", fail()),
    "search": lambda p: p.setattr(api, "search_apps", fail()),
}


@pytest.mark.parametrize("failure", FAILURES)
def test_no_answer_holds_raw_error_text(client, db, stubbed, failure, caplog):
    s.startup_db(db)
    stubbed.setenv("ANTHROPIC_API_KEY", "test")
    stubbed.setattr(api, "create_client", lambda key: None)
    url = f"/api/chats/{plan()}/actions/"
    FAILURES[failure](stubbed)
    texts = [client.post(url + "c_0_plan").text, client.post("/api/chats", json={"text": "Hi"}).text]
    run = s.get_current_run()
    if run:
        try:
            agent.work(run["run_id"])
        except OSError:
            assert failure == "worker"
    loop, = s.get_loops()
    run_id = runs.of_loop(loop["id"])[0]["id"]
    ids = {"loop_id": loop["id"], "run_id": run_id, "chat_id": 1, "idea_id": 1}
    asked = 0
    for route in api.app.routes:
        if "GET" in route.methods and route.path.startswith("/api/"):
            query = dict(loop_id=loop["id"], at="2000", q="need", term="need")
            answer = client.get(route.path.format(**ids), params=query)
            assert answer.status_code != 422, route.path
            texts.append(answer.text)
            asked += 1
    assert asked > 20
    assert "SECRET-MARKER" not in "".join(texts)
    # A broken worker prints its own, and a search that fails shows in the app.
    if failure not in ("worker", "search"):
        assert "SECRET-MARKER" in caplog.text


@pytest.mark.parametrize("where", ["page", "try"])
def test_stop_while_apple_hangs(client, stubbed, where):
    """Fetching costs nothing, so Stop doesn't wait for the rest of an app."""
    rid = client.post(f"/api/loops/{make_loop()}/run").json()["id"]
    asked = []

    def get(*args, **kwargs):
        asked.append(1)
        if len(asked) == 2:
            client.post(f"/api/runs/{rid}/stop")
        if where == "try":
            raise OSError("slow")
        return make_mock_response({"feed": {"entry": []}})
    stubbed.setattr(scraper, "fetch_app_info", lambda app_id: {})
    stubbed.setattr(scraper.time, "sleep", lambda seconds: None)
    stubbed.setattr("httpx.Client.get", get)
    stubbed.setattr(agent, "scrape_appstore", scraper.scrape_appstore)
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: pytest.fail("Read after Stop"))
    agent.work(rid)
    run = runs.get(rid)
    assert len(asked) == 2 and run["state"] == "stopped"
    assert [a["state"] for a in run["apps"]] == ["not_reached"] * 2 and all(a["can_retry"] for a in run["apps"])


def test_a_deleted_loop_is_gone_while_its_run_stops(client):
    loop, other = make_loop(), s.create_loop({"name": "Other"})
    rid = client.post(f"/api/loops/{loop}/run").json()["id"]
    assert client.delete(f"/api/loops/{loop}").status_code == 202
    assert [x["id"] for x in client.get("/api/loops").json()] == [other]
    assert client.get("/api/runs/live").json()["run"]["id"] == rid
