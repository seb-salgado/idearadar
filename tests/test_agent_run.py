"""agent.run() end to end, with the scraper and Claude stubbed out.

Covers the save at the end of a run: it must build on the loop as it is when
the run ends, so a Remove the user clicks while the run is going isn't undone, and
runs never drop apps (decided 2026-10-02). Also: a run can't change the review
age window for other loops.
"""
import time
from datetime import datetime, timezone, timedelta

import pytest
import yaml

import backend.agent as agent
import backend.storage as storage_module
from backend import matcher as agent_matcher
from backend.storage import (
    create_loop, get_loop, init_findings_db, init_loops_db, init_runs_db,
    migrate_loop_id_columns, update_loop,
)

YUKA, SUPPCO = "1092799236", "6504838951"
REVIEW_TIME = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
CONFIG_YAML = "appstore:\n  max_age_days: 180\n  max_reviews_per_app: 100\n"


@pytest.fixture
def db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    init_findings_db(db_path)
    init_runs_db(db_path)
    init_loops_db(db_path)
    migrate_loop_id_columns(db_path)
    monkeypatch.setattr(storage_module, "DB_PATH", db_path)
    # run() calls the init/migrate functions with their default path, which was
    # bound at import time; stub them so a test can never touch a real ideas.db.
    for name in ("init_db", "migrate_v2", "init_findings_db", "migrate_findings_v2",
                 "init_runs_db", "init_loops_db", "migrate_loop_id_columns"):
        monkeypatch.setattr(agent, name, lambda *a, **k: None)
    return db_path


def review(app_id, n):
    return {
        "source_id": f"appstore_{app_id}_{n}", "channel": f"App {app_id}",
        "url": f"https://apps.apple.com/app/id{app_id}", "title": "t",
        "body": "a long enough review body " * 5, "star_rating": 2,
        "post_created_at": REVIEW_TIME,
    }


@pytest.fixture
def stubbed(tmp_path, monkeypatch):
    """Stub Claude and the scraper. Returns the loop id once a loop exists."""
    # run() reads "config.yaml" from the working directory. Run from a temp
    # folder with its own copy, so a test can never touch the real one.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(CONFIG_YAML)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(agent, "create_client", lambda api_key: object())
    monkeypatch.setattr(agent, "scrape_appstore",
                        lambda config: [review(YUKA, 1), review(SUPPCO, 1)])
    monkeypatch.setattr(agent, "analyze_app_batch",
                        lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": []})
    # No network: by default the App Store knows no app ids.
    monkeypatch.setattr(agent, "lookup_app_name", lambda app_id: None)
    return monkeypatch


def make_loop():
    return create_loop({
        "name": "Supplements", "category": "supplements",
        "curated_apps": [YUKA, SUPPCO], "app_names": {},
        "agent_state": {"excluded_apps": [], "apps_to_try_next": [],
                        "consecutive_low_signal": {SUPPCO: {"name": "SuppCo", "count": 5}},
                        "low_signal_drop_threshold": 2},
    })


def test_runs_with_no_findings_never_drop_apps(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    agent.run(loop_id)
    loop = get_loop(loop_id)
    assert loop["curated_apps"] == [YUKA, SUPPCO]
    assert loop["agent_state"]["consecutive_low_signal"][SUPPCO]["count"] == 6
    assert "low_signal_drop_threshold" not in loop["agent_state"]


def test_a_remove_during_the_run_is_not_undone(db, stubbed):
    loop_id = make_loop()

    def meta_analysis_while_user_removes_suppco(*a, **k):
        # What POST /api/apps/remove does, landing while the run is going.
        loop = get_loop(loop_id)
        state = loop["agent_state"]
        state["excluded_apps"] = [SUPPCO]
        state["consecutive_low_signal"].pop(SUPPCO, None)
        update_loop(loop_id, curated_apps=[YUKA], agent_state=state)
        return yaml.dump({"agent_state": {"observations": "notes",
                                          "apps_to_try_next": [{"id": SUPPCO, "name": "SuppCo"}]}})

    stubbed.setattr(agent, "run_meta_analysis", meta_analysis_while_user_removes_suppco)
    agent.run(loop_id)
    loop = get_loop(loop_id)
    assert loop["curated_apps"] == [YUKA]
    assert loop["agent_state"]["excluded_apps"] == [SUPPCO]
    assert SUPPCO not in loop["agent_state"]["consecutive_low_signal"]
    assert loop["agent_state"]["apps_to_try_next"] == []  # excluded, so not suggested
    assert loop["agent_state"]["observations"] == "notes"


def test_the_config_claude_copies_back_can_be_read(db, stubbed):
    # 2026-12-30: the star range went out as "!!python/tuple", Claude copied it
    # back as told, and safe_load refused it, so every run lost its plan.
    loop_id = make_loop()
    stubbed.setattr(agent, "run_meta_analysis", lambda client, config_yaml, *a, **k: config_yaml.replace(
        "agent_state:", "agent_state:\n  observations: notes", 1))
    agent.run(loop_id)
    run, = storage_module.get_run_history(loop_id)
    assert run["error_message"] is None
    assert get_loop(loop_id)["agent_state"]["observations"] == "notes"


def test_only_an_app_a_review_names_is_queued_and_its_reason_is_not_the_planners(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "scrape_appstore", lambda config: [
        dict(review(YUKA, 1), body="I went back to Cronometer, it is far better. " * 4), review(SUPPCO, 1)])
    stubbed.setattr(agent, "lookup_app_name", {"5": "Cronometer: Food", "6": "Noom: Diet"}.get)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {"apps_to_try_next": [
        {"id": "5", "name": "Cronometer", "reason": "Made up"}, {"id": "6", "name": "Noom", "reason": "Made up"}]}}))
    stubbed.setattr("backend.reasons.write_reason", lambda client, name, reviews: f"{name}: {len(reviews)}")
    agent.run(loop_id)
    assert get_loop(loop_id)["agent_state"]["apps_to_try_next"] == [
        {"id": "5", "name": "Cronometer: Food", "reason": "Cronometer: 1"}]
    run, = storage_module.get_run_history(loop_id)
    assert "Didn't queue Noom: Diet (6): no review names it" in run["log"]


def test_suggestions_are_not_promoted(db, stubbed):
    loop_id = make_loop()
    loop = get_loop(loop_id)
    state = loop["agent_state"]
    state["excluded_apps"] = ["111"]
    state["apps_to_try_next"] = [{"id": "111", "name": "Excluded"}, {"id": "222", "name": "New"}]
    update_loop(loop_id, agent_state=state)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    agent.run(loop_id)
    assert get_loop(loop_id)["curated_apps"] == [YUKA, SUPPCO]


def test_suggestions_with_made_up_ids_are_not_queued(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "scrape_appstore", lambda config: [
        dict(review(YUKA, 1), body="I went back to MyFitnessPal, it is far better. " * 4)])
    stubbed.setattr(agent, "lookup_app_name",
                    lambda app_id: {"341232718": "MyFitnessPal: Calorie Counter"}.get(app_id))
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {
        "apps_to_try_next": [{"id": "310633202", "name": "MyFitnessPal"},
                             {"id": "341232718", "name": "MyFitnessPal"}]}}))
    agent.run(loop_id)
    assert get_loop(loop_id)["agent_state"]["apps_to_try_next"] == [
        {"id": "341232718", "name": "MyFitnessPal: Calorie Counter"}]


def test_fetched_reviews_that_all_fail_the_prefilter_are_not_reported_as_unfetched(db, stubbed):
    # 2026-10-02: TRY DRY's feed had 55 1–3★ reviews, but only one within
    # max_age_days and it was 13 words long, so none passed the prefilter. The
    # meta-analysis was told the scraper found nothing.
    loop_id = make_loop()
    stubbed.setattr(agent, "scrape_appstore", lambda config: [dict(review(SUPPCO, i), body="short")
                                                             for i in (1, 2)])
    calls = []
    stubbed.setattr(agent, "run_meta_analysis", lambda *args: calls.append(args))
    agent.run(loop_id)
    assert not calls
    run, = storage_module.get_run_history(loop_id)
    assert yaml.safe_load(run["fetched_by_app"]) == {SUPPCO: 2}
    assert [a["state"] for a in run["apps"]] == ["empty", "nothing_usable"]


def test_a_run_cannot_change_the_age_window_for_other_loops(db, stubbed, tmp_path):
    # Run 31 (weather) lowered it to 90, so runs 32 and 33 lost older reviews.
    weather = make_loop()
    sobriety = create_loop({"name": "Sobriety", "category": "sobriety",
                            "curated_apps": [YUKA], "app_names": {}, "agent_state": {}})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump(
        {"appstore": {"max_age_days": 90}, "agent_state": {}}))
    agent.run(weather)

    ages = []
    stubbed.setattr(agent, "analyze_app_batch",
                    lambda *args, max_age_days: ages.append(max_age_days) or {})
    agent.run(sobriety)

    assert ages and set(ages) == {180}
    assert (tmp_path / "config.yaml").read_text() == CONFIG_YAML


from backend.storage import get_grouping_state, get_ungrouped_findings

NEED = {"user": "u", "need": "people who feel judged", "description": "d", "evidence_quotes": ["q"],
        "review_indices": [1], "hard_to_fix": {"test": "none", "why": "w"}, "workaround": None,
        "pay_or_switch": None, "intensity": None, "counter_evidence": None,
        "opportunity_score": 2, "opportunity_rationale": "r"}


def test_findings_are_grouped_after_the_run(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [NEED]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))

    def match(client, loop_name, category, state, findings):
        rows = [{"key": f"new-{i}", "finding_ids": [f["id"]], "name": f["need"], "description": "d",
                 "score": 2, "rationale": "r"} for i, f in enumerate(findings, 1)]
        return {"rows": rows, "people": []}

    stubbed.setattr(agent, "match_findings", match)
    agent.run(loop_id)
    state = get_grouping_state(loop_id)
    assert len(state["rows"]) == 2  # one per app: Yuka and SuppCo
    assert len(state["opportunities"]) == 2  # rows the plan leaves out get their own person
    assert get_ungrouped_findings(loop_id) == []


def test_a_failed_grouping_does_not_fail_the_run(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [NEED]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))

    def broken(*a, **k):
        raise ValueError("Matching was cut off at max_tokens")

    stubbed.setattr(agent, "match_findings", broken)
    agent.run(loop_id)
    with storage_module.get_connection(db) as conn:
        status, log = conn.execute("SELECT status, log FROM runs").fetchone()
    assert status == "done"
    assert "Grouping failed" in log
    assert len(get_ungrouped_findings(loop_id)) == 2  # tried again next run
    assert get_loop(loop_id)["agent_state"]["grouping_failures"] == 1


def test_grouping_sends_the_backlog_in_batches(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "analyze_app_batch",
                    lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [dict(NEED, need=f"n{i}") for i in range(3)]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    stubbed.setattr(agent, "MAX_FINDINGS_PER_MATCH", 4)
    sizes = []

    def match(client, loop_name, category, state, findings):
        sizes.append(len(findings))
        rows = [{"key": f"new-f{f['id']}", "finding_ids": [f["id"]], "name": f["need"], "description": "d",
                 "score": 2, "rationale": "r"} for f in findings]
        return {"rows": rows, "people": []}

    stubbed.setattr(agent, "match_findings", match)
    agent.run(loop_id)
    assert sizes == [4, 2]  # 6 findings (3 per app, 2 apps), 4 per call
    assert get_ungrouped_findings(loop_id) == []


def test_no_claude_call_when_nothing_is_ungrouped(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": []})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))

    def never(*a, **k):
        raise AssertionError("match_findings must not be called")

    stubbed.setattr(agent, "match_findings", never)
    agent.run(loop_id)


def test_grouping_pauses_after_three_failed_runs_in_a_row(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [NEED]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    calls = []

    def broken(*a, **k):
        calls.append(1)
        raise ValueError("Matching was cut off at max_tokens")

    stubbed.setattr(agent, "match_findings", broken)
    for _ in range(4):
        agent.run(loop_id)  # runs 2-4 find no new reviews, so only grouping is retried
    assert len(calls) == 3
    assert get_loop(loop_id)["agent_state"]["grouping_failures"] == 3
    with storage_module.get_connection(db) as conn:
        last_log = conn.execute("SELECT log FROM runs ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert "Grouping paused" in last_log
    assert len(get_ungrouped_findings(loop_id)) == 2


def test_after_try_again_one_more_failure_pauses_grouping_again(db, stubbed):
    # "Try again next run" leaves the count at MAX - 1 (2), so it buys one paid
    # try, not three: if that try fails, grouping pauses and the next run is free.
    loop_id = make_loop()
    update_loop(loop_id, agent_state={**get_loop(loop_id)["agent_state"], "grouping_failures": 2})
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [NEED]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    calls = []

    def broken(*a, **k):
        calls.append(1)
        raise ValueError("Matching was cut off at max_tokens")

    stubbed.setattr(agent, "match_findings", broken)
    agent.run(loop_id)
    assert len(calls) == 1
    assert get_loop(loop_id)["agent_state"]["grouping_failures"] == 3
    agent.run(loop_id)
    assert len(calls) == 1  # paused: no second paid call
    with storage_module.get_connection(db) as conn:
        last_log = conn.execute("SELECT log FROM runs ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert "Grouping paused" in last_log
    assert len(get_ungrouped_findings(loop_id)) == 2


def test_a_grouping_that_works_resets_the_failure_count(db, stubbed):
    loop_id = make_loop()
    update_loop(loop_id, agent_state={**get_loop(loop_id)["agent_state"], "grouping_failures": 2})
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [NEED]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))

    def match(client, loop_name, category, state, findings):
        rows = [{"key": f"new-f{f['id']}", "finding_ids": [f["id"]], "name": f["need"], "description": "d",
                 "score": 2, "rationale": "r"} for f in findings]
        return {"rows": rows, "people": []}

    stubbed.setattr(agent, "match_findings", match)
    agent.run(loop_id)
    assert get_loop(loop_id)["agent_state"]["grouping_failures"] == 0
    assert get_ungrouped_findings(loop_id) == []


def test_each_batch_is_stamped_after_its_own_matching_call(db, stubbed):
    # Each batch is one slow Opus call. If the user opens a row while a later batch is
    # running, their seen_at is newer than a last_new_review_at stamped before the
    # run began, so that row's new reviews would never show the "new" marker.
    loop_id = make_loop()
    stubbed.setattr(agent, "analyze_app_batch",
                    lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [dict(NEED, need=f"n{i}") for i in range(3)]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    stubbed.setattr(agent, "MAX_FINDINGS_PER_MATCH", 4)
    call_returned = {}  # finding id -> when the matching call that grouped it returned
    calls = []

    def match(client, loop_name, category, state, findings):
        calls.append(len(findings))
        time.sleep(0.01)  # a real call takes seconds; a stamp taken before the call would fall behind its return
        rows = [{"key": f"new-f{f['id']}", "finding_ids": [f["id"]], "name": f["need"], "description": "d",
                 "score": 2, "rationale": "r"} for f in findings]
        for f in findings:
            call_returned[f["id"]] = datetime.now(tz=timezone.utc)
        return {"rows": rows, "people": []}

    stubbed.setattr(agent, "match_findings", match)
    agent.run(loop_id)
    assert calls == [4, 2]
    rows = get_grouping_state(loop_id)["rows"]
    assert len(rows) == 6
    for row in rows:
        stamped = datetime.fromisoformat(row["last_new_review_at"])
        assert stamped >= call_returned[row["finding_ids"][0]]


def test_a_waiting_suggestion_survives_a_run_that_cannot_reach_the_app_store(db, stubbed):
    loop_id = make_loop()
    state = get_loop(loop_id)["agent_state"]
    waiting = {"id": "222", "name": "Waiting", "reason": "Why"}
    update_loop(loop_id, agent_state={**state, "apps_to_try_next": [waiting]})

    def down(app_id):
        raise TimeoutError
    stubbed.setattr(agent, "lookup_app_name", down)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {
        "apps_to_try_next": [{"id": "333", "name": "New"}]}}))
    agent.run(loop_id)
    assert get_loop(loop_id)["agent_state"]["apps_to_try_next"] == [waiting]


def test_a_run_keeps_its_own_notes(db, stubbed):
    loop_id = make_loop()
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {"observations": "first"}}))
    agent.run(loop_id)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    agent.run(loop_id)
    assert [r["notes"] for r in storage_module.get_run_history(loop_id)] == [None, "first"]


def test_suggestions_that_do_not_fit_stay_queued_for_the_next_run(db, stubbed):
    seven = [str(n) for n in range(1000000001, 1000000008)]
    loop_id = create_loop({"name": "Almost full", "category": "x", "curated_apps": seven, "app_names": {},
                           "agent_state": {"apps_to_try_next": [{"id": "888", "name": "Eighth"},
                                                                {"id": "999", "name": "Ninth"}]}})
    queued = []

    def meta_analysis(*a, **k):
        queued.append(get_loop(loop_id)["agent_state"]["apps_to_try_next"])
        return yaml.dump({"agent_state": {}})

    stubbed.setattr(agent, "run_meta_analysis", meta_analysis)
    agent.run(loop_id)
    loop = get_loop(loop_id)
    assert loop["curated_apps"] == seven
    assert loop["app_names"] == {}
    assert [a["id"] for a in loop["agent_state"]["apps_to_try_next"]] == ["888", "999"]
    assert not queued


def test_planner_does_not_count_an_empty_feed_as_ok(db, stubbed):
    stubbed.setattr(agent, "scrape_appstore", lambda config: [review(SUPPCO, 1)])
    summary = []
    stubbed.setattr(agent, "run_meta_analysis", lambda *args: summary.extend(args[-1]) or "{}")
    agent.run(make_loop())
    statuses = {a["app_id"]: a["status"] for a in summary}
    assert statuses[SUPPCO] == "ok"
    assert statuses[YUKA] != "ok"


def test_a_review_in_another_language_is_read_in_english_and_kept_as_written(db, stubbed):
    italian = "Ho prenotato un deposito ma il negozio era chiuso e nessuno mi ha risposto per tutto il giorno. " * 2
    loop_id = make_loop()
    stubbed.setattr(agent, "scrape_appstore", lambda config: [{**review(YUKA, 1), "title": "Chiuso", "body": italian}])
    stubbed.setattr("backend.translator.translate", lambda client, batch: {
        r["source_id"]: {"english_title": "Closed", "english_body": "The shop was closed."} for r in batch})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    read = []

    def analyze(client, app, category, batch, **k):
        read.extend((r["title"], r["body"]) for r in batch)
        return {"app": "x", "triage": [], "unmet_needs": []}

    stubbed.setattr(agent, "analyze_app_batch", analyze)
    agent.run(loop_id)
    assert read == [("Closed", "The shop was closed.")]
    with storage_module.get_connection(db) as conn:
        row = conn.execute("SELECT title, body, english_title, english_body FROM raw_reviews").fetchone()
    assert tuple(row) == ("Chiuso", italian, "Closed", "The shop was closed.")


@pytest.mark.parametrize("skips, sizes, left", [(1, [6, 1], 0), (2, [6, 1], 1)])
def test_a_skipped_finding_is_asked_about_once_more(db, stubbed, skips, sizes, left):
    # Seen 2026-12-30: one skipped finding threw away the sorting of 27 others.
    loop_id = make_loop()
    stubbed.setattr(agent, "analyze_app_batch",
                    lambda *a, **k: {"app": "x", "triage": [], "unmet_needs": [dict(NEED, need=f"n{i}") for i in range(3)]})
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    calls = []

    def match(client, loop_name, category, state, findings):
        calls.append(len(findings))
        placed = findings[:-1] if len(calls) <= skips else findings
        result = {"rows": [{"key": f"new-f{f['id']}", "finding_ids": [f["id"]], "name": f["need"], "description": "d",
                            "score": 2, "rationale": "r"} for f in placed], "people": []}
        agent_matcher.validate_match(result, state, findings)
        return result

    stubbed.setattr(agent, "match_findings", match)
    agent.run(loop_id)
    assert calls == sizes and len(get_ungrouped_findings(loop_id)) == left
    assert len(get_grouping_state(loop_id)["rows"]) == 6 - left
