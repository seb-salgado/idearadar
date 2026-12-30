"""The apps the agent suggests, and the reviews found for them."""
import pytest

from backend import storage
from backend.activity import get_suggested_apps


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "ideas.db"
    monkeypatch.setattr(storage, "DB_PATH", path)
    storage.init_findings_db(path)
    return path


def write(db, app_id, *bodies):
    with storage.get_connection(db) as conn:
        for i, body in enumerate(bodies):
            conn.execute("INSERT INTO raw_reviews(source_id, app_id, app_name, title, body, star_rating, post_created_at) "
                         "VALUES (?, ?, 'Spark Mail', 'Title', ?, 2, ?)", (f"{app_id}-{i}", app_id, body, f"2026-12-0{i + 1}"))


def found(db, *names):
    return [r["body"] for r in storage.get_reviews_naming(["1"], list(names), db)]


def test_reviews_that_name_an_app_newest_first(db):
    write(db, "1", "Go Protonmail, it is free", "My Proton VPN breaks it", "I prefer proton mail.", "Protonmailer")
    write(db, "2", "Proton Mail, in an app it doesn't watch")
    assert found(db, "Proton Mail") == ["I prefer proton mail.", "Go Protonmail, it is free"]
    assert found(db) == found(db, " ") == []


def test_the_name_comes_as_the_review_wrote_it(db):
    write(db, "1", "I went back to protonmail", "Nothing in here")
    with storage.get_connection(db) as conn:
        conn.execute("UPDATE raw_reviews SET title = 'Proton Mail wins' WHERE source_id = '1-1'")
    assert [r["named"] for r in storage.get_reviews_naming(["1"], ["Proton Mail"], db)] == [None, "protonmail"]


def test_a_suggestion_has_its_reason_and_reviews(db):
    write(db, "1", "Canary has read receipts", "Proton Mail is nicer")
    loop = {"id": 1, "curated_apps": ["1", "9"], "app_names": {}, "agent_state": {"excluded_apps": ["8"], "apps_to_try_next": [
        {"id": "5", "name": "Canary Mail: AI Email", "called": "Canary", "reason": "Why"},
        {"id": "6", "name": "Encrypted Email - Proton Mail"}, {"id": "8", "name": "Removed"}, {"id": "9", "name": "Listed"}]}}
    canary, proton = get_suggested_apps(loop, db)
    assert (canary["app_id"], canary["reason"]) == ("5", "Why")
    assert [(r["body"], r["app_name"]) for r in canary["reviews"]] == [("Canary has read receipts", "Spark Mail")]
    assert (proton["reason"], [r["body"] for r in proton["reviews"]]) == (None, ["Proton Mail is nicer"])
