from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Event

import pytest

from backend import api, agent, scheduler, storage as s
from tests.clicks import Clicks
from tests.test_agent_run import db, stubbed, make_loop, SUPPCO, YUKA, NEED
from tests.test_loop_reads import limits


@pytest.fixture
def client(db, stubbed, no_real_agent):
    launches = []
    stubbed.setattr(api, "_start_run", launches.append)
    no_real_agent.append(lambda cmd: launches.append(cmd[-1]))
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: "{}")
    client = Clicks(api.app)
    client.launches = launches
    return client


def race(*calls):
    barrier = Barrier(len(calls))
    def go(call):
        barrier.wait(3)
        return call()
    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(go, calls))


def plan():
    return s.create_chat("Test", [{"kind": "assistant", "text": "OK", "checked": 1,
        "plan": {"name": "First", "category": "x", "reads": limits(100),
                 "apps": [{"id": YUKA, "name": "Yuka", "icon_url": "a.png"}]}}])


def card_url(client, chat_id):
    turn = client.get(f"/api/chats/{chat_id}").json()["turns"][-1]
    assert (turn["status"], turn["error"], turn["searched_apps"]) == ("done", None, 1)
    return f"/api/chats/{chat_id}/actions/" + turn["cards"][0]["card_id"]


def test_parallel_approvals_and_patch(client, db):
    cid = plan()
    url = card_url(client, cid)
    patch = url.replace("/actions/", "/cards/")
    assert client.patch(patch, json={"limits": limits(1)}).json()["detail"]["code"] == "invalid_limits"
    assert client.patch(patch, json={"limits": limits(50)}).json()["turns"][0]["cards"][0]["estimate_usd"] == .19
    replies = race(lambda: client.post(url), lambda: client.post(url))
    assert replies[0].json() == replies[1].json()
    turns = replies[0].json()["turns"]
    assert [t["role"] for t in turns] == ["assistant", "user", "run"]
    assert turns[1]["text"] == "Start watchlist"
    run_id = turns[0]["cards"][0]["run_id"]
    assert client.launches == [run_id] and turns[-1]["run_id"] == run_id
    loop, = s.get_loops()
    assert loop["limits"] == limits(50)
    from backend import runs
    run = runs.get(run_id)
    assert run["apps"][0]["icon_url"] == "a.png"
    assert run["state"] == "starting" and all(step["state"] == "waiting" for step in run["steps"])
    assert run["chat"]["chat_id"] == cid
    agent.work(run_id)
    assert client.post(url).json()["turns"][-1]["role"] == "result"


def test_apps_picked_on_the_card_are_the_ones_it_starts_with(client):
    url = card_url(client, plan())
    patch = url.replace("/actions/", "/cards/")
    app = lambda n: {"id": str(n), "name": f"App {n}", "icon_url": None}
    yuka = {"id": YUKA, "name": "Yuka", "icon_url": "a.png"}
    before = client.get(url.split("/actions/")[0]).json()["turns"][0]["cards"][0]
    for bad in ([], None, "x", [{"id": "3"}], [{"id": "x", "name": "Letters"}]):
        assert client.patch(patch, json={"apps": bad}).json()["detail"]["code"] == "invalid_loop"
    assert client.patch(patch, json={"apps": [app(n) for n in range(9)]}).json()["detail"]["code"] == "loop_full"
    card = client.patch(patch, json={"apps": [yuka, app(3), app(3)]}).json()["turns"][0]["cards"][0]
    assert card["apps"] == [yuka, app(3)] and card["limits"] == before["limits"]
    assert card["estimate_usd"] > before["estimate_usd"]
    assert client.post(url).status_code == 200
    loop, = s.get_loops()
    assert loop["curated_apps"] == [YUKA, "3"]
    assert client.patch(patch, json={"apps": [yuka]}).json()["detail"]["code"] == "card_not_open"


def test_refusal_rolls_back_everything(client):
    loop = make_loop()
    url = card_url(client, plan())
    run = client.post(f"/api/loops/{loop}/run").json()
    assert client.post(url).json()["detail"]["code"] == "another_run"
    assert len(s.get_loops()) == 1 and len(s.get_chats()[0]["turns"]) == 1
    assert client.post(f"/api/loops/{loop}/run").json()["detail"]["code"] == "already_running"
    assert client.launches == [run["id"]]


def test_schedule_vs_click(client, db):
    loop = make_loop()
    s.update_loop(loop, schedule_enabled=True)
    with s.get_connection(db) as c:
        c.execute("UPDATE loops SET schedule_from='2025-01-01T00:00:00+00:00'")
    due, click = race(scheduler.check_due_loops, lambda: client.post(f"/api/loops/{loop}/run"))
    run, = s.get_run_history(loop)
    assert client.launches == [run["run_id"]]
    assert (due, click.status_code) in [(None, 200), (loop, 409)]


def test_stale_change_revalidated_and_read_now_only_added(client):
    loop = make_loop()
    cid = s.create_chat("Test", [{"kind": "assistant", "text": "OK", "checked": 1,
        "edits": [{"loop_id": loop, "loop_name": "Supplements", "changes": [
            {"kind": "add", "app": {"id": "3", "name": "Added", "icon_url": None}}]}]}])
    url = card_url(client, cid)
    s.update_loop(loop, name="New", curated_apps=[YUKA])
    r = client.post(url)
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "card_outdated"
    card = detail["chat"]["turns"][-1]["cards"][-1]
    assert card["name"] == "New" and card["total_apps"] == 2 and card["base_revision"] == 2
    action = f"/api/chats/{cid}/actions/"
    turns = client.post(action + card["card_id"]).json()["turns"]
    assert turns[-2]["text"] == "Add app"
    choices = turns[-1]["choices"]
    assert [c["label"] for c in choices] == ["Read now", "Not now"]
    turns = client.post(action + choices[0]["action_id"]).json()["turns"]
    assert all(c["used"] for c in turns[-3]["choices"])
    assert turns[-2]["text"] == "Read now"
    run, = s.get_run_history(loop)
    assert run["scope"] == "subset" and [a["app_id"] for a in run["apps"]] == ["3"]


def cut_short(run_id):
    """Its process has gone."""
    from backend import runs
    with s.transaction() as conn:
        runs.interrupt(conn, run_id)


def test_launch_failure_and_crash_before_launch(client, stubbed):
    loop = make_loop()
    def fail(run_id):
        assert s.get_current_run()["run_id"] == run_id
        raise OSError("no process")
    stubbed.setattr(api, "_start_run", fail)
    run = client.post(f"/api/loops/{loop}/run").json()
    assert run["state"] == "interrupted" and run["error"]
    from backend import runs
    committed, release = Event(), Event()
    def crash(run_id):
        committed.set()
        release.wait(3)
        raise SystemExit()
    stubbed.setattr(api, "_start_run", crash)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(api.start_loop_run, loop, api.RunRequest(price_usd=9))
        assert committed.wait(2)
        run_id = s.get_current_run()["run_id"]
        runs.interrupt_stale(now=datetime.now(timezone.utc) + timedelta(seconds=61))
        release.set()
        with pytest.raises(SystemExit):
            future.result()
    assert runs.get(run_id)["state"] == "interrupted"
    assert runs.get(run_id)["previous_run_at"] == run["ended_at"]


def test_late_worker_is_fenced(client, stubbed, db):
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]
    from backend import runs
    entered, release = Event(), Event()
    def slow(*args, **kwargs):
        entered.set()
        release.wait(4)
        return {"unmet_needs": [NEED]}
    stubbed.setattr(agent, "analyze_app_batch", slow)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(agent.work, run_id)
        assert entered.wait(2)
        cut_short(run_id)
        ended = s.get_run_history(loop)
        assert ended[0]["state"] == "interrupted"
        release.set()
        future.result()
    assert ended == s.get_run_history(loop)
    assert not s.get_read_review_counts(loop) and not s.get_ungrouped_findings(loop)


def test_stop_keeps_current_and_retry_is_subset(client, stubbed):
    loop = make_loop()
    url = f"/api/loops/{loop}/run"
    run_id = client.post(url).json()["id"]
    from backend import runs
    s.update_loop(loop, curated_apps=[SUPPCO, YUKA, "3"])
    calls = []
    def stop(*args, **kwargs):
        calls.append("reading")
        for _ in range(2):
            stopped = client.post(f"/api/runs/{run_id}/stop").json()
            assert stopped["state"] == "stopping" and stopped["apps"][0]["state"] == "reading"
        return {"unmet_needs": [NEED]}
    stubbed.setattr(agent, "analyze_app_batch", stop)
    stubbed.setattr(agent, "match_findings", lambda *a: calls.append("group"))
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: calls.append("plan"))
    agent.work(run_id)
    run = runs.get(run_id)
    assert run["state"] == "stopped" and calls == ["reading"]
    assert [a["state"] for a in run["apps"]] == ["read", "not_reached"]
    assert run["result"]["retry"]["app_ids"] == [SUPPCO]
    assert run["result"]["regroup"] is None and run["result"]["ungrouped_findings"] == 1
    assert run["result"]["claude_was_called"]
    assert client.post(url, json={"retry_of": run_id, "app_ids": [YUKA]}).status_code == 422
    retry = client.post(url, json={"retry_of": run_id}).json()
    assert retry["scope"] == "subset" and [a["app_id"] for a in retry["apps"]] == [SUPPCO]
    assert s.get_last_run_starts()[loop] == run_id


def test_delete_while_starting(client):
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]
    r = client.delete(f"/api/loops/{loop}")
    assert r.status_code == 202 and r.json() == {"status": "deleting", "run_id": run_id}
    assert s.get_loop(loop)
    agent.work(run_id)
    assert not s.get_loop(loop)


def match(client, loop_name, category, state, findings):
    return {"rows": [dict(key=f"new-{f['id']}", finding_ids=[f["id"]], name=f["need"],
                          description="d", score=3, rationale="r") for f in findings], "people": []}


def test_result_choices_regroup_and_retry_are_independent(client, stubbed):
    from backend import runs
    cid = plan()
    chat = s.get_chat(cid)
    chat["turns"][0]["plan"]["apps"].append(dict(id=SUPPCO, name="SuppCo", icon_url=None))
    s.save_chat(chat)
    url = card_url(client, cid)
    client.post(url)
    first, = client.launches

    def analyze(client, name, *args, **kwargs):
        if SUPPCO in name:
            raise OSError("down")
        return {"unmet_needs": [NEED]}
    stubbed.setattr(agent, "analyze_app_batch", analyze)
    stubbed.setattr(agent, "match_findings", lambda *a: 1 / 0)
    agent.work(first)
    before = runs.get(first)
    assert before["state"] == "finished_with_gaps"
    result = before["result"]
    assert result["grouping"] == "failed" and result["reviews_read"] == result["findings"] == 1
    assert result["retry"] == {"app_ids": [SUPPCO], "estimate_usd": .28}
    assert result["regroup"] is None    # The retry sorts too.
    actions = f"/api/chats/{cid}/actions/"
    retry, regroup = s.get_chat(cid)["turns"][-1]["choices"]
    assert [retry["label"], regroup["label"]] == ["Try again", "Try sorting again"]
    turns = client.post(actions + regroup["action_id"]).json()["turns"]
    assert [a["used"] for a in turns[-1]["choices"]] == [False, True] and client.launches == [first]
    client.post(f"/api/runs/{first}/regroup")
    _, second = client.launches
    stubbed.setattr(agent, "match_findings", match)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: pytest.fail("no planning without reads"))
    stubbed.setattr(agent, "scrape_appstore", lambda *a: pytest.fail("regroup never fetches"))
    agent.work(second)
    grouped = runs.get(second)
    assert grouped["state"] == "finished" and grouped["apps"] == []
    assert [st["state"] for st in grouped["steps"]] == ["skipped", "skipped", "done", "done"]
    assert grouped["result"]["strongest"] == NEED["need"] and grouped["result"]["unmet_needs"] == 1
    assert grouped["result"]["claude_was_called"] and grouped["result"]["reviews_read"] == 0
    assert runs.get(first) == before
    assert client.post(f"/api/runs/{first}/regroup").json()["detail"]["code"] == "nothing_to_group"
    turns = client.post(actions + retry["action_id"]).json()["turns"]
    assert turns[-2]["text"] == "Try again"
    assert runs.get(turns[-1]["run_id"])["retry_of"] == first


def test_stop_during_group_saves_only_current_batch(client, stubbed):
    from backend import runs
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]
    stubbed.setattr(agent, "MAX_FINDINGS_PER_MATCH", 1)
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"unmet_needs": [NEED]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: pytest.fail("paid after stop"))
    def first(*args):
        client.post(f"/api/runs/{run_id}/stop")
        return match(*args)
    stubbed.setattr(agent, "match_findings", first)
    agent.work(run_id)
    run = runs.get(run_id)
    assert run["state"] == "stopped" and run["result"]["grouping"] == "stopped"
    assert run["result"]["ungrouped_findings"] == run["result"]["unmet_needs"] == 1
    assert run["result"]["retry"] is None
    again = client.post(f"/api/runs/{run_id}/regroup").json()
    stubbed.setattr(agent, "match_findings", lambda *a: 1 / 0)
    agent.work(again["id"])
    failed = runs.get(again["id"])
    assert failed["state"] == "failed" and failed["error"]["step"] == "group_findings"
    assert [st["state"] for st in failed["steps"]] == ["skipped", "skipped", "failed", "done"]


def test_heartbeat_during_blocking_call_and_deleted_chat(client, stubbed):
    from backend import runs
    import time
    stubbed.setattr(runs, "HEARTBEAT_SECONDS", .01)
    cid = plan()
    client.post(card_url(client, cid))
    run_id, = client.launches
    beats = []
    def slow(*args, **kwargs):
        start = s.get_current_run()
        assert start["claude_was_called"] == 1
        for _ in range(100):
            time.sleep(.005)
            if s.get_current_run()["heartbeat_at"] != start["heartbeat_at"]:
                beats.append(True)
                break
        client.delete(f"/api/chats/{cid}")
        return {}
    stubbed.setattr(agent, "analyze_app_batch", slow)
    agent.work(run_id)
    run = runs.get(run_id)
    assert beats and run["state"] == "finished" and run["chat"] is None
    assert run["result"]["apps_read"] == 1 and not s.get_chat(cid)


def test_reply_and_result_merge(client, stubbed):
    cid = plan()
    client.post(card_url(client, cid))
    started, release = Event(), Event()
    def slow(*args):
        started.set()
        release.wait(3)
        return dict(turn={"kind": "assistant", "checked": 2, "text": "OK"}, cancel=[], title="")
    stubbed.setattr(api, "create_client", lambda *a: object())
    stubbed.setattr(api, "next_turn", slow)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(client.post, f"/api/chats/{cid}/messages", json={"text": "Check"})
        assert started.wait(2)
        assert s.get_chat(cid)["turns"][-1]["status"] == "pending"
        agent.work(client.launches[0])
        release.set()
        assert future.result().status_code == 200
    chat = s.get_chat(cid)
    assert chat["unread"] and [t["role"] for t in chat["turns"][-3:]] == ["user", "assistant", "result"]
    assert chat["turns"][-2]["searched_apps"] == 2


def test_open_plan_keeps_saved_config_through_revision_and_approval(client, stubbed, db):
    cid = plan()
    path = db.parent / "config.yaml"
    path.write_text("appstore:\n  max_age_days: 60\n  max_reviews_per_app: 3\n")
    url = card_url(client, cid)
    assert client.patch(url.replace("actions", "cards"), json={"limits": limits(3, 60)}).status_code == 200
    path.write_text("appstore:\n  max_age_days: 45\n  max_reviews_per_app: 4\n")
    stubbed.setattr(api, "create_client", lambda *a: object())
    revised = {"kind": "assistant", "text": "New", "checked": 1,
               "plan": dict(s.get_chat(cid)["turns"][0]["plan"], name="Revised", limits=None, reads=limits(4, 45))}
    stubbed.setattr(api, "next_turn", lambda *a: dict(turn=revised, title="", cancel=[]))
    client.post(f"/api/chats/{cid}/messages", json={"text": "rename"})
    assert client.post(url).json()["detail"]["code"] == "card_not_open"
    assert client.post(card_url(client, cid), json={"limits": limits(3, 60)}).status_code == 200
    assert s.get_loops()[0]["limits"] == limits(3, 60)


def test_all_empty_then_all_read_failed(client, stubbed):
    from backend import runs
    loop = make_loop()
    real = agent.scrape_appstore
    stubbed.setattr(agent, "scrape_appstore", lambda *a: [])
    agent.run(loop)
    first = runs.get(s.get_run_history(loop)[0]["run_id"])
    assert first["state"] == "failed" and not first["result"]["claude_was_called"]
    assert first["result"]["retry"]["app_ids"] == [YUKA, SUPPCO]
    stubbed.setattr(agent, "scrape_appstore", real)
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: 1 / 0)
    agent.run(loop)
    second = runs.get(s.get_run_history(loop)[0]["run_id"])
    assert second["state"] == "failed" and second["result"]["claude_was_called"]
    assert second["result"]["reviews_read"] == 0 and not second["step"]


def test_labels_match_frontend():
    import json
    import subprocess
    from backend import cards
    template = dict(kind="change", run_scope="none", add=[], remove=[], new_name=None, new_category=None,
                    limits=None, schedule=None)
    changes = [dict(template, **fields) for fields in [
        {}, {"add": [1]}, {"add": [1, 2]}, {"remove": [1]}, {"remove": [1, 2]},
        {"new_name": "A"}, {"limits": {}}, {"schedule": "weekly"}, {"schedule": "off"},
        {"schedule": "weekly", "schedule_from": "off"}, {"schedule": "monthly", "schedule_from": "weekly"},
        {"schedule": "off", "schedule_from": "weekly"},
        {"run_scope": "added", "add": [1]}, {"run_scope": "full", "add": [1]},
        {"run_scope": "full"}, {"add": [1], "remove": [2], "run_scope": "full"}]]
    runs = [dict(state=state, apps=apps, result=dict(grouping=grouping, retry=dict(app_ids=list(range(n)))))
            for state in ("stopped", "failed", "interrupted", "finished_with_gaps")
            for apps in ([], [dict(state="read", app_id=7)], [dict(state="nothing_found", app_id=0)])
            for n in (1, 2, 3) for grouping in ("failed", "paused", "stopped")]
    js = """
        import {approveLabel,retryLabel,regroupLabel} from './frontend/lib/run-text.ts'
        const [cards,runs] = JSON.parse(process.argv[1])
        console.log(JSON.stringify([cards.map(approveLabel),runs.map(retryLabel),runs.map(regroupLabel)]))
    """
    actual = subprocess.check_output(["node", "--input-type=module", "-e", js, json.dumps([changes, runs])])
    assert json.loads(actual) == [list(map(cards.approve_label, changes)), list(map(cards.retry_label, runs)),
                                  list(map(cards.regroup_label, runs))]


def test_failed_planning_keeps_the_read(client, stubbed):
    from backend import runs
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: 1 / 0)
    agent.work(run_id)
    run = runs.get(run_id)
    assert run["state"] == "finished_with_gaps" and run["result"]["reviews_read"] == 2
    assert run["error"]["step"] == "finish_up" and run["steps"][-1]["state"] == "failed"


def test_delete_removes_read_now_and_marks_cards(client):
    loop = make_loop()
    cid = s.create_chat("Test", [{"kind": "assistant", "text": "OK", "checked": 1,
        "edits": [{"loop_id": loop, "loop_name": "Supplements", "changes": [
            {"kind": "add", "app": {"id": "3", "name": "Added", "icon_url": None}}]}]}])
    url = card_url(client, cid)
    client.post(url)
    assert client.delete(f"/api/loops/{loop}").status_code == 204
    turns = client.get(f"/api/chats/{cid}").json()["turns"]
    assert turns[0]["cards"][0]["state"] == "loop_deleted"
    assert not any(not c["used"] for c in turns[-1]["choices"])
    assert client.post(url).status_code == 410


def test_new_and_existing_loop_capacity(client):
    loop = make_loop()
    apps = list("123456789")
    for resp in (client.post("/api/loops", json=dict(name="too many", category="a", curated_apps=apps)),
                 client.patch(f"/api/loops/{loop}", json={"curated_apps": apps})):
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "loop_full"
    assert len(s.get_loops()) == 1 and len(s.get_loop(loop)["curated_apps"]) == 2


def test_legacy_plan_never_picks_a_run_by_time(client):
    loop = make_loop()
    run = client.post(f"/api/loops/{loop}/run").json()
    cid = plan()
    chat = s.get_chat(cid)
    chat["turns"][0]["started"] = {"loop_id": loop, "at": run["started_at"]}
    s.save_chat(chat)
    url = card_url(client, cid)
    turn, = client.post(url).json()["turns"]
    assert turn["cards"][0]["state"] == "approved" and turn["cards"][0]["run_id"] is None
    assert client.launches == [run["id"]]


def test_legacy_edit_revalidated_if_membership_already_changed(client):
    loop = make_loop()
    cid = s.create_chat("Test", [{"kind": "assistant", "text": "OK", "checked": 1,
        "edits": [{"loop_id": loop, "loop_name": "Old name", "changes": [
            {"kind": "add", "app": {"id": YUKA, "name": "Yuka", "icon_url": None}},
            {"kind": "remove", "app": {"id": "404", "name": "Gone", "icon_url": None}},
            {"kind": "run", "estimate_usd": 1.0}]}]}])
    response = client.post(card_url(client, cid))
    assert response.status_code == 409
    updated = response.json()["detail"]["chat"]["turns"][-1]["cards"][0]
    assert not updated["add"] and not updated["remove"] and updated["total_apps"] == 2
    assert updated["estimate_usd"] == 0.46 and client.launches == []


def test_repeated_reply_choice_only_sends_once(client, stubbed):
    from backend import cards
    pick = cards.choice("reply", "Something else")
    cid = s.create_chat("Test", [cards.assistant("Which?", choices=[pick, cards.choice("reply", "A")])])
    stubbed.setattr(api, "create_client", lambda *a: object())
    stubbed.setattr(api, "next_turn", lambda *a: dict(turn={"kind": "assistant", "text": "OK"}, title="", cancel=[]))
    for _ in range(2):
        client.post(f"/api/chats/{cid}/actions/{pick['action_id']}")
    question, user, reply = s.get_chat(cid)["turns"]
    assert all(c["used"] for c in question["choices"])
    assert user["text"] == pick["label"] and reply["status"] == "done"


def test_saved_change_limits_and_icon_survive_until_later_run(client, db):
    from backend import cards
    loop = make_loop()
    path = db.parent / "config.yaml"
    path.write_text("appstore:\n  max_age_days: 60\n  max_reviews_per_app: 3\n")
    card = dict(kind="change", name="Supplements", state="open", card_id="c_custom", base_revision=1,
                loop_id=loop, add=[dict(id="33", name="C", icon_url="saved.png")], remove=[],
                limits=limits(3, 60), schedule="weekly", total_apps=3, new_name=None, new_category=None,
                estimate_usd=None, schedule_estimate_usd=.12, run_scope="none", run_id=None)
    cid = s.create_chat("Test", [cards.assistant("Go?", [card])])
    path.write_text("appstore:\n  max_age_days: 45\n  max_reviews_per_app: 4\n")
    resp = client.post(f"/api/chats/{cid}/actions/c_custom")
    assert resp.status_code == 200 and not client.launches
    choice = resp.json()["turns"][-1]["choices"][1]
    client.post(f"/api/chats/{cid}/actions/{choice['action_id']}")
    assert not client.launches
    run = client.post(f"/api/loops/{loop}/run").json()
    assert run["limits"] == limits(3, 60)
    assert run["apps"][-1]["icon_url"] == "saved.png"


def test_revalidate_price_before_charging_for_changed_default(client, db):
    loop = make_loop()
    cid = s.create_chat("Test", [{"kind": "assistant", "text": "OK", "checked": 1,
        "edits": [{"loop_id": loop, "loop_name": "Supplements", "changes": [
            {"kind": "run", "estimate_usd": 0.46}]}]}])
    url = card_url(client, cid)
    (db.parent / "config.yaml").write_text("appstore:\n  max_age_days: 180\n  max_reviews_per_app: 200\n")
    resp = client.post(url)
    assert resp.status_code == 409 and not client.launches
    updated = resp.json()["detail"]["chat"]["turns"][-1]["cards"][0]
    assert updated["estimate_usd"] == 0.82


def test_card_actions_dont_reopen_newer_plans(client):
    cid = plan()
    url = card_url(client, cid)
    chat = s.get_chat(cid)
    chat["turns"].append({"kind": "assistant", "text": "New", "checked": 1,
                           "plan": dict(chat["turns"][0]["plan"], name="New")})
    s.save_chat(chat)
    assert client.patch(url.replace("actions", "cards"), json={"limits": limits(100)}).status_code == 409
    assert client.post(url).status_code == 409
    assert not s.get_loops()


def test_approval_is_idempotent_even_while_a_reply_is_pending(client):
    cid = plan()
    url = card_url(client, cid)
    client.post(url)
    api._replying.add(cid)
    try:
        assert client.post(url).json() == client.get(f"/api/chats/{cid}").json()
    finally:
        api._replying.discard(cid)
    assert len(client.launches) == 1


def test_stopping_before_work_costs_nothing(client):
    from backend import runs
    loop = make_loop()
    run_id = client.post(f"/api/loops/{loop}/run").json()["id"]
    url = f"/api/runs/{run_id}/stop"
    stopping = client.post(url).json()
    assert [s["state"] for s in stopping["steps"]].count("now") == 1
    agent.work(run_id)
    stopped = runs.get(run_id)
    assert stopped["state"] == "stopped" and not stopped["result"]["claude_was_called"]
    assert client.post(url).json() == stopped
    agent.work(run_id)
    assert runs.get(run_id) == stopped


def test_subset_rejects_unlisted_apps_without_reserving(client):
    loop = make_loop()
    for ids in ([], [YUKA, "unknown"]):
        response = client.post(f"/api/loops/{loop}/run", json={"app_ids": ids})
        assert response.json()["detail"]["code"] == "no_apps"
    assert not client.launches and not s.get_run_history(loop)


def test_approved_plan_links_its_loop_and_run_to_the_chat(client):
    from backend import runs
    cid = plan()
    url = card_url(client, cid)
    card = client.post(url).json()["turns"][0]["cards"][0]
    event, = s.get_loop_events(card["loop_id"])
    assert (event["what"], event["chat_id"]) == ("created", cid)
    run = runs.get(card["run_id"])
    assert run["trigger"] == "chat"
    assert run["chat"] == {"chat_id": cid, "card_id": url.split("/")[-1]}
