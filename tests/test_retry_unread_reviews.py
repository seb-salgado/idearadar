"""A review counts as seen only once Claude has really read it.

Until 2026-12-21 every fetched review counted as seen as soon as it was stored,
before the analyzer read it, so when reading an app failed every later run
skipped its reviews. The scraper and Claude are stubbed: no network, no spend.
"""
import sqlite3

import pytest
import yaml

import backend.agent as agent
import backend.storage as storage
from backend.storage import get_connection, get_seen_source_ids, migrate_findings_v2, save_raw_review
from tests.test_agent_run import SUPPCO, YUKA, db, make_loop, review, stubbed  # noqa: F401 (fixtures)


@pytest.fixture
def sent(db, stubbed):  # noqa: F811
    """Record what each analyzer call is sent, as (app name, source_ids).
    Apps named in sent.failing raise instead of returning a result."""
    class Sent(list):
        failing: dict = {}

    calls = Sent()
    calls.failing = {}

    def analyze(client, app_name, category, reviews, max_age_days):
        calls.append((app_name, [r["source_id"] for r in reviews]))
        if app_name in calls.failing:
            raise calls.failing[app_name]
        return {"app": app_name, "triage": [], "unmet_needs": []}

    stubbed.setattr(agent, "analyze_app_batch", analyze)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a, **k: yaml.dump({"agent_state": {}}))
    return calls


def ids(app_id, *numbers):
    return [f"appstore_{app_id}_{n}" for n in numbers]


def test_a_failed_app_is_read_again_and_the_others_are_not(sent):
    loop_id = make_loop()
    sent.failing = {f"App {YUKA}": ValueError("cut off at max_tokens")}
    agent.run(loop_id)
    assert [name for name, _ in sent] == [f"App {YUKA}", f"App {SUPPCO}"]

    sent.clear()
    sent.failing = {}
    agent.run(loop_id)
    assert sent == [(f"App {YUKA}", ids(YUKA, 1))]

    sent.clear()
    agent.run(loop_id)
    assert sent == []  # read now, so never again


def test_a_retry_sends_the_failed_reviews_with_the_new_ones(sent, stubbed):  # noqa: F811
    loop_id = make_loop()
    sent.failing = {f"App {YUKA}": ValueError("boom")}
    agent.run(loop_id)
    sent.clear()
    sent.failing = {}
    stubbed.setattr(agent, "scrape_appstore", lambda config: [review(YUKA, 2), review(YUKA, 1), review(SUPPCO, 1)])
    agent.run(loop_id)
    assert sent == [(f"App {YUKA}", ids(YUKA, 2, 1))]


def test_apps_not_reached_before_a_fatal_stop_are_read_next_run(sent):
    # KeyboardInterrupt stands in for the process being killed mid-run: like a
    # kill, it isn't an Exception, so it gets past the per-app error handling.
    loop_id = make_loop()
    sent.failing = {f"App {SUPPCO}": KeyboardInterrupt()}
    with pytest.raises(KeyboardInterrupt):
        agent.run(loop_id)
    sent.clear()
    sent.failing = {}
    agent.run(loop_id)
    assert sent == [(f"App {SUPPCO}", ids(SUPPCO, 1))]


def test_a_fatal_stop_before_any_app_is_read_loses_nothing(sent, stubbed):  # noqa: F811
    loop_id = make_loop()
    real = agent.save_run_fetched

    def broken(*a, **k):
        raise RuntimeError("disk full")

    stubbed.setattr(agent, "save_run_fetched", broken)
    with pytest.raises(RuntimeError):
        agent.run(loop_id)
    assert sent == []
    stubbed.setattr(agent, "save_run_fetched", real)
    agent.run(loop_id)
    assert sent == [(f"App {YUKA}", ids(YUKA, 1)), (f"App {SUPPCO}", ids(SUPPCO, 1))]


def test_results_that_could_not_be_saved_are_read_again(sent, stubbed):  # noqa: F811
    loop_id = make_loop()
    real = agent.save_analysis

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    stubbed.setattr(agent, "save_analysis", broken)
    agent.run(loop_id)
    sent.clear()
    stubbed.setattr(agent, "save_analysis", real)
    agent.run(loop_id)
    assert len(sent) == 2


def test_a_review_outside_the_period_can_be_read_later(sent, stubbed):
    from datetime import datetime, timedelta, timezone
    loop_id = make_loop()
    old = dict(review(YUKA, 1), post_created_at=(datetime.now(timezone.utc) - timedelta(days=200)).isoformat())
    stubbed.setattr(agent, "scrape_appstore", lambda config: [old])
    agent.run(loop_id)
    assert not sent
    storage.update_loop(loop_id, limits={"max_age_days": 365, "max_reviews_per_app": 50, "max_stars": 3})
    agent.run(loop_id)
    assert sent == [(f"App {YUKA}", ids(YUKA, 1))]


def test_a_retried_review_belongs_to_the_run_that_read_it(sent, db):  # noqa: F811
    # evals/freeze_dataset.py rebuilds a run's batch from review_reads.
    loop_id = make_loop()
    sent.failing = {f"App {YUKA}": ValueError("boom")}
    agent.run(loop_id)
    sent.failing = {}
    agent.run(loop_id)
    with get_connection(db) as conn:
        run_ids = [r[0] for r in conn.execute("SELECT run_id FROM runs ORDER BY id")]
        read_in = dict(conn.execute("SELECT source_id, run_id FROM review_reads").fetchall())
    assert read_in == {ids(YUKA, 1)[0]: run_ids[1], ids(SUPPCO, 1)[0]: run_ids[0]}


def test_legacy_reviews_without_proof_are_not_read(tmp_path):
    old = tmp_path / "old.db"
    with get_connection(old) as conn:  # raw_reviews as the real ideas.db has it
        conn.execute("CREATE TABLE raw_reviews (id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT UNIQUE NOT NULL, "
                     "app_name TEXT, app_id TEXT, body TEXT, title TEXT, star_rating INTEGER, post_created_at TEXT, "
                     "run_id TEXT, passed_prefilter INTEGER DEFAULT 0, loop_id INTEGER)")
        conn.executemany("INSERT INTO raw_reviews (source_id, app_id, passed_prefilter) VALUES (?, ?, ?)",
                         [("passed", YUKA, 1), ("rejected", YUKA, 0)])
    storage.init_findings_db(old)
    migrate_findings_v2(old)
    migrate_findings_v2(old)  # every run calls it: it must be safe to repeat
    assert get_seen_source_ids(YUKA, old, loop_id=1) == set()

    save_raw_review(review(YUKA, 9), passed_prefilter=True, run_id="r", db_path=old, awaiting_analysis=True)
    migrate_findings_v2(old)  # and must not mark a waiting review as read
    assert get_seen_source_ids(YUKA, old, loop_id=1) == set()
