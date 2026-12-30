import json
import pytest
from pathlib import Path
from backend.storage import init_db, save_idea, get_ideas, get_idea_by_id, get_connection, migrate_v2
from backend.storage import init_findings_db, save_finding, save_raw_review, get_findings
from backend.storage import init_runs_db, save_run_app_result

SAMPLE_IDEA = {
    "source_id": "abc123",
    "platform": "hackernews",
    "source_type": "post",
    "parent_title": None,
    "title": "I wish this existed",
    "body": "Full post text explaining the problem",
    "url": "https://news.ycombinator.com/item?id=abc123",
    "channel": None,
    "upvotes": 42,
    "post_created_at": "2026-01-01T10:00:00+00:00",
    "scraped_at": "2026-05-05T03:00:00+00:00",
    "category": "productivity tool",
    "signal_strength": "high",
    "summary": "Users want a tool that automatically syncs X to Y",
}

@pytest.fixture
def db(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    migrate_v2(db_path)
    return db_path

def test_save_and_retrieve_idea(db):
    save_idea(SAMPLE_IDEA, db)
    ideas = get_ideas(db)
    assert len(ideas) == 1
    assert ideas[0]["source_id"] == "abc123"
    assert ideas[0]["summary"] == "Users want a tool that automatically syncs X to Y"

def test_duplicate_is_skipped(db):
    save_idea(SAMPLE_IDEA, db)
    result = save_idea(SAMPLE_IDEA, db)
    assert result == False
    assert len(get_ideas(db)) == 1

def test_save_returns_true_for_new_idea(db):
    result = save_idea(SAMPLE_IDEA, db)
    assert result == True

def test_get_by_id(db):
    save_idea(SAMPLE_IDEA, db)
    ideas = get_ideas(db)
    idea_id = ideas[0]["id"]
    retrieved = get_idea_by_id(idea_id, db)
    assert retrieved["source_id"] == "abc123"

def test_get_by_id_returns_none_for_missing(db):
    result = get_idea_by_id(999, db)
    assert result is None

def test_filter_by_signal_strength(db):
    high = {**SAMPLE_IDEA, "source_id": "h1", "signal_strength": "high"}
    low = {**SAMPLE_IDEA, "source_id": "l1", "signal_strength": "low"}
    save_idea(high, db)
    save_idea(low, db)
    results = get_ideas(db, signal_strength="high")
    assert len(results) == 1
    assert results[0]["signal_strength"] == "high"

def test_filter_by_source_type(db):
    post = {**SAMPLE_IDEA, "source_id": "p1", "source_type": "post"}
    comment = {**SAMPLE_IDEA, "source_id": "c1", "source_type": "comment"}
    save_idea(post, db)
    save_idea(comment, db)
    results = get_ideas(db, source_type="comment")
    assert len(results) == 1
    assert results[0]["source_type"] == "comment"

def test_search_by_keyword(db):
    save_idea(SAMPLE_IDEA, db)
    results = get_ideas(db, search="syncs X to Y")
    assert len(results) == 1
    results = get_ideas(db, search="completely unrelated phrase")
    assert len(results) == 0

def test_migrate_v2_adds_new_columns(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    migrate_v2(db_path)
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(ideas)").fetchall()]
    assert "star_rating" in cols
    assert "theme" in cols
    assert "app_rating_count" in cols
    assert "developer_reply_text" in cols
    assert "developer_replied_at" in cols
    assert "bookmarked" in cols
    assert "notes" in cols

def test_migrate_v2_is_idempotent(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    migrate_v2(db_path)
    migrate_v2(db_path)  # running twice should not raise
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(ideas)").fetchall()]
    assert cols.count("star_rating") == 1

def test_existing_rows_unaffected_by_migration(db):
    save_idea(SAMPLE_IDEA, db)
    migrate_v2(db)
    ideas = get_ideas(db)
    assert len(ideas) == 1
    assert ideas[0]["source_id"] == "abc123"


from backend.storage import bookmark_idea, update_notes, get_themes

APPSTORE_IDEA = {
    "source_id": "appstore_123_456",
    "platform": "appstore",
    "source_type": "review",
    "parent_title": None,
    "title": "No offline mode",
    "body": "Useless without wifi",
    "url": "https://apps.apple.com/us/app/id123",
    "channel": "Notion",
    "upvotes": None,
    "post_created_at": "2024-03-15T10:00:00-07:00",
    "scraped_at": "2026-05-10T09:00:00+00:00",
    "category": "productivity",
    "signal_strength": "high",
    "summary": "Users want offline access",
    "star_rating": 2,
    "theme": "offline access",
    "app_rating_count": 50000,
    "developer_reply_text": None,
    "developer_replied_at": None,
    "bookmarked": 0,
    "notes": None,
}


@pytest.fixture
def db_v2(tmp_path):
    from backend.storage import init_db, migrate_v2
    db_path = tmp_path / "test.db"
    init_db(db_path)
    migrate_v2(db_path)
    return db_path


def test_bookmark_idea_sets_bookmarked(db_v2):
    save_idea(APPSTORE_IDEA, db_v2)
    ideas = get_ideas(db_v2)
    idea_id = ideas[0]["id"]
    bookmark_idea(idea_id, True, db_v2)
    updated = get_idea_by_id(idea_id, db_v2)
    assert updated["bookmarked"] == 1

def test_bookmark_idea_can_unbookmark(db_v2):
    save_idea(APPSTORE_IDEA, db_v2)
    ideas = get_ideas(db_v2)
    idea_id = ideas[0]["id"]
    bookmark_idea(idea_id, True, db_v2)
    bookmark_idea(idea_id, False, db_v2)
    updated = get_idea_by_id(idea_id, db_v2)
    assert updated["bookmarked"] == 0

def test_update_notes_saves_text(db_v2):
    save_idea(APPSTORE_IDEA, db_v2)
    ideas = get_ideas(db_v2)
    idea_id = ideas[0]["id"]
    update_notes(idea_id, "Checked — Notion is building this in v4", db_v2)
    updated = get_idea_by_id(idea_id, db_v2)
    assert updated["notes"] == "Checked — Notion is building this in v4"

def test_get_themes_returns_counts(db_v2):
    idea1 = {**APPSTORE_IDEA, "source_id": "a1", "theme": "offline access"}
    idea2 = {**APPSTORE_IDEA, "source_id": "a2", "theme": "offline access"}
    idea3 = {**APPSTORE_IDEA, "source_id": "a3", "theme": "dark mode"}
    for idea in [idea1, idea2, idea3]:
        save_idea(idea, db_v2)
    themes = get_themes(db_v2)
    theme_map = {t["theme"]: t["count"] for t in themes}
    assert theme_map["offline access"] == 2
    assert theme_map["dark mode"] == 1

def test_get_ideas_filters_by_bookmarked(db_v2):
    bookmarked = {**APPSTORE_IDEA, "source_id": "b1", "bookmarked": 1}
    not_bookmarked = {**APPSTORE_IDEA, "source_id": "b2", "bookmarked": 0}
    save_idea(bookmarked, db_v2)
    save_idea(not_bookmarked, db_v2)
    results = get_ideas(db_v2, bookmarked=True)
    assert len(results) == 1
    assert results[0]["source_id"] == "b1"


@pytest.fixture
def findings_db(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    migrate_v2(db_path)
    init_findings_db(db_path)
    # get_findings LEFT JOINs run_app_results for per-app icons; mirror prod,
    # where init_runs_db() also runs at startup, so the table always exists.
    init_runs_db(db_path)
    return db_path


SAMPLE_FINDING = {
    "run_id": "2026-05-11T10:00:00+00:00",
    "app_name": "Surfline",
    "app_id": "1042770271",
    "domain": "surfing",
    "need": "offline swell chart access",
    "description": "Users want to download charts for viewing without cell signal",
    "evidence_quotes": json.dumps(["I surf spots with no signal", "Would pay for offline maps"]),
    "frequency": 12,
    "scraped_at": "2026-05-11T10:05:00+00:00",
}

SAMPLE_RAW_REVIEW = {
    "source_id": "appstore_1042770271_999",
    "channel": "Surfline",
    "url": "https://apps.apple.com/us/app/id1042770271",
    "body": "Great app but needs offline mode",
    "title": "Needs offline",
    "star_rating": 2,
    "post_created_at": "2026-04-01T10:00:00+00:00",
}


def test_save_finding_stores_row(findings_db):
    save_finding(SAMPLE_FINDING, findings_db)
    findings = get_findings(db_path=findings_db)
    assert len(findings) == 1
    assert findings[0]["need"] == "offline swell chart access"
    assert findings[0]["app_name"] == "Surfline"
    assert findings[0]["frequency"] == 12


def test_get_findings_filters_by_app_name(findings_db):
    save_finding(SAMPLE_FINDING, findings_db)
    other = {**SAMPLE_FINDING, "app_name": "Magic Seaweed", "app_id": "406769166"}
    save_finding(other, findings_db)
    results = get_findings(db_path=findings_db, app_name="Surfline")
    assert len(results) == 1
    assert results[0]["app_name"] == "Surfline"


def test_get_findings_filters_by_domain(findings_db):
    save_finding(SAMPLE_FINDING, findings_db)
    other = {**SAMPLE_FINDING, "domain": "babies"}
    save_finding(other, findings_db)
    results = get_findings(db_path=findings_db, domain="surfing")
    assert len(results) == 1
    assert results[0]["domain"] == "surfing"


def test_get_findings_searches_need_and_description(findings_db):
    save_finding(SAMPLE_FINDING, findings_db)
    results = get_findings(db_path=findings_db, search="offline")
    assert len(results) == 1
    results = get_findings(db_path=findings_db, search="completely unrelated xyz")
    assert len(results) == 0


def _app_result(app_id, icon_url):
    return {
        "run_id": "2026-05-11T10:00:00+00:00",
        "app_id": app_id,
        "app_name": "Surfline",
        "reviews_scraped": 5,
        "reviews_passed": 2,
        "findings_count": 1,
        "status": "ok",
        "error_message": None,
        "scraped_at": "2026-05-11T10:05:00+00:00",
        "icon_url": icon_url,
    }


def test_get_findings_attaches_icon_url_from_run_app_results(findings_db):
    icon = "https://example.com/surfline/100x100bb.jpg"
    save_run_app_result(_app_result("1042770271", icon), findings_db)
    save_finding(SAMPLE_FINDING, findings_db)  # app_id 1042770271
    findings = get_findings(db_path=findings_db)
    assert len(findings) == 1
    assert findings[0]["icon_url"] == icon


def test_get_findings_icon_url_is_none_without_matching_app(findings_db):
    save_finding(SAMPLE_FINDING, findings_db)  # no run_app_results row for this app
    findings = get_findings(db_path=findings_db)
    assert findings[0]["icon_url"] is None


def test_save_raw_review_stores_row(findings_db):
    save_raw_review(SAMPLE_RAW_REVIEW, passed_prefilter=True, run_id="run1", db_path=findings_db)
    with get_connection(findings_db) as conn:
        rows = conn.execute("SELECT * FROM raw_reviews").fetchall()
    assert len(rows) == 1
    assert rows[0]["passed_prefilter"] == 1


def test_save_raw_review_ignores_duplicate(findings_db):
    save_raw_review(SAMPLE_RAW_REVIEW, passed_prefilter=True, run_id="run1", db_path=findings_db)
    save_raw_review(SAMPLE_RAW_REVIEW, passed_prefilter=True, run_id="run2", db_path=findings_db)
    with get_connection(findings_db) as conn:
        count = conn.execute("SELECT COUNT(*) FROM raw_reviews").fetchone()[0]
    assert count == 1


def test_init_findings_db_is_idempotent(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    init_findings_db(db_path)
    init_findings_db(db_path)  # second call should not raise
    with get_connection(db_path) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()]
    assert "findings" in tables
    assert "raw_reviews" in tables


from backend.storage import get_seen_source_ids, mark_reviews_analyzed


def test_get_seen_source_ids_returns_empty_for_unknown_app(findings_db):
    result = get_seen_source_ids("9999999", findings_db, loop_id=1)
    assert result == set()


def test_get_seen_source_ids_returns_source_ids_for_app(findings_db):
    save_raw_review(SAMPLE_RAW_REVIEW, passed_prefilter=True, run_id="run1", db_path=findings_db)
    mark_reviews_analyzed([SAMPLE_RAW_REVIEW["source_id"]], "run1", 1, findings_db)
    result = get_seen_source_ids("1042770271", findings_db, loop_id=1)
    assert result == {"appstore_1042770271_999"}


def test_get_seen_source_ids_excludes_other_apps(findings_db):
    save_raw_review(SAMPLE_RAW_REVIEW, passed_prefilter=True, run_id="run1", db_path=findings_db)
    other = {**SAMPLE_RAW_REVIEW, "source_id": "appstore_9999999_1", "url": "https://apps.apple.com/us/app/id9999999"}
    save_raw_review(other, passed_prefilter=True, run_id="run1", db_path=findings_db)
    mark_reviews_analyzed([SAMPLE_RAW_REVIEW["source_id"], other["source_id"]], "run1", 1, findings_db)
    result = get_seen_source_ids("1042770271", findings_db, loop_id=1)
    assert result == {"appstore_1042770271_999"}
    assert "appstore_9999999_1" not in result
from backend.storage import init_runs_db, create_run, append_run_log, finish_run


@pytest.fixture
def runs_db(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    migrate_v2(db_path)
    init_findings_db(db_path)
    init_runs_db(db_path)
    return db_path


def test_init_runs_db_creates_runs_table(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    init_runs_db(db_path)
    with get_connection(db_path) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()]
    assert "runs" in tables
    assert "run_app_results" in tables


def test_init_runs_db_creates_correct_columns(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    init_runs_db(db_path)
    with get_connection(db_path) as conn:
        run_cols = [r[1] for r in conn.execute("PRAGMA table_info(runs)").fetchall()]
        app_cols = [r[1] for r in conn.execute("PRAGMA table_info(run_app_results)").fetchall()]
    for col in ["id", "run_id", "started_at", "finished_at", "status",
                "reviews_scraped", "reviews_passed", "findings_count", "error_message", "log"]:
        assert col in run_cols
    for col in ["id", "run_id", "app_id", "app_name", "reviews_scraped",
                "reviews_passed", "findings_count", "status", "error_message", "scraped_at"]:
        assert col in app_cols


def test_init_runs_db_is_idempotent(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    init_runs_db(db_path)
    init_runs_db(db_path)  # calling twice must not raise
    with get_connection(db_path) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()]
    assert tables.count("runs") == 1
    assert tables.count("run_app_results") == 1


def test_create_run_inserts_row_with_running_status(runs_db):
    create_run("run-001", "2026-05-30T10:00:00+00:00", runs_db)
    with get_connection(runs_db) as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = 'run-001'").fetchone()
    assert row is not None
    assert row["status"] == "running"
    assert row["started_at"] == "2026-05-30T10:00:00+00:00"
    assert row["finished_at"] is None
    assert row["log"] is None


def test_create_run_duplicate_raises(runs_db):
    create_run("run-001", "2026-05-30T10:00:00+00:00", runs_db)
    with pytest.raises(Exception):
        create_run("run-001", "2026-05-30T10:01:00+00:00", runs_db)


def test_append_run_log_adds_lines(runs_db):
    create_run("run-002", "2026-05-30T10:00:00+00:00", runs_db)
    append_run_log("run-002", "Starting scrape...", runs_db)
    append_run_log("run-002", "42 reviews fetched", runs_db)
    with get_connection(runs_db) as conn:
        row = conn.execute("SELECT log FROM runs WHERE run_id = 'run-002'").fetchone()
    assert row["log"] == "Starting scrape...\n42 reviews fetched\n"


def test_finish_run_updates_status_and_counts(runs_db):
    create_run("run-003", "2026-05-30T10:00:00+00:00", runs_db)
    finish_run(
        "run-003",
        status="done",
        reviews_scraped=100,
        reviews_passed=40,
        findings_count=12,
        finished_at="2026-05-30T10:05:00+00:00",
        db_path=runs_db,
    )
    with get_connection(runs_db) as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = 'run-003'").fetchone()
    assert row["status"] == "done"
    assert row["reviews_scraped"] == 100
    assert row["reviews_passed"] == 40
    assert row["findings_count"] == 12
    assert row["finished_at"] == "2026-05-30T10:05:00+00:00"
    assert row["error_message"] is None


def test_finish_run_stores_error_message(runs_db):
    create_run("run-004", "2026-05-30T10:00:00+00:00", runs_db)
    finish_run("run-004", status="error", error_message="Connection timeout", db_path=runs_db)
    with get_connection(runs_db) as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = 'run-004'").fetchone()
    assert row["status"] == "error"
    assert row["error_message"] == "Connection timeout"


def test_finish_run_sets_finished_at_automatically(runs_db):
    create_run("run-005", "2026-05-30T10:00:00+00:00", runs_db)
    finish_run("run-005", status="done", db_path=runs_db)
    with get_connection(runs_db) as conn:
        row = conn.execute("SELECT finished_at FROM runs WHERE run_id = 'run-005'").fetchone()
    assert row["finished_at"] is not None


from backend.storage import save_run_app_result, get_runs, get_current_run, get_run_detail

SAMPLE_APP_RESULT = {
    "run_id": "run-A",
    "app_id": "1042770271",
    "app_name": "Surfline",
    "reviews_scraped": 30,
    "reviews_passed": 12,
    "findings_count": 3,
    "status": "ok",
    "error_message": None,
    "scraped_at": "2026-05-30T10:05:00+00:00",
}


def test_save_run_app_result_stores_row(runs_db):
    create_run("run-A", "2026-05-30T10:00:00+00:00", runs_db)
    save_run_app_result(SAMPLE_APP_RESULT, runs_db)
    with get_connection(runs_db) as conn:
        rows = conn.execute(
            "SELECT * FROM run_app_results WHERE run_id = 'run-A'"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0]["app_name"] == "Surfline"
    assert rows[0]["status"] == "ok"


def test_get_runs_returns_list_ordered_by_started_at(runs_db):
    create_run("run-B1", "2026-05-29T10:00:00+00:00", runs_db)
    create_run("run-B2", "2026-05-30T10:00:00+00:00", runs_db)
    finish_run("run-B1", "done", reviews_scraped=10, db_path=runs_db)
    runs = get_runs(db_path=runs_db)
    assert len(runs) == 2
    assert runs[0]["run_id"] == "run-B2"   # most recent first
    assert runs[1]["run_id"] == "run-B1"


def test_get_runs_does_not_include_log_column(runs_db):
    create_run("run-C", "2026-05-30T10:00:00+00:00", runs_db)
    append_run_log("run-C", "some log line", runs_db)
    runs = get_runs(db_path=runs_db)
    assert "log" not in runs[0]


def test_get_runs_respects_limit(runs_db):
    for i in range(5):
        create_run(f"run-D{i}", f"2026-05-30T10:0{i}:00+00:00", runs_db)
    runs = get_runs(limit=3, db_path=runs_db)
    assert len(runs) == 3


def test_get_current_run_returns_running_run(runs_db):
    create_run("run-E", "2026-05-30T10:00:00+00:00", runs_db)
    append_run_log("run-E", "Scraping...", runs_db)
    current = get_current_run(runs_db)
    assert current is not None
    assert current["run_id"] == "run-E"
    assert current["status"] == "running"
    assert "log_lines" in current
    assert "Scraping..." in current["log_lines"]
    assert "log" not in current


def test_get_current_run_returns_none_when_no_running_run(runs_db):
    create_run("run-F", "2026-05-30T10:00:00+00:00", runs_db)
    finish_run("run-F", "done", db_path=runs_db)
    assert get_current_run(runs_db) is None


def test_get_run_detail_includes_app_results(runs_db):
    create_run("run-G", "2026-05-30T10:00:00+00:00", runs_db)
    result_1 = {**SAMPLE_APP_RESULT, "run_id": "run-G", "app_name": "Surfline"}
    result_2 = {**SAMPLE_APP_RESULT, "run_id": "run-G", "app_name": "Magic Seaweed", "app_id": "406769166"}
    save_run_app_result(result_1, runs_db)
    save_run_app_result(result_2, runs_db)
    detail = get_run_detail("run-G", runs_db)
    assert detail is not None
    assert len(detail["app_results"]) == 2
    names = {r["app_name"] for r in detail["app_results"]}
    assert names == {"Surfline", "Magic Seaweed"}


def test_get_run_detail_includes_log_lines(runs_db):
    create_run("run-H", "2026-05-30T10:00:00+00:00", runs_db)
    append_run_log("run-H", "Line 1", runs_db)
    append_run_log("run-H", "Line 2", runs_db)
    detail = get_run_detail("run-H", runs_db)
    assert detail["log_lines"] == ["Line 1", "Line 2"]
    assert "log" not in detail


def test_get_run_detail_returns_none_for_missing_run(runs_db):
    assert get_run_detail("nonexistent-run", runs_db) is None


def test_get_current_run_returns_none_when_no_runs(runs_db):
    assert get_current_run(runs_db) is None


# --- Findings migration ---

from backend.storage import migrate_findings_v2


def test_init_findings_db_has_no_business_potential_columns(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    init_findings_db(db_path)
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(findings)").fetchall()]
    assert "business_potential" not in cols
    assert "business_potential_rationale" not in cols


def test_migrate_findings_v2_adds_columns_to_existing_table(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    # Simulate old findings table without the new columns
    with get_connection(db_path) as conn:
        conn.execute("""
            CREATE TABLE findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                app_id TEXT NOT NULL,
                domain TEXT NOT NULL,
                need TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence_quotes TEXT NOT NULL,
                frequency INTEGER NOT NULL,
                scraped_at TEXT NOT NULL
            )
        """)
    migrate_findings_v2(db_path)
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(findings)").fetchall()]
    assert "review_indices" in cols
    assert "opportunity_score" in cols


def test_migrate_findings_v2_is_idempotent(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    init_findings_db(db_path)
    migrate_findings_v2(db_path)
    migrate_findings_v2(db_path)  # calling twice must not raise
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(findings)").fetchall()]
    assert cols.count("opportunity_score") == 1


# --- Phase 8: opportunity score columns ---

def test_save_finding_stores_opportunity_score_and_signals(findings_db):
    signals = json.dumps({"user": "coaches", "hard_to_fix": {"test": "different_user", "why": "w"}})
    save_finding({**SAMPLE_FINDING, "opportunity_score": 3, "opportunity_rationale": "hard to fix plus workaround",
                  "opportunity_signals": signals}, findings_db)
    row = get_findings(db_path=findings_db)[0]
    assert row["opportunity_score"] == 3
    assert row["opportunity_rationale"] == "hard to fix plus workaround"
    assert row["opportunity_signals"]["user"] == "coaches"


def test_save_finding_without_opportunity_score_stores_null(findings_db):
    save_finding(SAMPLE_FINDING, findings_db)
    assert get_findings(db_path=findings_db)[0]["opportunity_score"] is None


def test_migrate_findings_v2_adds_opportunity_columns(tmp_path):
    db_path = tmp_path / "test.db"
    with get_connection(db_path) as conn:
        conn.execute("CREATE TABLE findings (id INTEGER PRIMARY KEY, need TEXT)")
    migrate_findings_v2(db_path)
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(findings)").fetchall()]
    assert {"opportunity_score", "opportunity_rationale", "opportunity_signals"} <= set(cols)
