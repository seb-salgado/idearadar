import json
from datetime import datetime, timedelta, timezone

import pytest

from backend import agent, appstore_scraper as scraper, storage as s
from backend.loop_setup import estimate_first_run_usd
from tests.test_agent_run import NEED, YUKA, SUPPCO, db, review, stubbed
from tests.test_appstore_scraper import review_entries


def limits(cap, age=180):
    return {"max_stars": 3, "max_age_days": age, "max_reviews_per_app": cap}


def test_price_rounds_once():
    assert estimate_first_run_usd(1, 50) == 0.19
    assert estimate_first_run_usd(2, 50) == 0.28
    assert estimate_first_run_usd(5, 100) == 1.0
    assert estimate_first_run_usd(1, None) == 0.64
    assert estimate_first_run_usd(0, 200) == 0.1
    assert estimate_first_run_usd(1, 25) == 0.15    # half a cent rounds up


def test_paging_counts_only_eligible_reviews(monkeypatch):
    pages = []
    def fetch(app_id, page):
        pages.append(page)
        entries = review_entries(50 * page, 50)
        for e in entries:
            e["content"]["label"] = "words " * 22
        entries[0]["content"]["label"] = "short"
        return entries
    monkeypatch.setattr(scraper, "fetch_reviews_page", fetch)
    seen = {f"appstore_1_{i}" for i in range(50, 100)}
    now = datetime(2026, 10, 1, tzinfo=timezone.utc)
    rows = scraper.scrape_app("1", "A", 0, "x", 50, seen=seen, started_at=now, max_age_days=30)
    assert pages == [1, 2, 3]
    assert rows[-1]["source_id"] == "appstore_1_151"


@pytest.fixture
def feed(db, stubbed):
    rows = []
    stubbed.setattr(agent, "scrape_appstore", lambda config: rows)
    stubbed.setattr(agent, "run_meta_analysis", lambda *args: "{}")
    stubbed.setattr(agent, "match_findings", lambda *args: {})
    return rows


def fresh(app, n):
    return dict(review(app, n), channel="Same", post_created_at=(
        datetime.now(timezone.utc) - timedelta(minutes=n)).isoformat())


def test_each_loop_reads_independently_and_limits_can_widen(feed, stubbed, db):
    a = s.create_loop({"name": "a", "curated_apps": [YUKA, SUPPCO], "limits": limits(50, 30)})
    b = s.create_loop({"name": "b", "curated_apps": [YUKA], "limits": limits(None)})
    feed.extend([fresh(YUKA, 1), fresh(YUKA, 1), dict(fresh(YUKA, 2), star_rating=4),
                 dict(fresh(YUKA, 3), body="short"), fresh(YUKA, 60000), fresh(SUPPCO, 4)])
    feed.extend(fresh(YUKA, i) for i in range(55, 3, -1))
    calls = []
    def analyze(client, name, category, reviews, max_age_days):
        calls.append((max_age_days, [r["source_id"] for r in reviews]))
        return {}
    stubbed.setattr(agent, "analyze_app_batch", analyze)
    agent.run(a)
    assert calls == [(30, [f"appstore_{YUKA}_{n}" for n in [1, *range(4, 53)]]),
                     (30, [f"appstore_{SUPPCO}_4"])]
    agent.run(b)
    assert len(calls[-1][1]) == 54
    s.update_loop(a, limits=limits(200, 90))
    agent.run(a)
    assert calls[-1] == (90, [f"appstore_{YUKA}_{n}" for n in (53, 54, 55, 60000)])
    assert s.get_read_review_counts(a) == {YUKA: 54, SUPPCO: 1}
    with s.get_connection(db) as c:
        assert json.loads(c.execute("SELECT limits FROM runs ORDER BY id LIMIT 1").fetchone()[0]) == limits(50, 30)
    s.delete_loop(a)
    assert s.get_read_review_counts(b) == {YUKA: 54}


@pytest.mark.parametrize("failure", [None, "call", "write"])
def test_app_commit_and_batch_numbering(db, feed, stubbed, failure):
    loop = s.create_loop({"name": "a", "curated_apps": [YUKA], "limits": limits(None)})
    feed.extend(fresh(YUKA, i) for i in range(1, 103))
    sizes = []
    def analyze(client, name, category, reviews, max_age_days):
        sizes.append(len(reviews))
        if failure == "call" and len(sizes) == 2:
            raise RuntimeError("cut off")
        return {"unmet_needs": [NEED] * 8, "triage": [
            {"theme": "x", "verdict": "keep", "review_indices": [2]}]}
    stubbed.setattr(agent, "analyze_app_batch", analyze)
    if failure == "write":
        with s.get_connection(db) as c:
            c.execute("""CREATE TRIGGER broken BEFORE INSERT ON review_reads WHEN NEW.position=101
                         BEGIN SELECT RAISE(ABORT,'disk full'); END""")
    agent.run(loop)
    assert sizes == [100, 2]
    with s.get_connection(db) as c:
        app, = c.execute("SELECT * FROM run_app_results")
        if failure:
            assert app["state"] == "read_failed"
            for table in ("findings", "filter_themes", "review_reads", "finding_reviews"):
                assert not c.execute(f"SELECT * FROM {table}").fetchall()
            return
        assert app["state"] == "read" and app["findings_count"] == 16
        assert app["oldest_review_at"] == feed[-1]["post_created_at"]
        assert app["newest_review_at"] == feed[0]["post_created_at"]
        assert c.execute("SELECT COUNT(*) FROM review_reads").fetchone()[0] == 102
        assert json.loads(c.execute("SELECT review_indices FROM findings WHERE id=9").fetchone()[0]) == [101]
        assert c.execute("SELECT review_source_id FROM finding_reviews WHERE finding_id=9").fetchone()[0] == feed[100]["source_id"]
        assert json.loads(c.execute("SELECT review_source_ids FROM filter_themes WHERE id=2").fetchone()[0]) == [feed[101]["source_id"]]


def test_review_cutoff_is_inclusive_and_dates_are_compared_in_utc():
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = [dict(review(YUKA, i), post_created_at=date) for i, date in enumerate([
        "2026-11-01T00:00:00Z", "2026-11-01T00:59:59+01:00", "2026-10-31T23:10:00-01:00"])]
    picked, _, _ = scraper.choose_reviews(rows, set(), start, 30, None)
    assert picked == [rows[2], rows[0]]


def test_second_loop_evals_use_its_own_positions(db, feed):
    from evals.freeze_dataset import freeze_dataset
    from evals.export_dashboard_ratings import export
    feed.extend([dict(fresh(YUKA, 1), body="first " * 22), dict(fresh(YUKA, 2), body="second " * 22)])
    for name in ("a", "b"):
        loop = s.create_loop({"name": name, "curated_apps": [YUKA]})
        agent.run(loop)
    run = s.get_run_history(loop)[0]
    fid = s.save_finding({"run_id": run["run_id"], "loop_id": loop, "app_id": YUKA, "app_name": "Same",
                          "domain": "x", "need": "n", "description": "d", "evidence_quotes": "[]",
                          "frequency": 1, "review_indices": "[2]", "scraped_at": run["started_at"]})
    s.set_finding_rating(fid, "up")
    assert export(db)["findings"][0]["reviews"][0]["body"] == feed[1]["body"]
    assert len(freeze_dataset(db, db.parent / "freeze", min_reviews=1)["batches"]) == 2


def test_failure_dates_only_cover_attempted_batches(db, feed, stubbed):
    loop = s.create_loop({"name": "a", "curated_apps": [YUKA], "limits": limits(None)})
    feed.extend(fresh(YUKA, i) for i in range(1, 202))

    def fail(*args, **kwargs):
        raise RuntimeError("cut off")
    stubbed.setattr(agent, "analyze_app_batch", fail)
    agent.run(loop)
    app, = s.get_run_history(loop)[0]["apps"]
    assert app["reviews"] == 201 and app["oldest_review_at"] == feed[99]["post_created_at"]


def test_outcome_failure_rolls_back_only_that_app(db, feed, stubbed):
    loop = s.create_loop({"name": "a", "curated_apps": [YUKA, SUPPCO]})
    feed.extend([fresh(YUKA, 1), fresh(SUPPCO, 2)])
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {"unmet_needs": [NEED]})
    with s.get_connection(db) as c:
        c.execute(f"""CREATE TRIGGER broken BEFORE INSERT ON run_app_results
                      WHEN NEW.app_id='{YUKA}' AND NEW.state='read'
                      BEGIN SELECT RAISE(ABORT,'disk full'); END""")
    agent.run(loop)
    assert s.get_read_review_counts(loop) == {SUPPCO: 1}
    run, = s.get_run_history(loop)
    assert run["reviews_passed"] == run["findings_count"] == 1
    assert [app["state"] for app in run["apps"]] == ["read_failed", "read"]
    with s.get_connection(db) as c:
        assert [r[0] for r in c.execute("SELECT review_source_id FROM finding_reviews")] == [feed[1]["source_id"]]


def test_config_values_are_allowed_and_snapshot_is_fixed(db, feed, stubbed):
    (db.parent / "config.yaml").write_text("appstore:\n  max_age_days: 60\n  max_reviews_per_app: 3\n")
    loop = s.create_loop({"name": "a", "curated_apps": [YUKA, SUPPCO], "limits": limits(3, 60)})
    feed.extend(fresh(app, n) for app in (YUKA, SUPPCO) for n in range(5))
    calls = []

    def analyze(client, name, category, batch, max_age_days):
        calls.append((len(batch), max_age_days))
        s.update_loop(loop, limits=limits(50, 30))
        return {}
    stubbed.setattr(agent, "analyze_app_batch", analyze)
    agent.run(loop)
    assert calls == [(3, 60), (3, 60)]
    agent.run(loop)
    assert calls[-2:] == [(2, 30), (2, 30)]


def test_late_batch_is_capped_independently_and_invalid_indices_cannot_cross_batches(db, feed, stubbed):
    loop = s.create_loop({"name": "a", "curated_apps": [YUKA], "limits": limits(200)})
    feed.extend(fresh(YUKA, i) for i in range(1, 102))
    stubbed.setattr(agent, "analyze_app_batch", lambda *a, **k: {
        "unmet_needs": [dict(NEED, review_indices=[1, 101, 0, True])] * 9})
    agent.run(loop)
    with s.get_connection(db) as c:
        indices = [json.loads(row[0]) for row in c.execute("SELECT review_indices FROM findings ORDER BY id")]
        assert indices == [[1]] * 8 + [[101]] * 8


def test_last_reader_deleted(db, feed):
    feed.append(fresh(YUKA, 1))
    loops = [s.create_loop({"name": name, "curated_apps": [YUKA]}) for name in ("a", "b")]
    for loop in loops:
        agent.run(loop)
    for loop in loops:
        s.delete_loop(loop)
        assert not s.get_read_review_counts(loop)
    with s.get_connection(db) as c:
        assert not c.execute("SELECT * FROM raw_reviews").fetchall()
        assert not c.execute("SELECT * FROM review_reads").fetchall()


def test_old_config_values_survive_on_loops_and_plans(db, feed):
    from backend.loop_setup import validate_limits
    path = db.parent / "config.yaml"
    path.write_text("appstore:\n  max_age_days: 60\n  max_reviews_per_app: 3\n")
    saved = limits(3, 60)
    loop = s.create_loop({"name": "a", "limits": saved})
    path.write_text("appstore:\n  max_age_days: 45\n  max_reviews_per_app: 4\n")
    s.update_loop(loop, limits=limits(50, 60))
    validate_limits(limits(4, 60), saved=saved)
    with pytest.raises(ValueError):
        validate_limits(limits(4, 60))
