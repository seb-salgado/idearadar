from datetime import datetime, timedelta, timezone

import pytest

from backend import agent, appstore_scraper as scraper, runs, storage as s
from tests.test_agent_run import db, stubbed, REVIEW_TIME
from tests.test_appstore_scraper import make_mock_response, review_entries


@pytest.mark.parametrize("entries,status", [(None, "failed"), ([], "empty"), (review_entries(1, 1), "ok")])
def test_page_status(monkeypatch, entries, status):
    def get(*args):
        if entries is None:
            raise OSError("down")
        return make_mock_response({"feed": {"entry": entries}})
    monkeypatch.setattr("httpx.Client.get", get)
    assert scraper.fetch_reviews_page("1", 1, retries=1).status == status


def test_second_pass_partial_and_fallback(db, stubbed):
    ids = list("123456")
    loop = s.create_loop({"name": "a", "curated_apps": ids, "app_names": {"2": "Saved"}})
    with s.get_connection(db) as c:
        c.execute("""INSERT INTO run_app_results(run_id,app_id,app_name,status,scraped_at,icon_url,loop_id)
                     VALUES ('old','2','Saved','ok','a','saved.png',?)""", (loop,))
    order = []

    def info(app_id):
        order.append(app_id)
        raise OSError()

    def fetch(app_id, page, **options):
        if app_id == "1" or (app_id == "6" and order.count("6") == 1):
            return scraper.Page([])
        if app_id == "3" or (app_id == "2" and page == 1):
            return scraper.Page([], failed=True)
        entries = review_entries(1, 1)
        entries[0].update(updated={"label": REVIEW_TIME}, content={"label": "word " * (1 if app_id == "5" else 25)})
        if app_id == "4":
            entries[0]["im:rating"]["label"] = "5"
        return entries
    stubbed.setattr(scraper, "fetch_app_info", info)
    stubbed.setattr(scraper, "fetch_reviews_page", fetch)
    stubbed.setattr(agent, "scrape_appstore", scraper.scrape_appstore)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: "{}")
    agent.run(loop)
    assert order == ids + ["1", "3", "6"]
    apps = s.get_run_history(loop)[0]["apps"]
    assert [a["state"] for a in apps] == ["empty", "nothing_found", "fetch_failed", "no_recent_reviews",
                                           "nothing_usable", "nothing_found"]
    assert [a["can_retry"] for a in apps] == [1, 1, 1, 0, 0, 0]
    assert apps[1]["partial"] and apps[1]["icon_url"] == "saved.png" and apps[1]["app_name"] == "Saved"
    assert apps[1]["oldest_review_at"] == apps[1]["newest_review_at"] == REVIEW_TIME
    assert apps[4]["reviews"] == 1 and apps[4]["oldest_review_at"] is None


def test_how_far_the_feed_went_is_saved_with_every_outcome(db, stubbed):
    """App 1 has only 5★ reviews, app 2 is read, app 3 is empty."""
    now = datetime.now(timezone.utc)
    oldest = (now - timedelta(days=4)).replace(microsecond=0).isoformat()

    def fetch(app_id, page, **options):
        if app_id == "3":
            return scraper.Page([])
        entries = review_entries(page * 100, 50)
        for e in entries:
            e.update(updated={"label": oldest}, content={"label": "word " * (25 if page == 1 else 1)})
            if app_id == "1":
                e["im:rating"] = {"label": "5"}
        return scraper.Page(entries)
    stubbed.setattr(scraper, "fetch_app_info", lambda app_id: {"app_name": app_id})
    stubbed.setattr(scraper, "fetch_reviews_page", fetch)
    stubbed.setattr(agent, "scrape_appstore", scraper.scrape_appstore)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: "{}")
    loop = s.create_loop({"name": "a", "curated_apps": list("123")})
    agent.run(loop)
    rows = s.get_run_history(loop)[0]["apps"]
    assert [(a["state"], a["feed_end"], a["feed_oldest_at"]) for a in rows] == [
        ("no_recent_reviews", "limit", oldest), ("nothing_found", "limit", oldest), ("empty", "complete", None)]
    run, = runs.of_loop(loop)
    assert [a["cut_short_at"] for a in run["apps"]] == [oldest, oldest, None]
    # Being cut short isn't a gap: trying again can't help.
    assert [a["can_retry"] for a in run["apps"]] == [False, False, True]


def test_the_second_try_decides_how_far_the_feed_went(db, stubbed):
    """The first gets an empty feed, the second a full one."""
    oldest = (datetime.now(timezone.utc) - timedelta(days=4)).replace(microsecond=0).isoformat()
    tries = []

    def fetch(app_id, page, **options):
        if len(tries) == 1:
            return scraper.Page([])
        entries = review_entries(page * 100, 50)
        for e in entries:
            e["updated"] = {"label": oldest}
        return scraper.Page(entries)
    stubbed.setattr(scraper, "fetch_app_info", lambda app_id: tries.append(1) or {"app_name": app_id})
    stubbed.setattr(scraper, "fetch_reviews_page", fetch)
    stubbed.setattr(agent, "scrape_appstore", scraper.scrape_appstore)
    stubbed.setattr(agent, "run_meta_analysis", lambda *a: "{}")
    loop = s.create_loop({"name": "a", "curated_apps": ["1"]})
    agent.run(loop)
    row, = s.get_run_history(loop)[0]["apps"]
    assert (len(tries), row["feed_end"], row["feed_oldest_at"]) == (2, "limit", oldest)


def test_a_later_save_without_the_feed_facts_keeps_them(db):
    result = dict(run_id="r", app_id="1", app_name="A", reviews_scraped=0, reviews_passed=0, findings_count=0,
                  status="fetched", error_message=None, scraped_at="a")
    s.save_run_app_result({**result, "feed_end": "limit", "feed_oldest_at": "2026-12-20T00:00:00+00:00"}, db)
    s.save_run_app_result({**result, "status": "ok"}, db)
    with s.get_connection(db) as c:
        assert tuple(c.execute("SELECT status,feed_end,feed_oldest_at FROM run_app_results").fetchone()) == (
            "ok", "limit", "2026-12-20T00:00:00+00:00")


def test_a_run_is_cut_short_only_by_apple_and_inside_its_own_period(db):
    """The run read 30 days. Its loop reads 365 now."""
    loop = s.create_loop({"name": "a", "curated_apps": ["1"],
                          "limits": {"max_stars": 3, "max_age_days": 30, "max_reviews_per_app": 100}})
    with s.transaction(db) as conn:
        run_id = runs.reserve(conn, loop)
    s.update_loop(loop, limits={"max_stars": 3, "max_age_days": 365, "max_reviews_per_app": 100})
    started = datetime.fromisoformat(runs.get(run_id)["started_at"])

    def cut(end, days):
        at = days and (started - timedelta(days=days)).isoformat()
        with s.get_connection(db) as c:
            c.execute("UPDATE run_app_results SET feed_end=?, feed_oldest_at=?", (end, at))
        app, = runs.get(run_id)["apps"]
        assert app["cut_short_at"] in (None, at)
        return app["cut_short_at"] is not None
    assert cut("limit", 4) and cut("limit", 29)
    assert not cut("limit", 30) and not cut("limit", 60)
    assert not any(cut(end, 4) for end in ("cap", "complete", "unknown", None))
    assert not cut("limit", None)
    # An old run recorded neither its limits nor the feed's end.
    with s.get_connection(db) as c:
        c.execute("UPDATE runs SET limits=NULL")
    assert not cut("limit", 4)
