"""Quick wins: a finding's source reviews, its signals, and the AI filter's
themes (storage, API and agent)."""
import json

import pytest
from fastapi.testclient import TestClient

import backend.storage as storage_module
from backend.storage import (
    get_connection, get_findings, init_findings_db, init_loops_db, init_runs_db,
    migrate_loop_id_columns, save_filter_theme, save_finding, save_finding_reviews,
    save_raw_review,
)

RUN_ID = "2026-10-01T10:00:00+00:00"
APP_ID = "1092799236"

FINDING = {
    "run_id": RUN_ID,
    "app_name": "Yuka",
    "app_id": APP_ID,
    "domain": "food",
    "need": "trustworthy product scores",
    "description": "Shoppers can't tell whether scores are independent.",
    "evidence_quotes": json.dumps(["I don't trust anything it says"]),
    "frequency": 2,
    "scraped_at": RUN_ID,
}


def review(n: int, created: str = "2026-09-20T00:00:00+00:00") -> dict:
    """A scraped review shaped like scrape_appstore's output."""
    return {
        "source_id": f"appstore_{APP_ID}_{n}",
        "channel": "Yuka",
        "url": f"https://apps.apple.com/app/id{APP_ID}",
        "body": f"Review body {n}",
        "title": f"Title {n}",
        "star_rating": 2,
        "post_created_at": created,
    }


def sid(n: int) -> str:
    return f"appstore_{APP_ID}_{n}"


@pytest.fixture
def db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    init_findings_db(db_path)
    init_runs_db(db_path)
    init_loops_db(db_path)
    migrate_loop_id_columns(db_path)
    monkeypatch.setattr(storage_module, "DB_PATH", db_path)
    return db_path


# --- storage: new tables -------------------------------------------------------

def test_save_finding_reviews_ignores_duplicates(db):
    fid = save_finding(FINDING, db)
    save_finding_reviews(fid, [sid(1), sid(2)], db)
    save_finding_reviews(fid, [sid(2), sid(3)], db)
    with get_connection(db) as conn:
        rows = conn.execute(
            "SELECT review_source_id FROM finding_reviews WHERE finding_id = ? "
            "ORDER BY review_source_id", (fid,)
        ).fetchall()
    assert [r[0] for r in rows] == [sid(1), sid(2), sid(3)]


def test_save_finding_reviews_with_no_ids_saves_nothing(db):
    fid = save_finding(FINDING, db)
    save_finding_reviews(fid, [], db)
    with get_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM finding_reviews").fetchone()[0] == 0


def test_save_filter_theme_stores_every_field(db):
    save_filter_theme({
        "run_id": RUN_ID, "loop_id": 1, "app_id": APP_ID, "app_name": "Yuka",
        "theme": "App crashes on scan", "verdict": "bug",
        "review_source_ids": json.dumps([sid(3)]), "scraped_at": RUN_ID,
    }, db)
    with get_connection(db) as conn:
        row = dict(conn.execute("SELECT * FROM filter_themes").fetchone())
    assert row["theme"] == "App crashes on scan"
    assert row["verdict"] == "bug"
    assert row["loop_id"] == 1
    assert json.loads(row["review_source_ids"]) == [sid(3)]


def test_init_findings_db_is_safe_to_rerun(db):
    fid = save_finding(FINDING, db)
    save_finding_reviews(fid, [sid(1)], db)
    init_findings_db(db)
    with get_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM finding_reviews").fetchone()[0] == 1


# --- storage: get_findings -----------------------------------------------------

SIGNALS = {
    "user": "Shoppers who pick products by score",
    "hard_to_fix": {"test": "business_model", "why": "Users suspect brands pay for scores."},
    "workaround": None,
    "pay_or_switch": "\"switched to another app\" [2]",
    "intensity": None,
    "counter_evidence": None,
}


def save_reviews(db, *reviews):
    for r in reviews:
        save_raw_review(r, passed_prefilter=True, run_id=RUN_ID, db_path=db)


def test_findings_include_source_reviews_newest_first(db):
    save_reviews(db, review(1, "2026-09-10T00:00:00+00:00"),
                 review(2, "2026-09-25T00:00:00+00:00"), review(3))
    fid = save_finding(FINDING, db)
    save_finding_reviews(fid, [sid(1), sid(2)], db)
    [finding] = get_findings(db_path=db)
    assert finding["source_reviews"] == [
        {"source_id": sid(2), "star_rating": 2, "title": "Title 2",
         "body": "Review body 2", "post_created_at": "2026-09-25T00:00:00+00:00", "country": None},
        {"source_id": sid(1), "star_rating": 2, "title": "Title 1",
         "body": "Review body 1", "post_created_at": "2026-09-10T00:00:00+00:00", "country": None},
    ]


def test_source_reviews_stay_with_their_own_finding(db):
    save_reviews(db, review(1), review(2))
    a = save_finding(FINDING, db)
    b = save_finding({**FINDING, "need": "another need"}, db)
    save_finding_reviews(a, [sid(1)], db)
    save_finding_reviews(b, [sid(2)], db)
    by_id = {f["id"]: f for f in get_findings(db_path=db)}
    assert [r["source_id"] for r in by_id[a]["source_reviews"]] == [sid(1)]
    assert [r["source_id"] for r in by_id[b]["source_reviews"]] == [sid(2)]


def test_source_reviews_follow_the_search_filter(db):
    save_reviews(db, review(1), review(2))
    a = save_finding(FINDING, db)
    b = save_finding({**FINDING, "need": "offline mode"}, db)
    save_finding_reviews(a, [sid(1)], db)
    save_finding_reviews(b, [sid(2)], db)
    [finding] = get_findings(db_path=db, search="offline")
    assert finding["id"] == b
    assert [r["source_id"] for r in finding["source_reviews"]] == [sid(2)]


def test_findings_parse_opportunity_signals(db):
    save_finding({**FINDING, "opportunity_score": 3, "opportunity_rationale": "Hard to fix.",
                  "opportunity_signals": json.dumps(SIGNALS)}, db)
    [finding] = get_findings(db_path=db)
    assert finding["opportunity_signals"] == SIGNALS
    assert finding["opportunity_score"] == 3
    assert finding["opportunity_rationale"] == "Hard to fix."


def test_old_style_finding_has_no_reviews_and_null_signals(db):
    save_finding(FINDING, db)
    [finding] = get_findings(db_path=db)
    assert finding["source_reviews"] == []
    assert finding["opportunity_signals"] is None
    assert finding["opportunity_score"] is None


def test_unparseable_signals_become_null(db):
    save_finding({**FINDING, "opportunity_signals": "not json"}, db)
    assert get_findings(db_path=db)[0]["opportunity_signals"] is None


# --- API -----------------------------------------------------------------------

def test_api_findings_returns_source_reviews_and_signals(db):
    from backend.api import app
    save_reviews(db, review(1))
    fid = save_finding({**FINDING, "opportunity_signals": json.dumps(SIGNALS)}, db)
    save_finding_reviews(fid, [sid(1)], db)
    [finding] = TestClient(app).get("/api/findings").json()
    assert finding["opportunity_signals"]["hard_to_fix"]["test"] == "business_model"
    assert [r["body"] for r in finding["source_reviews"]] == ["Review body 1"]


# --- agent -------------------------------------------------------------------

from backend.agent import save_analysis, source_ids_for  # noqa: E402

BATCH = [{"source_id": "s1"}, {"source_id": "s2"}, {"source_id": "s3"}]


def test_source_ids_for_keeps_order_and_drops_bad_numbers():
    # 0 and 4 are out of range, 3 repeats, "2" isn't an int, True is a bool.
    assert source_ids_for([3, 1, 3, 0, 4, "2", True], BATCH) == ["s3", "s1"]


def test_source_ids_for_handles_missing_indices():
    assert source_ids_for(None, BATCH) == []


ANALYZER_RESULT = {
    "app": "Yuka",
    "triage": [
        {"theme": "Scores feel bought", "review_indices": [1, 2], "verdict": "keep"},
        {"theme": "App crashes on scan", "review_indices": [3], "verdict": "bug"},
    ],
    "unmet_needs": [{
        **SIGNALS,
        "need": "trustworthy product scores",
        "description": "Shoppers can't tell whether scores are independent.",
        "evidence_quotes": ["I don't trust anything it says"],
        "review_indices": [2, 1],
        "frequency": 2,
        "opportunity_score": 3,
        "opportunity_rationale": "Hard to fix, with intensity.",
    }],
}


def run_save_analysis(db):
    batch = [review(1), review(2), review(3)]
    save_reviews(db, *batch)
    return save_analysis(
        ANALYZER_RESULT, batch, run_id=RUN_ID, loop_id=1, app_name="Yuka",
        app_id=APP_ID, domain="food", scraped_at=RUN_ID,
    )


def test_save_analysis_links_each_finding_to_its_reviews(db):
    run_save_analysis(db)
    [finding] = get_findings(db_path=db)
    assert {r["source_id"] for r in finding["source_reviews"]} == {sid(1), sid(2)}
    assert finding["opportunity_signals"] == SIGNALS
    assert finding["opportunity_score"] == 3


def test_save_analysis_saves_every_filter_theme(db):
    run_save_analysis(db)
    with get_connection(db) as conn:
        themes = [dict(r) for r in conn.execute(
            "SELECT theme, verdict, review_source_ids, app_id, loop_id FROM filter_themes ORDER BY id"
        )]
    assert [(t["theme"], t["verdict"]) for t in themes] == [
        ("Scores feel bought", "keep"), ("App crashes on scan", "bug"),
    ]
    assert json.loads(themes[0]["review_source_ids"]) == [sid(1), sid(2)]
    assert themes[1]["app_id"] == APP_ID and themes[1]["loop_id"] == 1


def test_save_analysis_returns_findings_for_the_meta_analysis(db):
    [finding] = run_save_analysis(db)
    assert finding["need"] == "trustworthy product scores"
    # The meta-analysis prompt gets the slim shape, without the eval-only fields.
    assert set(finding) == {
        "run_id", "app_name", "app_id", "domain", "need", "description",
        "evidence_quotes", "frequency", "scraped_at", "opportunity_score",
        "opportunity_rationale", "loop_id",
    }
