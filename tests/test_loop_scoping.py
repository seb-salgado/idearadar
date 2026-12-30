import pytest
from backend.storage import (
    init_findings_db,
    init_runs_db,
    migrate_loop_id_columns,
    save_finding,
    get_findings,
    create_run,
    finish_run,
    get_runs,
    get_current_run,
    save_run_app_result,
    save_raw_review,
    get_stats,
    get_apps_db_info,
)


@pytest.fixture
def db(tmp_path):
    db_path = tmp_path / "test.db"
    init_findings_db(db_path)
    init_runs_db(db_path)
    migrate_loop_id_columns(db_path)
    return db_path


def _finding(loop_id, **over):
    base = {
        "run_id": "r1", "app_name": "App", "app_id": "1",
        "domain": "supplements", "need": "n", "description": "d",
        "evidence_quotes": "[]", "frequency": 1,
        "scraped_at": "2026-06-12T00:00:00+00:00", "loop_id": loop_id,
    }
    base.update(over)
    return base


def test_findings_are_scoped_by_loop(db):
    save_finding(_finding(1, app_name="A"), db)
    save_finding(_finding(2, app_name="B"), db)
    loop1 = get_findings(db_path=db, loop_id=1)
    assert len(loop1) == 1
    assert loop1[0]["app_name"] == "A"


def test_runs_are_scoped_by_loop(db):
    create_run("r1", "2026-06-12T00:00:00+00:00", db_path=db, loop_id=1)
    create_run("r2", "2026-06-12T00:01:00+00:00", db_path=db, loop_id=2)
    finish_run("r1", "done", db_path=db)
    finish_run("r2", "done", db_path=db)
    runs = get_runs(loop_id=1, db_path=db)
    assert [r["run_id"] for r in runs] == ["r1"]


def test_current_run_is_scoped_by_loop(db):
    create_run("r1", "2026-06-12T00:00:00+00:00", db_path=db, loop_id=1)
    # A running job belongs to loop 1, so loop 2 has no current run
    assert get_current_run(loop_id=1, db_path=db)["run_id"] == "r1"
    assert get_current_run(loop_id=2, db_path=db) is None


def test_stats_count_reviews_for_one_loop(db):
    save_raw_review({"source_id": "s1", "channel": "A", "url": "x", "body": "b"},
                    passed_prefilter=True, run_id="r1", db_path=db, loop_id=1)
    save_raw_review({"source_id": "s2", "channel": "A", "url": "x", "body": "b"},
                    passed_prefilter=True, run_id="r1", db_path=db, loop_id=1)
    save_raw_review({"source_id": "s3", "channel": "B", "url": "y", "body": "b"},
                    passed_prefilter=True, run_id="r2", db_path=db, loop_id=2)
    assert get_stats(loop_id=1, db_path=db)["total_reviews"] == 2
    assert get_stats(loop_id=2, db_path=db)["total_reviews"] == 1


def test_apps_db_info_scoped_by_loop(db):
    create_run("r1", "2026-06-12T00:00:00+00:00", db_path=db, loop_id=1)
    finish_run("r1", "done", db_path=db)
    save_run_app_result({
        "run_id": "r1", "app_id": "1", "app_name": "A", "reviews_scraped": 5,
        "reviews_passed": 2, "findings_count": 3, "status": "ok",
        "error_message": None, "scraped_at": "2026-06-12T00:05:00+00:00", "loop_id": 1,
    }, db_path=db)
    save_run_app_result({
        "run_id": "r1", "app_id": "9", "app_name": "Other", "reviews_scraped": 1,
        "reviews_passed": 1, "findings_count": 1, "status": "ok",
        "error_message": None, "scraped_at": "2026-06-12T00:05:00+00:00", "loop_id": 2,
    }, db_path=db)
    info = get_apps_db_info(loop_id=1, db_path=db)
    assert "1" in info
    assert "9" not in info
