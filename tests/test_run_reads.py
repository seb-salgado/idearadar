"""One answer everywhere: the live run, one run, a loop's runs, the loop and the chat."""
import sqlite3

import pytest

from backend import agent, api, runs, storage as s
from tests.test_agent_run import db, stubbed, make_loop, SUPPCO, YUKA, NEED
from tests.test_loop_reads import limits
from tests.test_run_actions import cut_short, card_url, client, match, plan

RUN_KEYS = {"id", "loop_id", "loop_name", "trigger", "scope", "chat", "retry_of", "previous_run_at", "legacy", "state",
            "step", "steps", "limits", "started_at", "ended_at", "apps", "result", "error"}


def same_everywhere(client, run_id):
    def read(path):
        response = client.get("/api/" + path)
        assert response.status_code == 200, response.text
        return response.json()

    run = read(f"runs/{run_id}")
    assert set(run) == RUN_KEYS
    going = run["state"] in runs.LIVE
    assert read("runs/live") == {"run": run if going else None}
    assert read(f"loops/{run['loop_id']}/runs") == {"runs": [run]}
    listed, = read("loops")
    assert listed == read(f"loops/{run['loop_id']}")
    assert listed["latest_run"] == {"id": run_id, "state": run["state"]}
    assert listed["unread"] == (not going)
    chat = read(f"chats/{run['chat']['chat_id']}")
    assert chat in read("chats") and chat["unread"] == (not going)
    assert chat["turns"][0]["cards"][0]["run_id"] == run_id
    assert [t["role"] for t in chat["turns"] if t.get("run_id") == run_id] == ["run"] + ["result"] * (not going)
    if going:
        assert run["result"] is None and run["ended_at"] is None
    else:
        offers = {c["kind"]: c["price_usd"] for c in chat["turns"][-1]["choices"]}
        assert offers == {k: run["result"][k]["estimate_usd"] for k in ("retry", "regroup") if run["result"][k]}
    now = [st["key"] for st in run["steps"] if st["state"] == "now"]
    assert now == ([run["step"]] if run["step"] else [])
    return run


@pytest.mark.parametrize("end", ["finished", "finished_with_gaps", "stopped", "failed", "interrupted"])
def test_every_state_reads_the_same_everywhere(client, stubbed, end):
    client.post(card_url(client, plan()))
    run_id, = client.launches
    seen = []

    def look():
        run = same_everywhere(client, run_id)
        seen.append((run["state"], run["step"]))

    def scrape(config):
        look()
        return [] if end == "failed" else original(config)

    def analyze(*args, **kwargs):
        look()
        if end == "stopped":
            client.post(f"/api/runs/{run_id}/stop")
            look()
        if end == "interrupted":
            cut_short(run_id)
        return {"unmet_needs": [NEED]}

    def group(*args):
        look()
        return 1 / 0 if end == "finished_with_gaps" else match(*args)

    def finish_up(*args):
        look()
        return "{}"

    original = agent.scrape_appstore
    stubbed.setattr(agent, "scrape_appstore", scrape)
    stubbed.setattr(agent, "analyze_app_batch", analyze)
    stubbed.setattr(agent, "match_findings", group)
    stubbed.setattr(agent, "run_meta_analysis", finish_up)
    look()
    agent.work(run_id)
    look()
    reading = [("starting", None), ("running", "get_reviews"), ("running", "read_reviews")]
    whole = reading + [("running", "group_findings"), ("running", "finish_up")]
    assert seen == {
        "finished": whole, "finished_with_gaps": whole,
        "stopped": reading + [("stopping", "read_reviews")],
        "failed": reading[:2] + reading[1:2], "interrupted": reading,
    }[end] + [(end, None)]


@pytest.mark.parametrize("path", ["runs/live", "runs/{run}", "loops/{loop}/runs", "loops", "loops/{loop}", "chats", "chats/{chat}"])
def test_any_read_notices_a_dead_run(client, db, path):
    chat = plan()
    client.post(card_url(client, chat))
    run_id, = client.launches
    with s.get_connection(db) as conn:
        conn.execute("UPDATE runs SET heartbeat_at='2025-01-01T00:00:00+00:00'")
    client.get("/api/" + path.format(run=run_id, chat=chat, loop=s.get_loops()[0]["id"]))
    assert s.get_run_history(s.get_loops()[0]["id"])[0]["state"] == "interrupted"
    assert same_everywhere(client, run_id)["error"]["code"] == "interrupted"


def test_reading_never_needs_the_write_lock(client, db, stubbed):
    """An old chat included, which is only read in the new shape."""
    chat = plan()
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]
    before = db.read_bytes()

    def impatient(path=None):
        conn = sqlite3.connect(path or db, timeout=0)
        conn.row_factory = sqlite3.Row
        return conn
    stubbed.setattr(s, "get_connection", impatient)
    with impatient() as writer:
        writer.execute("BEGIN IMMEDIATE")
        for path in ("runs/live", f"runs/{run_id}", f"loops/{loop}/runs", "loops", f"loops/{loop}", "chats", f"chats/{chat}"):
            assert client.get("/api/" + path).status_code == 200
    assert db.read_bytes() == before
    assert client.get(f"/api/chats/{chat}").json()["turns"][0]["cards"][0]["card_id"] == "c_0_plan"


def test_loop_fields(client):
    loop = make_loop()
    fresh = client.get(f"/api/loops/{loop}").json()
    assert fresh["latest_run"] is None and fresh["revision"] == 1 and fresh["unread"] is False
    assert fresh["limits"] == limits(100) and fresh["full_run_estimate_usd"] == 0.46
    assert fresh["has_been_read"] == {YUKA: False, SUPPCO: False}
    run_id = client.post(f"/api/loops/{loop}/run", json={"app_ids": [YUKA]}).json()["id"]
    agent.work(run_id)
    s.update_loop(loop, limits=limits(50))
    after, = client.get("/api/loops").json()
    assert after["latest_run"] == {"id": run_id, "state": "finished"} and after["revision"] == 2
    assert after["limits"] == limits(50) and after["full_run_estimate_usd"] == .28
    assert after["has_been_read"] == {YUKA: True, SUPPCO: False}
    assert {a["app_id"]: a["has_been_read"] for a in client.get(f"/api/apps/status?loop_id={loop}").json()} == after["has_been_read"]


def test_seen_clears_only_its_own_mark(client):
    chat = plan()
    client.post(card_url(client, chat))
    agent.work(client.launches[0])
    loop = s.get_loops()[0]["id"]
    before = client.get(f"/api/chats/{chat}").json()
    unread = lambda: (client.get(f"/api/loops/{loop}").json()["unread"], client.get(f"/api/chats/{chat}").json()["unread"])
    assert unread() == (True, True)
    assert client.post(f"/api/chats/{chat}/seen").json() == {"id": chat, "unread": False}
    assert unread() == (True, False)
    assert client.get(f"/api/chats/{chat}").json() == {**before, "unread": False}
    for _ in range(2):
        assert client.post(f"/api/loops/{loop}/seen").json() == {"id": loop, "unread": False}
    assert unread() == (False, False) and s.get_loop(loop)["revision"] == 1


@pytest.mark.parametrize("method,path", [
    ("get", "runs/none"), ("get", "loops/999/runs"), ("post", "loops/999/seen"), ("post", "chats/999/seen"),
])
def test_unknown_reads_are_refused_in_shape(client, method, path):
    response = client.request(method, "/api/" + path)
    assert response.status_code == 404 and response.json()["detail"]["code"] == "not_found"


def test_runs_are_newest_first_and_know_the_one_before(client):
    loop = make_loop()
    ids = []
    for _ in range(3):
        ids.append(client.post(f"/api/loops/{loop}/run").json()["id"])
        agent.work(ids[-1])
    listed = client.get(f"/api/loops/{loop}/runs").json()["runs"]
    assert [r["id"] for r in listed] == ids[::-1]
    assert client.get(f"/api/loops/{loop}").json()["latest_run"]["id"] == ids[-1]
    assert [r["previous_run_at"] for r in listed] == [listed[1]["ended_at"], listed[2]["ended_at"], None]


def test_a_worker_that_breaks_late_writes_nothing(client, stubbed):
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]

    def die(*args, **kwargs):
        cut_short(run_id)
        raise SystemExit()
    stubbed.setattr(agent, "analyze_app_batch", die)
    with pytest.raises(SystemExit):
        agent.work(run_id)
    log = s.get_run_history(loop)[0]["log"]
    assert "broke off" not in log and runs.get(run_id)["error"]["code"] == "interrupted"
