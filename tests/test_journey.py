"""What the whole-journey test found: a run that outlives sleep, answers to approvals, one offer at a time."""
import os
import subprocess
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from threading import Event, Thread

import pytest

from backend import agent, api, cards, chat, runs, scheduler, storage as s
from tests.test_agent_run import NEED, SUPPCO, YUKA, db, make_loop, review, stubbed
from tests.test_chat import CALORIES, FakeClaude, answer, ask, change
from tests.test_final_review import last, read_all, start_server, stored, two_failed
from tests.test_loop_reads import limits
from tests.test_run_actions import client, match
from tests.test_shown_prices import code, failed_run, raw

LONG_AGO = "2025-01-01T00:00:00+00:00"


# 2 ─ Sleep, crashes and hangs

@pytest.fixture
def process():
    p = subprocess.Popen(["sleep", "60"])
    yield p
    p.kill()
    p.wait()


def begin(client, process=None, loop=None):
    """A run whose worker is `process`, started the way the server does it."""
    run_id = client.post(f"/api/loops/{loop or make_loop()}/run").json()["id"]
    runs.launch(run_id, lambda _: process)
    return run_id


def asleep(run_id, **fields):
    """As a run looks after a night of sleep: no beat, though the computer was hardly awake."""
    with s.get_connection(s.DB_PATH) as conn:
        for k, v in {"heartbeat_at": LONG_AGO, **fields}.items():
            conn.execute(f"UPDATE runs SET {k}=? WHERE run_id=?", (v, run_id))


def state(run_id):
    return runs.get(run_id)["state"]


def test_a_live_process_keeps_its_run_through_sleep(client, process):
    run_id = begin(client, process)
    asleep(run_id)
    runs.interrupt_stale()
    assert client.get("/api/runs/live").json()["run"]["id"] == run_id
    assert client.post(f"/api/loops/{s.get_loops()[0]['id']}/run").json()["detail"]["code"] == "already_running"


def test_a_worker_that_wakes_goes_on(client, stubbed):
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]

    def night(*a, **k):
        asleep(run_id)
        runs.interrupt_stale()
        return {"unmet_needs": [NEED]}
    stubbed.setattr(agent, "analyze_app_batch", night)
    stubbed.setattr(agent, "match_findings", match)
    agent.work(run_id)
    assert state(run_id) == "finished" and s.get_read_review_counts(loop) == {YUKA: 1, SUPPCO: 1}


def test_a_worker_that_slept_before_it_began_still_begins(client, stubbed):
    run_id = client.post(f"/api/loops/{make_loop()}/run").json()["id"]
    asleep(run_id, worker_pid=os.getpid())
    agent.work(run_id)
    assert state(run_id) == "finished"


@pytest.mark.parametrize("reaped", [True, False])
def test_a_dead_process_ends_its_run_within_a_minute(client, process, reaped):
    run_id = begin(client, process)
    process.kill()
    if reaped:
        process.wait()
    else:    # What a crashed worker is until the server starts another process.
        while "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(process.pid)], capture_output=True, text=True).stdout:
            time.sleep(.01)
    runs.interrupt_stale(now=datetime.now(timezone.utc) + timedelta(seconds=45))
    run = runs.get(run_id)
    assert run["state"] == "interrupted"
    assert run["error"] == {"code": "interrupted", "message": "The run was cut short.", "step": None}


def test_a_reused_pid_is_not_the_worker(client, process):
    run_id = begin(client, process)
    asleep(run_id, worker_began="Thu Jan 1 00:00:00 2026")
    runs.interrupt_stale()
    assert state(run_id) == "interrupted"


def test_a_process_that_hangs_ends_after_five_waking_minutes(client, stubbed, process):
    run_id, awake = begin(client, process), runs.awake()
    asleep(run_id)
    stubbed.setattr(runs, "awake", lambda: awake + 4 * 60)
    runs.interrupt_stale()
    assert state(run_id) == "starting"
    stubbed.setattr(runs, "awake", lambda: awake + 6 * 60)
    runs.interrupt_stale()
    assert state(run_id) == "interrupted"


def test_a_worker_that_gets_nowhere_stops_beating(client, stubbed):
    """Its heartbeat has a thread of its own, which would beat forever."""
    run_id = client.post(f"/api/loops/{make_loop()}/run").json()["id"]
    stubbed.setattr(runs, "HEARTBEAT_SECONDS", .005)
    beat = lambda: s.get_current_run()["heartbeat_at"]
    with runs.heartbeat(run_id):
        first = beat()
        time.sleep(.1)
        assert beat() != first
        stubbed.setattr(runs, "STUCK_SECONDS", -1)
        time.sleep(.05)
        stuck = beat()
        time.sleep(.1)
        assert beat() == stuck
        # It was only slow.
        stubbed.setattr(runs, "STUCK_SECONDS", 60)
        time.sleep(.1)
        assert beat() != stuck


def test_a_server_restart_leaves_a_run_alone_until_its_process_is_gone(client, process, monkeypatch):
    run_id = begin(client, process)
    asleep(run_id)
    start_server(monkeypatch)
    assert state(run_id) == "starting"
    process.kill()
    process.wait()
    start_server(monkeypatch)
    assert state(run_id) == "interrupted"


def test_a_late_worker_writes_nothing_and_leaves_the_next_run_alone(client, stubbed):
    loop = make_loop()
    first = client.post(f"/api/loops/{loop}/run").json()["id"]
    entered, release = Event(), Event()

    def slow(*a, **k):
        entered.set()
        assert release.wait(4)
        return {"unmet_needs": [NEED]}
    stubbed.setattr(agent, "analyze_app_batch", slow)
    late = Thread(target=agent.work, args=(first,))
    late.start()
    assert entered.wait(3)
    # It hung for longer than it may.
    awake = runs.awake
    stubbed.setattr(runs, "awake", lambda: awake() + 3600)
    asleep(first, heartbeat_awake=0)
    runs.interrupt_stale()
    stubbed.setattr(runs, "awake", awake)
    second = client.post(f"/api/loops/{loop}/run").json()["id"]
    before = s.get_run_history(loop)
    release.set()
    late.join(4)
    assert not late.is_alive() and s.get_run_history(loop) == before
    assert (state(first), state(second)) == ("interrupted", "starting") and not s.get_read_review_counts(loop)


def test_a_beat_that_arrives_while_a_run_is_being_ended_saves_it(client, stubbed, process):
    run_id = begin(client, process)
    asleep(run_id, worker_began="another")

    def check(pid):
        asleep(run_id, heartbeat_at=runs.now_utc().isoformat())
        return "x"
    stubbed.setattr(runs, "process_began", check)
    runs.interrupt_stale()
    assert state(run_id) == "starting"


# 1 ─ What became of each app

def test_the_loop_says_what_became_of_each_app(client, stubbed):
    loop = s.create_loop({"name": "A", "curated_apps": [YUKA, SUPPCO, "3"]})
    old = lambda: {a: o and o["state"] for a, o in client.get(f"/api/loops/{loop}").json()["last_outcome"].items()}
    assert old() == {YUKA: None, SUPPCO: None, "3": None}
    first = read_all(client, stubbed, loop, [YUKA], app_ids=[YUKA, SUPPCO])
    assert old() == {YUKA: "nothing_found", SUPPCO: "empty", "3": None}
    second = read_all(client, stubbed, loop, [YUKA], app_ids=[YUKA])
    going = client.post(f"/api/loops/{loop}/run").json()["id"]
    outcome = client.get("/api/loops").json()[0]["last_outcome"]
    assert outcome == {YUKA: {"state": "no_new_reviews", "run_id": second}, SUPPCO: {"state": "empty", "run_id": first}, "3": None}
    assert going


# 3 ─ Every approval gets an answer

APP = lambda n: {"id": n, "name": f"App {n}", "icon_url": None}


@pytest.mark.parametrize("fields,said", [
    (dict(schedule="weekly", schedule_estimate_usd=0.46), "Weekly runs are on. The next is on {week}."),
    (dict(schedule="biweekly", schedule_estimate_usd=0.46), "Runs every 2 weeks are on. The next is on {fortnight}."),
    (dict(new_name="Pills"), "Renamed to Pills."), (dict(new_category="health"), "The category is now health."),
    (dict(limits=limits(200, 365)), "Saved. The next run reads up to 200 reviews per app from the last 365 days."),
    (dict(limits=limits(None, 30)), "Saved. The next run reads all reviews per app from the last 30 days."),
    (dict(remove=[APP(SUPPCO)], total_apps=1), f"Removed App {SUPPCO}."),
    (dict(remove=[APP(SUPPCO)], total_apps=1, new_name="Pills"), f"Removed App {SUPPCO} and renamed the watchlist to Pills."),
    (dict(new_name="Pills", limits=limits(200), schedule="weekly", schedule_estimate_usd=0.82),
     "Renamed the watchlist to Pills, set the next run to read up to 200 reviews per app from the last 180 days and turned "
     "on weekly runs. The next is on {week}."),
])
def test_an_approval_that_starts_nothing_is_answered(raw, fields, said):
    loop = make_loop()
    chat_id, c = stored(loop, **fields)
    turns = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 9}).json()["turns"]
    date = lambda weeks: f"{(at := datetime.now().astimezone() + timedelta(weeks=weeks)):%b} {at.day}"
    assert turns[-1]["role"] == "assistant" and turns[-1]["text"] == said.format(week=date(1), fortnight=date(2))
    assert turns[-2]["role"] == "user" and turns[-1]["choices"] == turns[-1]["cards"] == []


def test_the_other_answers(raw):
    loop = make_loop()
    s.update_loop(loop, schedule_enabled=True, schedule_interval="weekly", limits=limits(100))
    chat_id, c = stored(loop, schedule="off")
    assert raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}").json()["turns"][-1]["text"] == "Scheduled runs are off."
    chat_id, c = stored(loop, add=[APP("3")], total_apps=3)
    turn = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}").json()["turns"][-1]
    assert turn["text"] == "Added. Do you want me to read its reviews now?" and len(turn["choices"]) == 2
    chat_id, c = stored(loop, add=[APP("4")], total_apps=4, new_name="Pills")
    turn = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}").json()["turns"][-1]
    assert turn["text"] == "Renamed to Pills. Added. Do you want me to read its reviews now?"
    chat_id, c = stored(loop, name="Pills", add=[APP("5")], total_apps=5, schedule="weekly", schedule_estimate_usd=1.0)
    said = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 9}).json()["turns"][-1]["text"]
    assert said.startswith("Weekly runs are on. Added. Do you want") and said.count("run is on") == 1 and "The next is" not in said
    # A card that starts a run is answered by the run.
    chat_id, c = stored(loop, name="Pills", run_scope="full", total_apps=5, estimate_usd=1.0, new_category="x")
    turns = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 1.0}).json()["turns"]
    assert [t["role"] for t in turns] == ["assistant", "user", "run"]


# 4 ─ A loop without apps

def test_a_loop_without_apps_gets_no_schedule(raw):
    loop = s.create_loop({"name": "Empty"})
    on = dict(schedule_enabled=True, schedule_interval="weekly", price_usd=9)
    for refused in (raw.patch(f"/api/loops/{loop}", json=on),
                    raw.post(f"/api/scheduler?loop_id={loop}", json=dict(enabled=True, interval="weekly", price_usd=9)),
                    raw.patch(f"/api/loops/{make_loop()}", json=dict(on, curated_apps=[]))):
        assert (refused.status_code, code(refused)) == (422, "no_apps")
    chat_id, c = stored(loop, name="Empty", schedule="weekly", total_apps=0, schedule_estimate_usd=.55)
    assert code(raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 9})) == "card_outdated"
    assert last(raw, chat_id)["text"] == "Empty has no apps to read. Add one first."
    assert not any(x["schedule_enabled"] for x in s.get_loops())
    # One added along with it is enough.
    assert raw.patch(f"/api/loops/{loop}", json=dict(on, curated_apps=["1"])).status_code == 200


def test_the_assistant_cannot_propose_it_either():
    empty = {**CALORIES, "apps": []}
    r = ask(change(schedule="weekly"), loops=[empty])
    assert "edits" not in r["turn"] and r["told"][0][0] and "has no apps" in r["told"][0][1]
    assert ask(change(add_apps=["Noom"], schedule="weekly"), loops=[empty])["turn"]["edits"]


# 5 and 9 ─ Labels

def test_changing_a_schedule_that_is_on_is_saving_changes(raw):
    loop = make_loop()
    chat_id, c = stored(loop, schedule="weekly", schedule_estimate_usd=0.46)
    assert last(raw, chat_id)["cards"][0]["schedule_from"] == "off"
    turns = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 0.46}).json()["turns"]
    assert turns[1]["text"] == "Turn on schedule"
    chat_id, c = stored(loop, schedule="monthly", schedule_estimate_usd=0.46)
    assert last(raw, chat_id)["cards"][0]["schedule_from"] == "weekly"
    turns = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 0.46}).json()["turns"]
    assert turns[1]["text"] == "Save changes" and turns[0]["cards"][0]["schedule_from"] == "weekly"


def test_adding_an_app_to_a_scheduled_loop_names_the_price_of_its_runs(raw):
    loop = make_loop()
    s.update_loop(loop, schedule_enabled=True, schedule_interval="weekly", limits=limits(100))
    chat_id, c = stored(loop, add=[APP("3")], total_apps=3, schedule_estimate_usd=0.64)
    turns = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 0.64}).json()["turns"]
    card = turns[0]["cards"][0]
    assert (turns[1]["text"], card["estimate_usd"], card["schedule_estimate_usd"]) == ("Add app", None, 0.64)


# 10 and 11 ─ One offer, and a retry that sorts

def unsorted(client, stubbed, failures=0):
    """A run that read one app, failed the other and couldn't sort."""
    loop = make_loop()
    s.set_grouping_failures(loop, failures)
    chat_id, c = stored(loop, run_scope="full", total_apps=2, estimate_usd=0.46)
    client.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 0.46})
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(YUKA, 1)])
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"unmet_needs": [NEED]})
    stubbed.setattr(agent, "match_findings", lambda *a: 1 / 0)
    agent.work(client.launches[-1])
    return loop, client.launches[-1], chat_id


def offered(client, chat_id):
    return [c["kind"] for c in next(t for t in client.get(f"/api/chats/{chat_id}").json()["turns"] if t["role"] == "result")["choices"]
            if not c["used"]]


@pytest.mark.parametrize("failures", [0, 3])
def test_a_retry_is_offered_alone_and_sorts_even_when_it_reads_nothing(client, stubbed, failures):
    loop, run_id, chat_id = unsorted(client, stubbed, failures)
    result = runs.get(run_id)["result"]
    assert result["retry"] and result["regroup"] is None and offered(client, chat_id) == ["retry"]
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [])
    stubbed.setattr(agent, "match_findings", match)
    again = client.post(f"/api/loops/{loop}/run", json=dict(app_ids=[SUPPCO], retry_of=run_id)).json()["id"]
    agent.work(again)
    run = runs.get(again)
    assert not s.get_ungrouped_findings(loop) and run["result"]["grouping"] == "done"
    assert (run["state"], run["error"]["code"]) == ("failed", "fetch_failed")
    assert [x["state"] for x in run["steps"]] == ["failed", "skipped", "done", "done"]


def test_sorting_is_offered_once_the_retry_is_gone(client, stubbed):
    loop, run_id, chat_id = unsorted(client, stubbed)
    # Any write saves the chat as it is shown.
    with s.transaction() as conn:
        s.save_chat(cards.normalize(conn, s.get_chat(chat_id, conn)), db_path=conn)
    s.update_loop(loop, curated_apps=[YUKA])
    assert offered(client, chat_id) == ["regroup"] and runs.get(run_id)["result"]["regroup"] == {"estimate_usd": .55}
    sort = next(c for c in last(client, chat_id)["choices"] if c["kind"] == "regroup")
    assert sort["label"] == "Try sorting again"
    client.post(f"/api/chats/{chat_id}/actions/{sort['action_id']}")
    assert offered(client, chat_id) == []


def test_a_retry_that_could_not_sort_leaves_one_offer(client, stubbed):
    _, _, chat_id = unsorted(client, stubbed)
    retry = last(client, chat_id)["choices"][0]
    client.post(f"/api/chats/{chat_id}/actions/{retry['action_id']}")
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(SUPPCO, 2)])
    agent.work(client.launches[-1])
    results = [t for t in client.get(f"/api/chats/{chat_id}").json()["turns"] if t["role"] == "result"]
    assert [[c["kind"] for c in t["choices"] if not c["used"]] for t in results] == [[], ["regroup"]]


@pytest.mark.parametrize("failures", [0, 3])
def test_findings_can_be_sorted_from_their_own_tab(client, stubbed, failures):
    loop, run_id, _ = unsorted(client, stubbed, failures)
    status = client.get(f"/api/grouping?loop_id={loop}").json()
    assert status["regroup"] == {"run_id": run_id, "estimate_usd": .55} and status["ungrouped"] == 1
    stubbed.setattr(agent, "match_findings", match)
    agent.work(client.post(f"/api/runs/{run_id}/regroup").json()["id"])
    status = client.get(f"/api/grouping?loop_id={loop}").json()
    assert (status["ungrouped"], status["regroup"], status["failures"]) == (0, None, 0)


def test_findings_of_a_run_from_before_can_be_sorted(client, db):
    loop = make_loop()
    with s.get_connection(db) as conn:
        conn.execute("INSERT INTO runs(run_id,started_at,finished_at,status,state,legacy,loop_id) VALUES ('old',?,?,'done','finished',1,?)",
                     (LONG_AGO, LONG_AGO, loop))
    s.save_finding({"run_id": "old", "loop_id": loop, "app_id": YUKA, "app_name": "Yuka", "domain": "d", "need": "n", "description": "d",
                    "evidence_quotes": "[]", "frequency": 1, "scraped_at": "x"})
    assert client.get(f"/api/grouping?loop_id={loop}").json()["regroup"] == {"run_id": "old", "estimate_usd": .55}
    assert client.post("/api/runs/old/regroup").json()["scope"] == "regroup"


def test_a_failed_sort_says_sort(client, stubbed):
    _, run_id, _ = unsorted(client, stubbed)
    client.post(f"/api/runs/{run_id}/regroup")
    agent.work(client.launches[-1])
    assert runs.get(client.launches[-1])["error"]["message"] == "I couldn't sort the findings."


# After the retest

def test_a_result_counts_the_findings_it_sorted_from_earlier_runs(client, stubbed):
    loop, first, _ = unsorted(client, stubbed)
    assert runs.get(first)["result"]["earlier_findings"] == 0
    # The one that waited is the strongest of the two this run puts in the table.
    stubbed.setattr(agent, "match_findings", lambda c, n, cat, state, found: {"people": [], "rows": [
        dict(key=f"new-{f['id']}", finding_ids=[f["id"]], name=f["app_id"], description="d", rationale="r",
             score=4 if f["id"] == min(x["id"] for x in found) else 2) for f in found]})
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(SUPPCO, 2)])
    second = client.post(f"/api/loops/{loop}/run", json=dict(app_ids=[SUPPCO], retry_of=first)).json()["id"]
    agent.work(second)
    result = runs.get(second)["result"]
    assert (result["findings"], result["earlier_findings"], result["unmet_needs"], result["strongest"]) == (1, 1, 2, YUKA)
    # Nothing of before in a run with only its own, and unknown in one that never counted.
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(YUKA, 3)])
    third = client.post(f"/api/loops/{loop}/run").json()["id"]
    agent.work(third)
    result = runs.get(third)["result"]
    assert (result["findings"], result["earlier_findings"], result["unmet_needs"]) == (1, 0, 1)
    with s.get_connection(s.DB_PATH) as conn:
        conn.execute("UPDATE runs SET result=json_remove(result,'$.earlier_findings')")
    assert runs.get(second)["result"]["earlier_findings"] is None


def test_sorting_alone_counts_only_earlier_findings(client, stubbed):
    _, first, _ = unsorted(client, stubbed)
    stubbed.setattr(agent, "match_findings", match)
    sort = client.post(f"/api/runs/{first}/regroup").json()["id"]
    agent.work(sort)
    result = runs.get(sort)["result"]
    assert (result["findings"], result["earlier_findings"], result["unmet_needs"]) == (0, 1, 1)


WORKER = """
import dotenv, sys, time
from pathlib import Path
dotenv.load_dotenv = lambda *a, **k: False
from backend import agent, storage
from tests.test_agent_run import NEED, SUPPCO, YUKA, review
storage.DB_PATH = Path(sys.argv[1])
agent.create_client = lambda **k: None
agent.scrape_appstore = lambda config: [review(a, 1) for ids in config["appstore"]["curated_lists"].values() for a in ids]

def analyze(client, name, *a, **k):
    if SUPPCO in name:
        print("reading", flush=True)
        time.sleep(30)
    return {"unmet_needs": [NEED]}
agent.analyze_app_batch = analyze
agent.main(["agent", "--run-id", sys.argv[2]])
"""


@pytest.mark.parametrize("signal", ["SIGINT", "SIGTERM"])
def test_a_worker_that_is_told_to_quit_was_cut_short(client, signal):
    import signal as signals
    import sys
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]
    worker = subprocess.Popen([sys.executable, "-c", WORKER, str(s.DB_PATH), run_id], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, cwd=Path(__file__).parents[1], env={**os.environ, "ANTHROPIC_API_KEY": "test"})
    try:
        assert worker.stdout.readline() == "reading\n"
        worker.send_signal(getattr(signals, signal))
        worker.wait(5)
    finally:
        worker.kill()
        worker.wait()
        worker.stdout.close()
    run = runs.get(run_id)
    assert run["state"] == "interrupted" and run["error"] == {
        "code": "interrupted", "message": "The run was cut short.", "step": "read_reviews"}
    assert run["result"]["apps_read"] == run["result"]["findings"] == 1 and s.get_read_review_counts(loop) == {YUKA: 1}
    assert "Something went wrong" not in s.get_run_history(loop)[0]["log"]
