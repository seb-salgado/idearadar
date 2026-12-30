"""The defects of the last review: what a deletion, a stale button or a crash may never do."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend import agent, api, cards, chat, runs, scheduler, storage as s
from tests.test_agent_run import NEED, SUPPCO, YUKA, db, make_loop, review, stubbed
from tests.test_chat import CALORIES, NOOM, FakeClaude, answer, ask, card, change, kinds, new_loop
from tests.test_loop_reads import limits
from tests.test_run_actions import client
from tests.test_shown_prices import code, failed_run, post, raw


def read_all(client, stubbed, loop, apps=(YUKA, SUPPCO), **body):
    """A run from the Activity tab that reads `apps`."""
    run = client.post(f"/api/loops/{loop}/run", json=body)
    assert run.status_code == 200, run.json()
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(a, 1) for a in apps])
    agent.work(run.json()["id"])
    return run.json()["id"]


def two_failed(client, stubbed):
    """A run started from a chat that read one app of three."""
    return failed_run(client, stubbed, s.create_loop({"name": "Three", "curated_apps": [YUKA, SUPPCO, "3"]}), read=["3"])


def last(client, chat_id):
    return client.get(f"/api/chats/{chat_id}").json()["turns"][-1]


# 1 ─ Reviews two loops share

def test_deleting_a_loop_leaves_the_text_another_loop_is_reading(client, stubbed):
    first, other = make_loop(), s.create_loop({"name": "Other", "curated_apps": [YUKA]})
    read_all(client, stubbed, first)

    def meanwhile(*a, **k):
        if s.get_loop(first):
            assert client.delete(f"/api/loops/{first}").status_code == 204
        return {"app": "x", "triage": [], "unmet_needs": [NEED]}
    stubbed.setattr(agent, "analyze_app_batch", meanwhile)
    read_all(client, stubbed, other, [YUKA])
    with s.get_connection(s.DB_PATH) as conn:
        for table, column in (("review_reads", "source_id"), ("finding_reviews", "review_source_id")):
            rows = conn.execute(f"SELECT r.body FROM {table} t LEFT JOIN raw_reviews r ON r.source_id=t.{column}").fetchall()
            assert rows and all(r["body"] for r in rows), table
    assert s.get_seen_source_ids(YUKA, loop_id=other) == {f"appstore_{YUKA}_1"}


# 2 ─ What a schedule can be

@pytest.mark.parametrize("interval", ["off", "", "daily", "Weekly"])
def test_only_three_schedules_can_be_on(raw, interval):
    loop = make_loop()
    for send in (lambda: raw.patch(f"/api/loops/{loop}", json=dict(schedule_enabled=True, schedule_interval=interval, price_usd=9)),
                 lambda: raw.post(f"/api/scheduler?loop_id={loop}", json=dict(enabled=True, interval=interval, price_usd=9))):
        assert (send().status_code, code(send())) == (422, "invalid_schedule")
        assert not s.get_loop(loop)["schedule_enabled"]


def test_a_junk_schedule_saved_earlier_never_runs_and_counts_as_off(raw):
    loop = make_loop()
    s.update_loop(loop, schedule_enabled=True, schedule_interval="off")
    assert scheduler.check_due_loops(now=datetime.now(timezone.utc) + timedelta(days=99)) is None
    assert code(raw.patch(f"/api/loops/{loop}", json=dict(schedule_interval="weekly"))) == "invalid_price"
    assert raw.patch(f"/api/loops/{loop}", json=dict(name="Pills")).status_code == 200
    assert code(raw.patch(f"/api/loops/{loop}", json=dict(limits={}))) == "invalid_limits"


# 3 ─ Creating a loop

def test_creating_a_loop_never_starts_it(raw):
    made = raw.post("/api/loops", json=dict(name="X", category="x", curated_apps=["1"], start=True, price_usd=0))
    assert made.status_code == 200 and not raw.launches and s.get_run_history(made.json()["id"]) == []


# 4 and 6 ─ Cards and buttons from before

def stored(loop, **fields):
    """A chat whose card was saved by an earlier version."""
    c = {**card()["cards"][0], "loop_id": loop, "name": "Supplements", "run_id": None, "total_apps": 2,
         "estimate_usd": None, "schedule_estimate_usd": None, "base_revision": s.get_loop(loop)["revision"], **fields}
    return s.create_chat("Old", [dict(cards.assistant("OK", [c]))]), c


D = {"id": "4", "name": "D", "icon_url": None}
GONE = {"id": "9", "name": "Gone", "icon_url": None}


@pytest.mark.parametrize("fields,shown", [
    (dict(add=[D], remove=[GONE], schedule="weekly", run_scope="added", total_apps=2, estimate_usd=.28, schedule_estimate_usd=0.46), 0.64),
    (dict(remove=[GONE], schedule="weekly", total_apps=1, estimate_usd=None, schedule_estimate_usd=.28), 0.46)])
def test_a_stored_card_is_checked_against_the_loop_of_today(raw, fields, shown):
    loop = make_loop()
    chat_id, c = stored(loop, **fields)
    refused = raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": .28})
    assert (refused.status_code, code(refused)) == (409, "card_outdated")
    assert not raw.launches and not s.get_loop(loop)["schedule_enabled"]
    new, = refused.json()["detail"]["chat"]["turns"][-1]["cards"]
    assert (new["remove"], new["schedule_estimate_usd"]) == ([], shown)
    assert raw.post(f"/api/chats/{chat_id}/actions/{new['card_id']}",
                    json={"price_usd": new["estimate_usd"] or shown}).status_code == 200
    assert s.get_loop(loop)["schedule_enabled"]


def start_server(monkeypatch):
    monkeypatch.setattr(api, "start", lambda: None)
    monkeypatch.setattr(api, "startup_db", lambda: None)
    api.startup()


def test_a_card_from_before_the_upgrade_keeps_the_revision_it_was_first_shown_with(raw, monkeypatch):
    loop = make_loop()
    chat_id = s.create_chat("Old", [{"kind": "assistant", "text": "OK", "edits": [
        {"loop_id": loop, "loop_name": "Supplements", "changes": [{"kind": "run", "scope": "full", "estimate_usd": 0.46}]}]}])
    start_server(monkeypatch)
    saved = s.get_chat(chat_id)
    shown = last(raw, chat_id)["cards"][0]
    s.update_loop(loop, curated_apps=[SUPPCO, "3"])
    start_server(monkeypatch)
    assert s.get_chat(chat_id) == saved and last(raw, chat_id)["cards"][0]["base_revision"] == shown["base_revision"] == 1
    refused = raw.post(f"/api/chats/{chat_id}/actions/{shown['card_id']}", json={"price_usd": 0.46})
    assert code(refused) == "card_outdated" and not raw.launches


def test_a_retry_button_starts_only_the_apps_it_named(raw, client, stubbed):
    loop, run_id, chat_id = two_failed(client, stubbed)
    old = last(raw, chat_id)["choices"][0]
    s.update_loop(loop, curated_apps=[YUKA])
    before = list(raw.launches)
    answered = raw.post(f"/api/chats/{chat_id}/actions/{old['action_id']}", json={"price_usd": 0.46})
    assert answered.status_code == 200 and raw.launches == before
    new = answered.json()["turns"][-1]["choices"][0]
    assert (old["label"], new["label"], new["price_usd"]) == ("Retry both", "Try again", .28)
    assert new["action_id"] != old["action_id"] and last(raw, chat_id)["choices"][0] == new
    # The same from Activity, which names the apps itself, or means all of them.
    for ids in ([YUKA, SUPPCO], None):
        assert code(raw.post(f"/api/loops/{loop}/run", json=dict(app_ids=ids, retry_of=run_id, price_usd=9))) == "card_outdated"
    turns = raw.post(f"/api/chats/{chat_id}/actions/{new['action_id']}", json={"price_usd": .28}).json()["turns"]
    assert [a["app_id"] for a in runs.get(turns[-1]["run_id"])["apps"]] == [YUKA] and len(raw.launches) == len(before) + 1
    # Clicked again, either one only answers.
    for used in (old, new):
        assert raw.post(f"/api/chats/{chat_id}/actions/{used['action_id']}", json={"price_usd": 9}).status_code == 200
    assert len(raw.launches) == len(before) + 1


def test_a_read_button_starts_only_the_apps_it_named(raw):
    loop = make_loop()
    chat_id = s.create_chat("x", [cards.assistant("Read?", choices=cards.read_choices(s.get_loop(loop), [YUKA, SUPPCO]))])
    old = last(raw, chat_id)["choices"][0]
    s.update_loop(loop, curated_apps=[YUKA])
    new = raw.post(f"/api/chats/{chat_id}/actions/{old['action_id']}", json={"price_usd": 9}).json()["turns"][-1]["choices"][0]
    assert not raw.launches and new["price_usd"] == .28 and new["action_id"] != old["action_id"] and not new["used"]
    s.update_loop(loop, curated_apps=[YUKA, SUPPCO])
    assert last(raw, chat_id)["choices"][0] == old


# 5 ─ What a schedule costs later

def test_a_schedule_keeps_the_limits_it_was_turned_on_with(raw, client, tmp_path):
    by_click, by_card = make_loop(), s.create_loop({"name": "Card", "curated_apps": [YUKA, SUPPCO]})
    raw.patch(f"/api/loops/{by_click}", json=dict(schedule_enabled=True, schedule_interval="weekly", price_usd=0.46))
    chat_id, c = stored(by_card, name="Card", schedule="weekly", total_apps=2, schedule_estimate_usd=0.46)
    raw.post(f"/api/chats/{chat_id}/actions/{c['card_id']}", json={"price_usd": 0.46})
    (tmp_path / "config.yaml").write_text("appstore:\n  max_age_days: 180\n  max_reviews_per_app: 200\n")
    for loop in (by_click, by_card):
        assert s.get_loop(loop)["limits"] == limits(100) and s.get_loop(loop)["revision"] == 2
    scheduler.check_due_loops(now=datetime.now(timezone.utc) + timedelta(days=30))
    assert runs.live()["limits"] == limits(100)


def test_a_schedule_already_on_gets_its_limits_when_the_server_starts(raw, monkeypatch):
    loop, off = make_loop(), s.create_loop({"name": "Off"})
    s.update_loop(loop, schedule_enabled=True, schedule_interval="weekly")
    start_server(monkeypatch)
    assert s.get_loop(loop)["limits"] == limits(100) and s.get_loop(off)["limits"] is None


# 7 ─ Saving a reply

def replying(client, monkeypatch, turn, before_saving=lambda: None):
    """Sends a message that `turn` answers. The background task runs before this returns."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def next_turn(c, turns, loops):
        before_saving()
        return {"turn": turn, "title": "x", "cancel": []}
    monkeypatch.setattr(api, "next_turn", next_turn)
    chat_ = client.post("/api/chats", json={"text": "hi"}).json()
    return client.get(f"/api/chats/{chat_['id']}").json()


PLAN = {"name": "Calm ones", "category": "x", "apps": [{"id": "5", "name": "Calm", "icon_url": None}], "limits": limits(100),
        "reads": limits(100), "schedule": "off", "estimate_usd": .28}


def test_a_new_loop_beside_a_change_survives_a_change_meanwhile(client, monkeypatch):
    loop = make_loop()
    turn = {"kind": "assistant", "text": "Both.", "plan": PLAN, "edits": [
        {"loop_id": loop, "loop_name": "Supplements", "changes": [{"kind": "schedule", "from": "off", "to": "weekly"}]}]}
    chat_ = replying(client, monkeypatch, turn, lambda: s.update_loop(loop, category="new"))
    plan, edit = chat_["turns"][-1]["cards"]
    assert (plan["kind"], plan["name"], plan["state"]) == ("plan", "Calm ones", "open")
    assert (edit["schedule"], edit["base_revision"], edit["state"]) == ("weekly", 2, "open")
    assert client.post(f"/api/chats/{chat_['id']}/actions/{plan['card_id']}").status_code == 200


def test_a_reply_that_cannot_be_saved_is_a_failed_one(client, monkeypatch):
    def broken(*a):
        raise KeyError("x")
    monkeypatch.setattr(cards, "settle_reply", broken)
    chat_ = replying(client, monkeypatch, {"kind": "assistant", "text": "Hi"})
    assert not chat_["replying"] and chat_["turns"][-1]["status"] == "failed"
    assert chat_["turns"][-1]["error"]["code"] == "reply_failed" and chat_["turns"][-1]["text"] == api.NO_REPLY


# 8 ─ One reply, after the cards

def says(text):
    return "reply", {"text": text, "title": "x"}


def test_a_reply_beside_several_changes_is_sent_back():
    claude = FakeClaude([change(remove_apps=["Cal AI"]), says("This removes Cal AI."), change(add_apps=["Cal AI"], schedule="weekly")],
                        answer(reply="This is what the card says."))
    assert ask(claude=claude)["turn"]["text"] == "This is what the card says."
    told, = [text for failed, text in claude.results(1) if failed and "Shown with this reply so far" in text]
    assert "every week" in told or "weekly" in told, told


@pytest.mark.parametrize("words,call", [
    ("This adds Noom.", change(add_apps=["Noom"])), ("Here’s a watchlist for Calm.", new_loop()),
    ("OK, I've dropped it.", ("drop_card", {}))])
def test_a_reply_beside_one_card_that_went_as_asked_is_the_answer(words, call):
    """One round, so about half the wait."""
    claude = FakeClaude([says(words), call])
    before = [card(**NOOM)] if call[0] == "drop_card" else ()
    assert ask(claude=claude, before=before)["turn"]["text"].startswith(words)
    assert len(claude.sent) == 1


@pytest.mark.parametrize("words,call", [
    ("This adds Noom, for about $0.30.", change(add_apps=["Noom"], run="added_apps")),
    ("I've added Noom.", change(add_apps=["Noom"])), ("This adds both.", change(add_apps=["Noom", "Nope"]))])
def test_a_reply_beside_a_card_with_a_guess_in_it_is_sent_back(words, call):
    claude = FakeClaude([says(words), call], answer(reply="This adds Noom."))
    assert ask(claude=claude)["turn"]["text"] == "This adds Noom."


def test_two_replies_are_both_sent_back():
    claude = FakeClaude([says("This adds Noom."), says("This removes Cal AI.")], answer(reply="One."))
    assert ask(claude=claude)["turn"]["text"] == "One."
    assert [failed for failed, _ in claude.results()] == [True, True]


@pytest.mark.parametrize("text,ok", [
    ("Approve the card.", False), ("OK, I've dropped it. I've added Strava instead.", False), ("Use the button below.", False),
    ("OK, I've dropped it.", True), ("Done, it's gone.", True), ("No problem, I've removed that card. Nothing changed.", True)])
def test_after_dropping_a_card_the_words_are_still_checked(text, ok):
    claude = FakeClaude([("drop_card", {})], {"text": text, "title": "x"}, answer(reply="OK, it's gone."))
    assert ask(claude=claude, before=[card(**NOOM)])["turn"]["text"] == (text if ok else "OK, it's gone.")


# 9 ─ The time limit

def test_a_reply_checked_too_late_is_no_reply(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(chat.time, "monotonic", lambda: now[0])
    check = chat._Reply.wrong_with

    def slow(self, *a):
        now[0] += 61
        return check(self, *a)
    monkeypatch.setattr(chat._Reply, "wrong_with", slow)
    for said in (answer(), "Plain words."):
        now[0] = 0.0
        with pytest.raises(TimeoutError):
            ask(claude=FakeClaude(said))


# 10 ─ A run cut short before the upgrade

def test_a_run_cut_short_before_the_upgrade_is_shown_as_failed_everywhere(client, db):
    loop = make_loop()
    with s.get_connection(db) as conn:
        conn.execute("INSERT INTO runs(run_id,started_at,status,state,legacy,loop_id) "
                     "VALUES ('2026-12-01T00:00:00+00:00','2026-12-01T00:00:00+00:00','running','interrupted',1,?)", (loop,))
    run, = client.get(f"/api/activity?loop_id={loop}").json()["runs"]
    assert (run["status"], run["error_message"]) == ("error", "The run was cut short.")
    assert [r["status"] for r in client.get(f"/api/runs?loop_id={loop}").json()] == ["error"]
    assert client.get(f"/api/runs/since?loop_id={loop}&at=2026-11-01").json()["status"] == "error"
    with s.get_connection(db) as conn:
        assert conn.execute("SELECT status FROM runs").fetchone()[0] == "running"


# Old point 7

def test_taking_back_everything_says_what_to_call_instead():
    (failed, told), = ask(change(take_back=["everything"]), before=[card(**NOOM)])["told"]
    assert failed and "drop_card" in told


# ─ What an older result still offers

def test_what_a_later_run_read_is_no_longer_offered(raw, client, stubbed):
    loop, run_id, chat_id = two_failed(client, stubbed)
    old = last(raw, chat_id)["choices"][0]
    read_all(client, stubbed, loop, [YUKA], app_ids=[YUKA])
    now = last(raw, chat_id)["choices"][0]
    assert (old["label"], now["label"], now["price_usd"]) == ("Retry both", "Try again", .28)
    assert runs.get(run_id)["result"]["retry"]["app_ids"] == [SUPPCO]
    read_all(client, stubbed, loop, [SUPPCO], app_ids=[SUPPCO], retry_of=run_id)
    assert runs.get(run_id)["result"]["retry"] is None and last(raw, chat_id)["choices"][0]["used"]
    before = list(raw.launches)
    for c in (old, now):
        assert raw.post(f"/api/chats/{chat_id}/actions/{c['action_id']}", json={"price_usd": 9}).json()["turns"][-1]["choices"][0]["used"]
    assert code(raw.post(f"/api/loops/{loop}/run", json=dict(app_ids=[SUPPCO], retry_of=run_id, price_usd=9))) == "nothing_to_retry"
    assert raw.launches == before


def test_an_app_that_failed_again_is_still_offered(client, stubbed):
    loop, run_id, _ = failed_run(client, stubbed)
    read_all(client, stubbed, loop, [])
    assert runs.get(run_id)["result"]["retry"]["app_ids"] == [YUKA, SUPPCO]


def test_a_read_button_goes_when_a_later_run_read_its_apps(raw, client, stubbed):
    loop = make_loop()
    read_all(client, stubbed, loop)
    # Read before, and offered all the same because the user asked.
    chat_id = s.create_chat("x", [cards.assistant("Read?", choices=cards.read_choices(s.get_loop(loop), [YUKA, SUPPCO]))])
    assert not last(raw, chat_id)["choices"][0]["used"]
    read_all(client, stubbed, loop, [YUKA], app_ids=[YUKA])
    assert last(raw, chat_id)["choices"][0]["price_usd"] == .28
    read_all(client, stubbed, loop, [SUPPCO], app_ids=[SUPPCO])
    assert all(c["used"] for c in last(raw, chat_id)["choices"])


def test_sorting_is_offered_only_while_findings_wait(raw, client, stubbed):
    loop = make_loop()
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [NEED]})

    def down(*a):
        raise RuntimeError("down")
    stubbed.setattr(agent, "group_loop_findings", down)
    url = f"/api/chats/{stored(loop, run_scope='full', total_apps=2, estimate_usd=0.46)[0]}"
    raw.post(url + "/actions/" + raw.get(url).json()["turns"][0]["cards"][0]["card_id"], json={"price_usd": 0.46})
    agent.work(raw.launches[-1])
    offered = raw.get(url).json()["turns"][-1]["choices"]
    sort = next(c for c in offered if c["kind"] == "regroup")
    assert not sort["used"]
    with s.get_connection(s.DB_PATH) as conn:
        assert runs.ungrouped(conn, loop)
        conn.execute("DELETE FROM findings")
    assert runs.get(raw.launches[-1])["result"]["regroup"] is None
    before = list(raw.launches)
    turns = raw.post(f"{url}/actions/{sort['action_id']}", json={"price_usd": 9}).json()["turns"]
    assert next(c for c in turns[-1]["choices"] if c["kind"] == "regroup")["used"] and raw.launches == before
