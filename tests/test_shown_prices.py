"""Rule 12: what runs never costs more than what was shown, and what is shown
always counts the same apps as what runs."""
import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend import agent, api, cards, chat as chat_module, runs, storage as s
from tests.test_agent_run import db, stubbed, make_loop, review, SUPPCO, YUKA
from tests.test_chat import FakeClaude, answer, find
from tests.test_loop_reads import limits
from tests.test_run_actions import card_url, client, plan
from tests.test_run_regressions import proposals


@pytest.fixture
def raw(client):
    """Sends only what it's told to, unlike `client`."""
    http = TestClient(api.app)
    http.launches = client.launches
    return http


def post(http, url, body, method="POST"):
    return http.request(method, url, content=body, headers={"content-type": "application/json"})


def code(response):
    return response.json()["detail"]["code"]


def failed_run(client, stubbed, loop=None, read=()):
    """A run started from a chat in which no app but `read` could be read. Returns (loop, run id, chat id)."""
    loop = loop or make_loop()
    url = proposals(loop, run=True)
    client.post(url + "c_0_0")
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [review(a, 1) for a in read])
    agent.work(client.launches[-1])
    return loop, client.launches[-1], int(url.split("/")[3])


BAD = [None, "{}", '{"price_usd": null}', '{"price_usd": "NaN"}', '{"price_usd": "0.28"}', '{"price_usd": NaN}',
       '{"price_usd": Infinity}', '{"price_usd": 1e999}', '{"price_usd": -1}', '{"price_usd": true}', '{"price_usd": [9]}']


@pytest.mark.parametrize("body", BAD)
def test_every_start_needs_the_price_it_showed(raw, client, stubbed, body):
    loop, run_id, chat_id = failed_run(client, stubbed)
    retry = client.get(f"/api/chats/{chat_id}").json()["turns"][-1]["choices"][0]
    before = list(client.launches), s.get_chats()
    for url in (f"/api/loops/{loop}/run", f"/api/runs/{run_id}/regroup", card_url(client, plan()),
                proposals(loop, run=True) + "c_0_0", f"/api/chats/{chat_id}/actions/{retry['action_id']}"):
        answer_ = post(raw, url, body)
        assert (answer_.status_code, code(answer_)) == (422, "invalid_price"), url
    assert client.launches == before[0] and s.get_chats()[-1] == before[1][-1]
    assert len(s.get_loops()) == 1


def test_a_huge_price_is_only_a_high_one(raw):
    assert post(raw, f"/api/loops/{make_loop()}/run", '{"price_usd": 1' + "0" * 400 + "}").status_code == 200


def test_what_starts_nothing_needs_no_price(raw, client, stubbed):
    loop, _, chat_id = failed_run(client, stubbed)
    turns = raw.post(proposals(loop) + "c_0_0").json()["turns"]
    assert [c["label"] for c in turns[-1]["choices"]] == ["Read now", "Not now"]
    other = s.get_chats()[0]
    not_now = turns[-1]["choices"][1]["action_id"]
    assert raw.post(f"/api/chats/{other['id']}/actions/{not_now}").status_code == 200


@pytest.mark.parametrize("body", BAD)
def test_turning_a_schedule_on_needs_the_price_of_its_runs(raw, body):
    loop = make_loop()
    url = f"/api/loops/{loop}"
    fields = {"schedule_enabled": True, "schedule_interval": "weekly"}
    on = json.dumps(fields)[:-1] + (", " + body[1:] if body and body != "{}" else "}")
    refused = post(raw, url, on, "PATCH")
    assert (refused.status_code, code(refused)) == (422, "invalid_price")
    assert not s.get_loop(loop)["schedule_enabled"] and s.get_loop(loop)["revision"] == 1


def test_a_schedule_never_costs_more_than_was_shown(raw):
    loop = make_loop()
    url = f"/api/loops/{loop}"
    on = {"schedule_enabled": True, "schedule_interval": "weekly"}
    shown = raw.get(url).json()["full_run_estimate_usd"]
    s.update_loop(loop, limits=limits(200))
    refused = raw.patch(url, json={**on, "price_usd": shown})
    assert (refused.status_code, code(refused)) == (409, "price_changed")
    now = refused.json()["detail"]["price_usd"]
    assert now == raw.get(url).json()["full_run_estimate_usd"] > shown and not s.get_loop(loop)["schedule_enabled"]
    # Limits sent along count too.
    assert code(raw.patch(url, json={**on, "limits": limits(None), "price_usd": now})) == "price_changed"
    assert s.get_loop(loop)["limits"] == limits(200)
    assert raw.patch(url, json={**on, "price_usd": now}).json()["schedule_enabled"]
    # On already: another interval, a rename or turning it off needs none.
    for change in ({"schedule_enabled": True, "schedule_interval": "monthly"}, {"schedule_interval": "biweekly"},
                   {"name": "Pills"}, {"schedule_enabled": False}):
        assert raw.patch(url, json=change).status_code == 200


def test_the_old_ways_to_start_are_gone(raw):
    chat_id = plan()
    for url in ("/api/run", f"/api/chats/{chat_id}/turns/0/start", f"/api/chats/{chat_id}/turns/0/edits/0"):
        assert raw.post(url, json={"approve": True, "price_usd": 9}).status_code in (404, 405)


def test_a_plan_made_dearer_in_another_tab_does_not_start_at_the_old_price(raw, client):
    url = card_url(client, plan())
    raw.patch(url.replace("actions", "cards"), json={"limits": limits(200)})
    refused = raw.post(url, json={"price_usd": .28})
    assert (refused.status_code, code(refused)) == (409, "price_changed") and not client.launches and not s.get_loops()
    card, = refused.json()["detail"]["chat"]["turns"][-1]["cards"]
    assert (card["state"], card["estimate_usd"]) == ("open", 0.46)
    # Limits sent with the click count too.
    assert code(raw.post(url, json={"price_usd": 0.46, "limits": limits(None)})) == "price_changed"
    assert raw.post(url, json={"price_usd": 0.46}).status_code == 200 and len(client.launches) == 1


def test_a_retry_counts_the_apps_it_reads(raw, client, stubbed):
    loop = s.create_loop({"name": "Three", "curated_apps": [YUKA, SUPPCO, "3"]})
    loop, run_id, chat_id = failed_run(client, stubbed, loop, read=["3"])

    def retry():
        run = raw.get(f"/api/runs/{run_id}").json()["result"]["retry"]
        return raw.get(f"/api/chats/{chat_id}").json()["turns"][-1]["choices"][0], run
    offered, run = retry()
    assert (offered["label"], offered["price_usd"], run) == ("Retry both", 0.46, dict(app_ids=[YUKA, SUPPCO], estimate_usd=0.46))
    s.update_loop(loop, curated_apps=[YUKA, "3"])
    offered, run = retry()
    assert (offered["label"], offered["price_usd"], run) == ("Try again", .28, dict(app_ids=[YUKA], estimate_usd=.28))
    s.update_loop(loop, curated_apps=["3"])
    offered, run = retry()
    assert offered["used"] and run is None
    s.update_loop(loop, curated_apps=[YUKA, "3"])
    offered, _ = retry()
    turns = raw.post(f"/api/chats/{chat_id}/actions/{offered['action_id']}", json={"price_usd": .28}).json()["turns"]
    assert turns[-2]["text"] == "Try again"
    assert [a["app_id"] for a in runs.get(client.launches[-1])["apps"]] == [YUKA]


def test_read_now_counts_the_apps_it_reads(raw, client):
    loop = make_loop()
    turn = cards.assistant("Read?", choices=cards.read_choices(s.get_loop(loop), [YUKA, SUPPCO], True))
    url = f"/api/chats/{s.create_chat('Test', [turn])}"
    shown = lambda: [(c["label"], c["price_usd"], c["used"]) for c in raw.get(url).json()["turns"][0]["choices"]]
    assert shown() == [("Retry both", 0.46, False), ("Not now", None, False)]
    s.update_loop(loop, curated_apps=[YUKA])
    assert shown()[0] == ("Try again", .28, False)
    s.update_loop(loop, curated_apps=["9"])
    assert [used for *_, used in shown()] == [True, True]


def test_a_dearer_schedule_shows_its_price(client):
    """Also when the card doesn't touch the schedule itself."""
    loop = make_loop()
    s.update_loop(loop, schedule_enabled=1, schedule_interval="weekly")

    def price(**what):
        card = dict(kind="change", add=[], remove=[], limits=None, schedule=None, run_scope="none", total_apps=2)
        cards.price(card := {**card, **what}, s.get_loop(loop))
        return card["schedule_estimate_usd"]
    assert price(limits=limits(200)) == 0.82 and price(add=[{"id": "1"}], total_apps=3) == 0.64
    assert price(schedule="monthly") == 0.46
    assert price() is price(limits=limits(50)) is price(total_apps=1) is price(limits=limits(200), schedule="off") is None
    s.update_loop(loop, schedule_enabled=0)
    assert price(limits=limits(200)) is None


def test_dates_are_written_as_the_app_does(client, monkeypatch):
    loop = make_loop()
    monkeypatch.setattr(cards, "with_next_run", lambda loops, conn: [dict(loops[0], next_run_at="2026-12-30T12:00:00+00:00")])
    text = client.post(proposals(loop) + "c_0_0").json()["turns"][-1]["text"]
    assert text == "Added. Do you want me to read its reviews now? The next scheduled run is on Dec 30."


@pytest.mark.parametrize("running", [True, False])
def test_removing_an_app_during_a_run_says_the_run_still_reads_it(client, running):
    loop = make_loop()
    if running:
        client.post(f"/api/loops/{loop}/run")
    edit = dict(loop_id=loop, loop_name="Supplements", base_revision=1, changes=[
        {"kind": "remove", "app": {"id": YUKA, "name": "Yuka", "icon_url": None}}])
    chat_id = s.create_chat("Test", [dict(kind="assistant", text="OK", edits=[edit])])
    last = client.post(f"/api/chats/{chat_id}/actions/c_0_0").json()["turns"][-1]
    if running:
        assert last["text"] == "Removed Yuka. The run going now still includes Yuka. The next one won’t." and last["choices"] == []
    else:
        assert last["text"] == "Removed Yuka."


def test_activity_of_a_loop_being_deleted_is_gone(client):
    loop = make_loop()
    client.post(f"/api/loops/{loop}/run")
    assert client.delete(f"/api/loops/{loop}").status_code == 202
    for url in (f"/api/activity?loop_id={loop}", f"/api/loops/{loop}/runs"):
        response = client.get(url)
        assert (response.status_code, code(response)) == (410, "loop_deleted")


# ── What changed while Claude was answering ──────────────────────────────────

def reply_while(stubbed, client, loop, happens, *calls):
    """The turn that is saved when `happens` comes between Claude's answer and the save."""
    stubbed.setenv("ANTHROPIC_API_KEY", "test")
    stubbed.setattr(api, "load_dotenv", lambda *a, **k: None)
    stubbed.setattr(api, "create_client", lambda key: FakeClaude(answer(*calls, reply="Here it is.")))

    def slow(claude, turns, loops):
        result = chat_module.next_turn(claude, turns, loops, find)
        happens()
        return result
    stubbed.setattr(api, "next_turn", slow)
    chat = client.post("/api/chats", json={"text": "hi"}).json()
    return client.get(f"/api/chats/{chat['id']}").json()["turns"][-1]


ADD = "propose_change", {"loop": "Supplements", "add_apps": ["Noom"], "new_name": "Pills"}
READ = "offer_read", {"loop": "Supplements", "apps": ["Yuka"]}


@pytest.mark.parametrize("call", [ADD, READ])
def test_a_loop_deleted_during_the_reply_leaves_nothing_to_click(client, stubbed, call):
    loop = make_loop()
    s.update_loop(loop, app_names={YUKA: "Yuka", SUPPCO: "SuppCo"})
    turn = reply_while(stubbed, client, loop, lambda: client.delete(f"/api/loops/{loop}"), call)
    assert turn["cards"] == turn["choices"] == [] and "deleted" in turn["text"] and turn["status"] == "done"


def test_a_loop_changed_during_the_reply_gets_a_card_that_fits(client, stubbed):
    loop = make_loop()
    turn = reply_while(stubbed, client, loop, lambda: s.update_loop(loop, name="Pills"), ADD)
    card, = turn["cards"]
    assert (card["state"], card["new_name"], card["base_revision"], [a["name"] for a in card["add"]]) == ("open", None, 2, ["Noom"])
    assert "changed while" in turn["text"]


def test_a_name_taken_during_the_reply_is_not_offered(client, stubbed):
    loop = make_loop()
    turn = reply_while(stubbed, client, loop, lambda: s.create_loop({"name": "pills"}), ADD)
    assert turn["cards"][0]["new_name"] is None
    turn = reply_while(stubbed, client, loop, lambda: s.create_loop({"name": "CALM apps"}),
                       ("propose_loop", {"name": "Calm apps", "category": "x", "apps": ["Calm"]}))
    assert turn["cards"] == [] and "Calm apps" in turn["text"]


def test_an_app_removed_during_the_reply_is_not_offered(client, stubbed):
    loop = make_loop()
    s.update_loop(loop, app_names={YUKA: "Yuka", SUPPCO: "SuppCo"})
    turn = reply_while(stubbed, client, loop, lambda: s.update_loop(loop, curated_apps=[SUPPCO]), READ)
    assert turn["choices"] == [] and "removed" in turn["text"]


def test_a_card_that_turns_a_schedule_on_needs_the_price_of_its_runs(raw):
    """It starts no run itself, like the switch on the loop page."""
    loop = make_loop()

    def card(schedule, *more):
        edit = dict(loop_id=loop, loop_name="Supplements", base_revision=s.get_loop(loop)["revision"],
                    changes=[{"kind": "schedule", "to": schedule}, *more])
        turns = [dict(kind="assistant", text="OK", edits=[edit])]
        with s.snapshot() as conn:    # Saved with its card, as a reply is.
            cards.normalize(conn, {"turns": turns})
        return f"/api/chats/{s.create_chat('Test', turns)}/actions/c_0_0"
    url = card("weekly")
    assert raw.get(url.split("/actions")[0]).json()["turns"][0]["cards"][0]["schedule_estimate_usd"] == 0.46
    for body in BAD:
        assert code(post(raw, url, body)) == "invalid_price"
    refused = raw.post(url, json={"price_usd": .28})
    assert (refused.status_code, code(refused)) == (409, "price_changed") and not s.get_loop(loop)["schedule_enabled"]
    assert refused.json()["detail"]["price_usd"] == 0.46 and refused.json()["detail"]["chat"]
    # Dearer limits on the loop itself replace the card.
    s.update_loop(loop, limits=limits(200))
    refused = raw.post(url, json={"price_usd": 0.46})
    assert code(refused) == "card_outdated" and not s.get_loop(loop)["schedule_enabled"]
    new, = refused.json()["detail"]["chat"]["turns"][-1]["cards"]
    assert new["schedule_estimate_usd"] == 0.82
    url = url.replace("c_0_0", new["card_id"])
    assert raw.post(url, json={"price_usd": 0.82}).status_code == 200 and s.get_loop(loop)["schedule_enabled"]
    # On already, or turned off: none.
    for schedule in ("monthly", "off"):
        assert raw.post(card(schedule)).status_code == 200
