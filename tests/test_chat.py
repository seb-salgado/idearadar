"""The chat: what Claude's answer becomes, and what approving a card does.
Claude and the App Store are faked, so nothing is spent."""
import json
from types import SimpleNamespace

import pytest

import backend.api as api
import backend.storage as storage
from backend.chat import PLAN_QUESTION, claude_messages, next_turn
from backend.storage import (
    init_db, init_findings_db, init_grouping_db, init_loops_db, init_runs_db, migrate_loop_id_columns, migrate_v2,
)
from tests.clicks import Clicks

STORE = {n: {"id": i, "name": n, "icon_url": f"{i}.png"} for n, i in
         {"Lose It!": "10", "Noom": "11", "Yazio": "12", "Calm": "13"}.items()}
CALORIES = {"id": 3, "name": "Calorie trackers", "category": "calorie tracking", "schedule": "off", "running": False,
            "apps": [{"id": "1", "name": "Cal AI", "icon_url": None}, {"id": "2", "name": "MyFitnessPal", "icon_url": None}]}


def find(term):
    return [STORE[term]] if term in STORE else []


def change(loop="Calorie trackers", **asked):
    return "propose_change", {"loop": loop, **asked}


def new_loop(name="Calm apps", category="meditation", apps=("Calm",), **asked):
    return "propose_loop", {"name": name, "category": category, "apps": list(apps), **asked}


def answer(*calls, reply="Have a look.", title="Changes", choices=()):
    """One reply of Claude's: its tool calls, if any, then its words."""
    return [*([list(calls)] if calls else []), {"text": reply, "choices": list(choices), "title": title}]


class FakeClaude:
    """Plays back rounds: a list is tool calls, a dict a call of the reply tool, text
    is words without a call and an exception is raised."""
    def __init__(self, *answers, stop_reason=None):
        self.rounds = [r for a in answers for r in (a if isinstance(a, list) and type(a[0]) is not tuple else [a])]
        self.stop_reason, self.sent, self.messages, self.options = stop_reason, [], self, []

    def with_options(self, **options):
        self.options.append(options)
        return self

    def create(self, **kwargs):
        self.sent.append({**kwargs, "messages": list(kwargs["messages"])})
        now = self.rounds.pop(0)
        if isinstance(now, Exception):
            raise now
        if isinstance(now, dict):
            now = [("reply", now)]
        if isinstance(now, list):
            return SimpleNamespace(stop_reason=self.stop_reason or "tool_use", content=[
                SimpleNamespace(type="thinking", thinking="", signature="s"),
                *(SimpleNamespace(type="tool_use", id=f"t{i}", name=n, input=given) for i, (n, given) in enumerate(now))])
        return SimpleNamespace(stop_reason=self.stop_reason or "end_turn", content=[SimpleNamespace(type="text", text=now)])

    def results(self, n=-1):
        """What the tools answered, as the round after them reads it."""
        said = self.sent[n]["messages"][-1]["content"]
        return [(r["is_error"], r["content"]) for r in said]


def ask(*calls, before=(), loops=(CALORIES,), claude=None, text="hi", **more):
    turns = [*before, {"kind": "user", "text": text}]
    claude = claude or FakeClaude(answer(*calls, **more))
    result = next_turn(claude, turns, list(loops), find)
    return {**result, "told": claude.results() if calls else []}


def kinds(result, n=0):
    return [(c["kind"], c["app"]["name"] if "app" in c else c.get("to")) for c in result["turn"]["edits"][n]["changes"]]


def card(state="open", **what):
    """A turn whose card proposes `what` for the calorie loop."""
    return {"kind": "assistant", "text": "x", "cards": [{
        "card_id": "c", "kind": "change", "state": state, "name": "Calorie trackers", "loop_id": 3, "add": [],
        "remove": [], "limits": None, "schedule": None, "new_name": None, "new_category": None, "run_scope": "none", **what}]}


NOOM = {"add": [STORE["Noom"]]}


# ── Claude's answer, as a turn ───────────────────────────────────────────────

def test_changes_to_one_loop_are_one_card():
    r = ask(change(add_apps=["Lose It!"], remove_apps=["cal ai"], schedule="weekly", run="whole_loop"))
    assert kinds(r) == [("remove", "Cal AI"), ("add", "Lose It!"), ("schedule", "weekly"), ("run", None)]
    assert r["turn"]["edits"][0]["changes"][2]["from"] == "off"
    assert r["turn"]["edits"][0]["changes"][3]["estimate_usd"] == 0.46    # two apps
    assert r["turn"]["checked"] == 1


def test_unapproved_changes_carry_into_the_next_card():
    assert kinds(ask(change(new_name="Food"), before=[card(**NOOM)])) == [("add", "Noom"), ("name", "Food")]


def test_approved_or_cancelled_changes_do_not_carry():
    for settled in ("approved", "dismissed"):
        assert kinds(ask(change(new_name="Food"), before=[card(settled, **NOOM)])) == [("name", "Food")]


def test_withdrawing_part_of_a_card_keeps_the_rest():
    before = [card(**NOOM, run_scope="full")]
    assert kinds(ask(change(take_back=["run"]), before=before)) == [("add", "Noom")]


def test_a_card_with_nothing_left_is_cancelled():
    for asked in (("drop_card", {}), change(remove_apps=["Noom"])):
        r = ask(asked, before=[card(**NOOM)])
        assert "edits" not in r["turn"] and r["cancel"] == [3]


def test_what_cannot_be_done_is_told_before_the_reply():
    r = ask(change(add_apps=["Nope", "Lose It!"], remove_apps=["Bumble"]))
    assert kinds(r) == [("add", "Lose It!")]
    (failed, told), = r["told"]
    assert not failed and "Nope" in told and "Bumble" in told
    r = ask(change(add_apps=["Nope"]))
    assert r["told"][0][0] and "edits" not in r["turn"]


def test_a_full_loop_takes_an_app_only_after_a_removal():
    full = {**CALORIES, "apps": [{"id": str(i), "name": f"App {i}", "icon_url": None} for i in range(8)]}
    assert "full" in ask(change(add_apps=["Noom"]), loops=[full])["told"][0][1]
    assert len(kinds(ask(change(add_apps=["Noom"], remove_apps=["App 3"]), loops=[full]))) == 2


def test_a_running_or_empty_loop_is_not_run():
    for loop in ({**CALORIES, "running": True}, {**CALORIES, "apps": []}):
        assert "edits" not in ask(change(run="whole_loop"), loops=[loop])["turn"]


def test_a_loop_that_does_not_exist_is_refused():
    r = ask(change("Dating", run="whole_loop"))
    assert "edits" not in r["turn"] and r["told"][0][0] and "Calorie trackers" in r["told"][0][1]


def test_a_plan_keeps_only_real_apps():
    r = ask(new_loop(apps=["Calm", "Nope"]))
    assert [a["name"] for a in r["turn"]["plan"]["apps"]] == ["Calm"]
    assert r["turn"]["plan"]["estimate_usd"] == 0.28
    assert "Nope" in r["told"][0][1] and r["turn"]["text"].endswith(PLAN_QUESTION)


def test_claude_reads_what_became_of_each_card():
    sent = claude_messages([
        {"kind": "user", "text": "a"}, card("approved", **NOOM),
        {"kind": "error", "text": "oops"}, card("replaced", **NOOM), card(**NOOM)], [CALORIES])
    assert [m["role"] for m in sent] == ["user"] + ["assistant", "user"] * 3
    assert "oops" not in str(sent)
    assert ["approved" in sent[2]["content"], "replaced" in sent[4]["content"], "waiting" in sent[6]["content"]] == [True] * 3


def test_a_reply_cut_short_is_an_error():
    with pytest.raises(ValueError):
        ask(claude=FakeClaude(answer(), stop_reason="max_tokens"))


# ── The API ──────────────────────────────────────────────────────────────────

@pytest.fixture
def app(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    for init in (init_db, migrate_v2, init_findings_db, init_runs_db, init_loops_db, migrate_loop_id_columns, init_grouping_db):
        init(path)
    monkeypatch.setattr(storage, "DB_PATH", path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(api, "load_dotenv", lambda *a, **k: None)
    runs = []
    monkeypatch.setattr(api, "_start_run", runs.append)
    api._replying.clear()

    def replies(*answers):
        claude = FakeClaude(*answers)
        monkeypatch.setattr(api, "create_client", lambda key: claude)
        monkeypatch.setattr(api, "next_turn", lambda c, t, l: next_turn(c, t, l, find))
        return claude

    loop_id = storage.create_loop({"name": "Calorie trackers", "category": "calorie tracking",
                                   "curated_apps": ["1", "2"], "app_names": {"1": "Cal AI", "2": "MyFitnessPal"}})
    return SimpleNamespace(client=Clicks(api.app), replies=replies, runs=runs, loop_id=loop_id)


def say(app, text="hi", chat=None):
    path = f"/api/chats/{chat}/messages" if chat else "/api/chats"
    response = app.client.post(path, json={"text": text})
    assert response.status_code == 200, response.text
    # The test client runs the reply before it returns, so it's there already.
    return app.client.get(f"/api/chats/{response.json()['id']}").json()


def test_approving_a_card_changes_the_loop_and_is_logged_with_its_chat(app):
    app.replies(answer(change(add_apps=["Noom"], remove_apps=["Cal AI"], schedule="monthly",
                              new_name="Food", run="whole_loop"), title="Food changes"))
    chat = say(app)
    assert (chat["title"], chat["replying"]) == ("Food changes", False)
    assert storage.get_loop(app.loop_id)["curated_apps"] == ["1", "2"] and app.runs == []

    url = f"/api/chats/{chat['id']}/actions/c_1_0"
    for _ in range(2):    # A second click changes and pays for nothing more.
        settled = app.client.post(url).json()["turns"][1]["edits"][0]["settled"]
        assert settled["as"] == "done"
    loop = storage.get_loop(app.loop_id)
    assert (loop["name"], loop["curated_apps"], loop["schedule_interval"]) == ("Food", ["2", "11"], "monthly")
    assert app.runs == [storage.get_current_run(loop_id=app.loop_id)["run_id"]]

    activity = app.client.get(f"/api/activity?loop_id={app.loop_id}").json()
    assert [(c["what"], c["chat_id"]) for c in activity["changes"]] == [("added", chat["id"]), ("removed", chat["id"])]
    assert {(e["what"], e["value"], e["chat_id"]) for e in activity["events"]} == {
        ("schedule", "monthly", chat["id"]), ("name", "Food", chat["id"]), ("run", None, chat["id"])}


def test_a_replaced_card_cannot_be_approved(app):
    app.replies(answer(change(run="whole_loop")), answer(change(new_name="Food")))
    chat = say(app, chat=say(app)["id"])
    assert app.client.post(f"/api/chats/{chat['id']}/actions/c_1_0").status_code == 409
    assert app.runs == []


def test_a_card_that_cannot_happen_changes_nothing(app):
    app.replies(answer(change(new_name="Food", run="whole_loop")))
    chat = say(app)
    storage.create_run(api._now(), api._now(), loop_id=app.loop_id)
    response = app.client.post(f"/api/chats/{chat['id']}/actions/c_1_0")
    assert response.status_code == 409 and response.json()["detail"]["code"] == "already_running"
    assert storage.get_loop(app.loop_id)["name"] == "Calorie trackers"


def test_starting_a_plan_makes_one_loop_and_one_run(app):
    app.replies(answer(new_loop()))
    chat = say(app)
    for _ in range(2):
        started = app.client.post(f"/api/chats/{chat['id']}/actions/c_1_plan").json()["turns"][1]["started"]
    loop = storage.get_loop(started["loop_id"])
    assert (loop["name"], loop["app_names"], loop["schedule_enabled"]) == ("Calm apps", {"13": "Calm"}, False)
    assert app.runs == [storage.get_current_run(loop_id=loop["id"])["run_id"]] and len(storage.get_loops()) == 2


def test_a_failed_reply_is_kept_as_an_error(app):
    app.replies()    # Nothing to answer with, so the call raises.
    chat = say(app)
    turn = chat["turns"][-1]
    assert turn["kind"] == "error" and turn["text"] == api.NO_REPLY and not chat["replying"]
    assert turn["status"] == "failed" and turn["error"]["message"] == api.NO_REPLY


def test_no_key_says_so(app, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert say(app)["turns"][-1]["text"] == api.NO_KEY


def test_nothing_is_written_or_approved_while_claude_answers(app):
    app.replies(answer(change(run="whole_loop")))
    chat = say(app)
    api._replying.add(chat["id"])
    assert app.client.post(f"/api/chats/{chat['id']}/messages", json={"text": "x"}).status_code == 409
    assert app.client.post(f"/api/chats/{chat['id']}/actions/c_1_0").status_code == 409


def test_a_deleted_chat_leaves_its_loop_and_its_id_is_not_reused(app):
    app.replies(answer(), answer())
    first = say(app)["id"]
    app.client.delete(f"/api/chats/{first}")
    assert app.client.get("/api/chats").json() == [] and storage.get_loop(app.loop_id)
    assert say(app)["id"] > first


def test_the_run_a_chat_started_is_the_first_since(app):
    assert app.client.get("/api/runs/since", params={"loop_id": app.loop_id, "at": "2026-01-02"}).json() is None
    now = api._now()
    storage.create_run("old", "2026-01-01T00:00:00+00:00", loop_id=app.loop_id)
    storage.create_run("mine", now, loop_id=app.loop_id)
    storage.append_run_log("mine", "Reading Noom")
    run = app.client.get("/api/runs/since", params={"loop_id": app.loop_id, "at": now}).json()
    assert (run["status"], run["progress"]) == ("running", "Reading Noom")


def test_the_top_bars_schedule_is_logged_without_a_chat(app):
    for _ in range(2):    # Saving the same schedule again is no change.
        app.client.patch(f"/api/loops/{app.loop_id}", json={"schedule_enabled": True, "schedule_interval": "weekly"})
    events = storage.get_loop_events(app.loop_id)
    assert [(e["what"], e["value"], e["chat_id"]) for e in events] == [("schedule", "weekly", None)]


def test_an_older_database_gets_the_chat_column(tmp_path):
    path = tmp_path / "old.db"
    init_loops_db(path)
    with storage.get_connection(path) as conn:
        conn.execute("ALTER TABLE loop_changes DROP COLUMN chat_id")
    init_loops_db(path)
    storage.add_loop_change(1, "added", "1", "A", {}, path, chat_id=5)
    assert storage.get_loop_changes(1, path)[0]["chat_id"] == 5


def test_existing_loop_price_uses_its_limits():
    limits = {"max_age_days": 90, "max_stars": 3, "max_reviews_per_app": None}
    result = ask(change(run="whole_loop"), loops=[dict(CALORIES, limits=limits)])
    assert result["turn"]["edits"][0]["changes"][0]["estimate_usd"] == 1.18


def test_a_waiting_reply_says_what_it_is_doing(monkeypatch):
    """The chat's line follows the reply's own steps, and never outlives it."""
    from backend import chat as chat_module

    said = []
    token = chat_module.on_step.set(said.append)
    try:
        reply = chat_module._Reply([], [], lambda term: [{"id": "1", "name": term}], float("inf"))
        reply.use("search_app_store", {"term": "Calm"})
    finally:
        chat_module.on_step.reset(token)
    assert said == [chat_module.SEARCHING]

    pending = dict(api._pending())
    monkeypatch.setitem(api._doing, 7, said[0])
    shown = api._chat_response({"id": 7, "turns": [{"role": "user", "text": "Calm"}, pending]})["turns"]
    assert "doing" not in shown[0] and shown[1]["doing"] == "Searching the App Store"
    assert "doing" not in pending


def test_a_hello_has_nothing_to_say_while_it_waits(monkeypatch):
    """Only real work gets a line: a first round that just answers says nothing."""
    from backend import chat as chat_module

    said = []
    token = chat_module.on_step.set(said.append)
    try:
        next_turn(FakeClaude(answer(reply="Hi! What do you want to look into?")), [{"kind": "user", "text": "hi"}], [], lambda t: [])
    finally:
        chat_module.on_step.reset(token)
    assert said == []
