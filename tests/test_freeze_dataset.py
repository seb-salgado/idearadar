import json
import pytest
from backend.storage import get_connection, init_findings_db, init_runs_db, init_loops_db
from evals.freeze_dataset import freeze_dataset


@pytest.fixture
def db(tmp_path):
    db_path = tmp_path / "test.db"
    init_findings_db(db_path)
    init_runs_db(db_path)
    init_loops_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO loops (id, name, category, created_at) VALUES (1, 'Supplement scanners', 'supplements', 'x')")
    return db_path


def add_app_run(db_path, run_id, app_name, n_passed, n_rejected=0, status="ok"):
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO run_app_results (run_id, app_id, app_name, reviews_passed, status, scraped_at, loop_id) "
            "VALUES (?, ?, ?, ?, ?, 'x', 1)",
            (run_id, app_name, app_name, n_passed, status),
        )
        for i in range(n_passed + n_rejected):
            conn.execute(
                "INSERT INTO raw_reviews (source_id, app_name, app_id, body, title, star_rating, "
                "post_created_at, run_id, passed_prefilter, loop_id) VALUES (?, ?, ?, ?, 't', 2, 'd', ?, ?, 1)",
                (f"{run_id}-{app_name}-{i}", app_name, app_name, f"body {i}", run_id, 1 if i < n_passed else 0),
            )


def add_finding(db_path, run_id, app_name, need):
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO findings (run_id, app_name, app_id, domain, need, description, evidence_quotes, "
            "frequency, scraped_at, opportunity_score, loop_id) "
            "VALUES (?, ?, ?, 'supplements', ?, 'desc', '[\"q\"]', 2, 'x', 3, 1)",
            (run_id, app_name, app_name, need),
        )


def test_freezes_latest_big_enough_run_per_app(db, tmp_path):
    add_app_run(db, "2026-06-01", "Yuka", 10)
    add_app_run(db, "2026-06-12", "Yuka", 12)
    add_app_run(db, "2026-06-20", "Yuka", 2)   # latest, but too small
    add_app_run(db, "2026-06-12", "Tiny", 3)   # never big enough

    manifest = freeze_dataset(db, tmp_path / "v1", min_reviews=8, holdout_apps=set())

    assert [(b["app_name"], b["run_id"]) for b in manifest["batches"]] == [("Yuka", "2026-06-12")]


def test_batch_holds_only_passed_reviews_in_original_order(db, tmp_path):
    add_app_run(db, "r1", "Yuka", 9, n_rejected=4)
    manifest = freeze_dataset(db, tmp_path / "v1", min_reviews=8, holdout_apps=set())

    batch = json.loads((tmp_path / "v1" / manifest["batches"][0]["file"]).read_text())
    assert [r["body"] for r in batch["reviews"]] == [f"body {i}" for i in range(9)]
    assert batch["category"] == "supplements"
    assert batch["loop_name"] == "Supplement scanners"


def test_batch_keeps_original_findings(db, tmp_path):
    add_app_run(db, "r1", "Yuka", 9)
    add_finding(db, "r1", "Yuka", "transparent scoring")
    add_finding(db, "other-run", "Yuka", "not this one")
    manifest = freeze_dataset(db, tmp_path / "v1", min_reviews=8, holdout_apps=set())

    batch = json.loads((tmp_path / "v1" / manifest["batches"][0]["file"]).read_text())
    assert [f["need"] for f in batch["original_findings"]] == ["transparent scoring"]
    assert batch["original_findings"][0]["evidence_quotes"] == ["q"]


def test_marks_holdout_apps(db, tmp_path):
    add_app_run(db, "r1", "Yuka", 9)
    add_app_run(db, "r1", "Fig", 9)
    manifest = freeze_dataset(db, tmp_path / "v1", min_reviews=8, holdout_apps={"Fig"})

    splits = {b["app_name"]: b["split"] for b in manifest["batches"]}
    assert splits == {"Yuka": "dev", "Fig": "holdout"}


def test_refuses_to_overwrite_a_frozen_version(db, tmp_path):
    add_app_run(db, "r1", "Yuka", 9)
    freeze_dataset(db, tmp_path / "v1", min_reviews=8, holdout_apps=set())
    with pytest.raises(FileExistsError):
        freeze_dataset(db, tmp_path / "v1", min_reviews=8, holdout_apps=set())


# --- freeze_pooled_dataset: every stored review per app, as of one date ---

from evals.freeze_dataset import freeze_pooled_dataset

LONG = " ".join(["word"] * 25)


def add_review(db_path, source_id, app_id, app_name, created, body=LONG, run_id="r1"):
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO raw_reviews (source_id, app_name, app_id, body, title, star_rating, "
            "post_created_at, run_id, passed_prefilter, loop_id) VALUES (?, ?, ?, ?, 't', 2, ?, ?, 0, 1)",
            (source_id, app_name, app_id, body, created, run_id),
        )


def set_curated(db_path, app_ids):
    with get_connection(db_path) as conn:
        conn.execute("UPDATE loops SET curated_apps = ? WHERE id = 1", (json.dumps(app_ids),))


def test_pooled_batch_holds_every_run_and_every_name_of_an_app(db, tmp_path):
    set_curated(db, ["123"])
    add_review(db, "a", "123", "BitePal: Food Calorie Tracker", "2026-09-01T00:00:00+00:00", run_id="r1")
    add_review(db, "b", "123", "Food Calorie Tracker: BitePal", "2026-09-20T00:00:00+00:00", run_id="r2")
    add_review(db, "c", "999", "Not in the loop", "2026-09-20T00:00:00+00:00")

    manifest = freeze_pooled_dataset(db, tmp_path / "v2", as_of="2026-10-02T00:00:00+00:00",
                                     max_age_days=180, holdout_apps=set())

    batch = json.loads((tmp_path / "v2" / manifest["batches"][0]["file"]).read_text())
    assert len(manifest["batches"]) == 1
    assert [r["source_id"] for r in batch["reviews"]] == ["b", "a"]  # newest first
    assert batch["app_name"] == "Food Calorie Tracker: BitePal"  # the latest name


def test_pooled_batch_applies_the_prefilter_as_of_the_freeze_date(db, tmp_path):
    set_curated(db, ["123"])
    add_review(db, "fresh", "123", "Yuka", "2026-09-01T00:00:00+00:00")
    add_review(db, "old", "123", "Yuka", "2026-01-01T00:00:00+00:00")
    add_review(db, "short", "123", "Yuka", "2026-09-01T00:00:00+00:00", body="too short")
    add_review(db, "noise", "123", "Yuka", "2026-09-01T00:00:00+00:00", body=LONG + " crashes")

    manifest = freeze_pooled_dataset(db, tmp_path / "v2", as_of="2026-10-02T00:00:00+00:00",
                                     max_age_days=180, holdout_apps=set())

    batch = json.loads((tmp_path / "v2" / manifest["batches"][0]["file"]).read_text())
    assert [r["source_id"] for r in batch["reviews"]] == ["fresh"]
    assert manifest["as_of"] == "2026-10-02T00:00:00+00:00"


from evals.freeze_dataset import split_halves


def write_pooled(tmp_path):
    ds = tmp_path / "v2"
    (ds / "batches").mkdir(parents=True)
    reviews = [{"source_id": f"s{i}", "title": "t", "body": "b", "star_rating": 2,
                "post_created_at": f"2026-09-0{i}T00:00:00+00:00"} for i in (3, 1, 2)]
    batch = {"id": "loop__app", "split": "dev", "loop_name": "Loop", "category": "c", "app_name": "App",
             "app_id": "1", "run_id": None, "reviews": reviews, "original_findings": []}
    (ds / "batches" / "loop__app.json").write_text(json.dumps(batch))
    (ds / "manifest.json").write_text(json.dumps({"pooled": True, "as_of": "x", "max_age_days": 180,
                                                  "batches": [{"id": "loop__app", "file": "batches/loop__app.json",
                                                               "split": "dev"}]}))
    return ds


def test_halves_put_older_reviews_in_the_first_run(tmp_path):
    ds = write_pooled(tmp_path)
    first, second = split_halves(ds, tmp_path / "a", tmp_path / "b")
    a = json.loads((tmp_path / "a" / "batches" / "loop__app.json").read_text())
    b = json.loads((tmp_path / "b" / "batches" / "loop__app.json").read_text())
    assert [r["source_id"] for r in a["reviews"]] == ["s1"]
    assert [r["source_id"] for r in b["reviews"]] == ["s2", "s3"]
    assert first["max_age_days"] == 180 and second["half"] == 2 and second["halves_of"] == "v2"


def test_an_app_with_one_review_is_only_in_the_second_run(tmp_path):
    ds = write_pooled(tmp_path)
    batch = json.loads((ds / "batches" / "loop__app.json").read_text())
    batch["reviews"] = batch["reviews"][:1]
    (ds / "batches" / "loop__app.json").write_text(json.dumps(batch))
    first, second = split_halves(ds, tmp_path / "a", tmp_path / "b")
    assert first["batches"] == [] and len(second["batches"]) == 1


def test_halves_never_overwrite_and_write_nothing_on_conflict(tmp_path):
    ds = write_pooled(tmp_path)
    (tmp_path / "b").mkdir()
    with pytest.raises(FileExistsError):
        split_halves(ds, tmp_path / "a", tmp_path / "b")
    assert not (tmp_path / "a").exists()
