"""Phase 7: the user's 👍/👎 ratings of findings (storage + API)."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import backend.storage as storage_module
from backend.storage import (
    clear_finding_rating, get_connection, get_finding_rating, get_findings,
    get_rated_findings, init_findings_db, init_loops_db, init_runs_db,
    migrate_findings_v2, migrate_loop_id_columns, save_finding, set_finding_rating,
)

FINDING = {
    "run_id": "2026-05-11T10:00:00+00:00",
    "app_name": "Surfline",
    "app_id": "1042770271",
    "domain": "surfing",
    "need": "offline swell chart access",
    "description": "Users want to download charts for viewing without cell signal",
    "evidence_quotes": json.dumps(["I surf spots with no signal"]),
    "frequency": 3,
    "scraped_at": "2026-05-11T10:05:00+00:00",
}


@pytest.fixture
def db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    init_findings_db(db_path)
    init_runs_db(db_path)
    init_loops_db(db_path)
    migrate_loop_id_columns(db_path)
    monkeypatch.setattr(storage_module, "DB_PATH", db_path)
    return db_path


@pytest.fixture
def finding_id(db):
    return save_finding(FINDING, db)


# --- storage -----------------------------------------------------------------

def test_unrated_finding_has_null_rating(db, finding_id):
    assert get_findings(db_path=db)[0]["rating"] is None


def test_set_rating_is_returned_with_findings(db, finding_id):
    set_finding_rating(finding_id, "up", score=3, note="  real gap  ", db_path=db)
    rating = get_findings(db_path=db)[0]["rating"]
    assert rating["verdict"] == "up"
    assert rating["score"] == 3
    assert rating["note"] == "real gap"
    assert rating["created_at"] and rating["updated_at"]


def test_set_rating_upserts_and_keeps_created_at(db, finding_id):
    first = set_finding_rating(finding_id, "up", db_path=db)
    second = set_finding_rating(finding_id, "down", score=1, db_path=db)
    assert second["verdict"] == "down" and second["score"] == 1
    assert second["created_at"] == first["created_at"]
    assert second["updated_at"] >= first["updated_at"]
    with get_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM finding_ratings").fetchone()[0] == 1


def test_blank_note_is_stored_as_null(db, finding_id):
    assert set_finding_rating(finding_id, "down", note="   ", db_path=db)["note"] is None


@pytest.mark.parametrize("verdict,score", [
    ("meh", None), ("up", 5), ("up", -1), ("up", 2), ("down", 3), ("up", True),
])
def test_invalid_ratings_are_rejected(db, finding_id, verdict, score):
    with pytest.raises(ValueError):
        set_finding_rating(finding_id, verdict, score=score, db_path=db)
    assert get_finding_rating(finding_id, db) is None


def test_clear_rating(db, finding_id):
    set_finding_rating(finding_id, "up", db_path=db)
    clear_finding_rating(finding_id, db)
    assert get_finding_rating(finding_id, db) is None
    clear_finding_rating(finding_id, db)  # clearing twice is a no-op


def test_get_rated_findings_returns_only_rated(db, finding_id):
    other = save_finding({**FINDING, "need": "other"}, db)
    set_finding_rating(other, "down", score=0, db_path=db)
    rated = get_rated_findings(db)
    assert [f["id"] for f in rated] == [other]
    assert rated[0]["rating"]["score"] == 0


def test_init_findings_db_creates_ratings_table_idempotently(tmp_path):
    db_path = tmp_path / "t.db"
    init_findings_db(db_path)
    init_findings_db(db_path)
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(finding_ratings)")]
    assert cols == ["finding_id", "verdict", "score", "note", "created_at", "updated_at"]


def test_db_check_constraints_back_up_validation(db, finding_id):
    with pytest.raises(sqlite3.IntegrityError):
        with get_connection(db) as conn:
            conn.execute(
                "INSERT INTO finding_ratings VALUES (?, 'sideways', NULL, NULL, 'x', 'x')",
                (finding_id,),
            )


def test_migrate_findings_v2_adds_review_indices_to_old_table(tmp_path):
    db_path = tmp_path / "old.db"
    with get_connection(db_path) as conn:
        conn.execute("""CREATE TABLE findings (id INTEGER PRIMARY KEY, run_id TEXT, app_name TEXT,
            app_id TEXT, domain TEXT, need TEXT, description TEXT, evidence_quotes TEXT,
            frequency INTEGER, scraped_at TEXT, loop_id INTEGER)""")
    migrate_findings_v2(db_path)
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(findings)")]
    assert "review_indices" in cols


def test_save_finding_stores_review_indices(db):
    fid = save_finding({**FINDING, "review_indices": json.dumps([1, 4])}, db)
    row = next(f for f in get_findings(db_path=db) if f["id"] == fid)
    assert json.loads(row["review_indices"]) == [1, 4]


# --- API ---------------------------------------------------------------------

@pytest.fixture
def client(db):
    from backend.api import app
    return TestClient(app)


def test_put_rating_then_findings_include_it(client, finding_id):
    res = client.put(f"/api/findings/{finding_id}/rating", json={"verdict": "up", "score": 4, "note": "yes"})
    assert res.status_code == 200
    assert res.json()["verdict"] == "up"
    finding = client.get("/api/findings").json()[0]
    assert finding["rating"]["score"] == 4
    assert finding["rating"]["note"] == "yes"


def test_put_rating_without_score_or_note(client, finding_id):
    res = client.put(f"/api/findings/{finding_id}/rating", json={"verdict": "down"})
    assert res.status_code == 200
    assert res.json()["score"] is None


def test_put_rating_rejects_score_that_disagrees_with_verdict(client, finding_id):
    res = client.put(f"/api/findings/{finding_id}/rating", json={"verdict": "up", "score": 1})
    assert res.status_code == 422
    assert client.get("/api/findings").json()[0]["rating"] is None


def test_put_rating_rejects_bad_verdict(client, finding_id):
    res = client.put(f"/api/findings/{finding_id}/rating", json={"verdict": "maybe"})
    assert res.status_code == 422


def test_put_rating_on_missing_finding_is_404(client):
    assert client.put("/api/findings/999/rating", json={"verdict": "up"}).status_code == 404


def test_delete_rating(client, finding_id):
    client.put(f"/api/findings/{finding_id}/rating", json={"verdict": "up"})
    res = client.delete(f"/api/findings/{finding_id}/rating")
    assert res.status_code == 200
    assert client.get("/api/findings").json()[0]["rating"] is None


def test_delete_rating_on_missing_finding_is_404(client):
    assert client.delete("/api/findings/999/rating").status_code == 404
