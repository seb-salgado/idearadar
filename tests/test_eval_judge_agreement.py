"""Phase 7: exporting dashboard ratings and measuring judge agreement with them."""
import json
from unittest.mock import MagicMock

import pytest

from backend.storage import (
    create_loop, init_findings_db, init_loops_db, init_runs_db, migrate_loop_id_columns,
    save_finding, save_raw_review, save_run_app_result, set_finding_rating,
)
from evals import judge_agreement as ja
from evals.export_dashboard_ratings import export

RUN = "2026-09-01T00:00:00+00:00"
REVIEWS = [
    ("Scores feel paid", "I think the brands pay for better scores here"),
    ("Crashes", "The app crashes every time I scan"),
    ("Trust", "Paid placement ruins the whole point of the scores"),
]


@pytest.fixture
def db(tmp_path):
    db_path = tmp_path / "t.db"
    init_findings_db(db_path)
    init_runs_db(db_path)
    init_loops_db(db_path)
    migrate_loop_id_columns(db_path)
    loop_id = create_loop({"name": "Supplements", "category": "health"}, db_path)
    for k, (title, body) in enumerate(REVIEWS):
        save_raw_review({"source_id": f"appstore_1_{k}", "channel": "Yuka", "url": "https://apps.apple.com/id1",
                         "title": title, "body": body, "star_rating": 1}, True, RUN, db_path, loop_id)
    save_raw_review({"source_id": "appstore_1_x", "channel": "Yuka", "url": "u", "title": "", "body": "dropped",
                     "star_rating": 1}, False, RUN, db_path, loop_id)
    save_run_app_result({"run_id": RUN, "app_id": "1", "app_name": "Yuka", "loop_id": loop_id,
                         "reviews_scraped": 4, "reviews_passed": len(REVIEWS), "findings_count": 1,
                         "status": "ok", "scraped_at": RUN, "error_message": None}, db_path)
    return db_path, loop_id


def _finding(loop_id, **kw):
    return {"run_id": RUN, "app_name": "Yuka", "app_id": "1", "domain": "health", "need": "trust in scores",
            "description": "d", "evidence_quotes": json.dumps(["brands pay for better scores"]),
            "frequency": 2, "scraped_at": RUN, "loop_id": loop_id, **kw}


def test_export_uses_stored_review_indices(db):
    db_path, loop_id = db
    fid = save_finding(_finding(loop_id, review_indices=json.dumps([1, 3])), db_path)
    set_finding_rating(fid, "up", score=3, note="n", db_path=db_path)
    data = export(db_path)
    assert data["blind"] is True
    assert data["ratings"][str(fid)]["verdict"] == "up"
    f = data["findings"][0]
    assert f["cited_by"] == "review_indices"
    assert f["batch_size"] == 3  # prefilter-rejected review excluded
    assert [r["n"] for r in f["reviews"]] == [1, 3]
    assert f["quotes"] == [{"text": "brands pay for better scores", "result": "credited"}]
    assert f["loop"] == "Supplements"


def test_export_falls_back_to_quote_matching(db):
    db_path, loop_id = db
    fid = save_finding(_finding(loop_id), db_path)  # no review_indices (pre-Phase 7 finding)
    set_finding_rating(fid, "down", db_path=db_path)
    f = export(db_path)["findings"][0]
    assert f["cited_by"] == "quote_match"
    assert [r["n"] for r in f["reviews"]] == [1]


def test_export_skips_unrated(db):
    db_path, loop_id = db
    save_finding(_finding(loop_id), db_path)
    assert export(db_path)["findings"] == []


def test_judge_prompt_built_from_export_includes_reviews(db):
    db_path, loop_id = db
    fid = save_finding(_finding(loop_id, review_indices=json.dumps([1])), db_path)
    set_finding_rating(fid, "up", db_path=db_path)
    prompt = ja.judge.build_prompt(export(db_path)["findings"][0])
    assert "[1] Stars: 1/5" in prompt and "brands pay for better scores" in prompt


# --- agreement -----------------------------------------------------------------

def test_agreement_maps_thumbs_to_score_3_plus():
    ratings = {"a": {"verdict": "up", "score": 3}, "b": {"verdict": "down", "score": 1},
               "c": {"verdict": "down", "score": None}, "d": {"verdict": "up", "score": None}}
    judge = {"a": 3, "b": 0, "c": 2, "d": 2}
    result = ja.agreement(ratings, judge)
    assert result["n"] == 4
    assert result["thumbs"]["agree_pct"] == 75.0
    assert result["thumbs"]["confusion"] == {
        "user_up": {"judge_up": 1, "judge_down": 1},
        "user_down": {"judge_up": 0, "judge_down": 2},
    }
    assert result["score"]["n"] == 2
    assert result["score"]["exact_pct"] == 50.0
    assert result["score"]["within_1_pct"] == 100.0
    assert result["score"]["confusion"]["1"]["0"] == 1


def test_kappa_is_zero_for_a_rater_that_always_says_down():
    pairs = [(False, False)] * 9 + [(True, False)]
    assert ja._kappa(pairs) == 0.0


def _judge_client(score=2):
    client = MagicMock()
    text = MagicMock(type="text")
    text.text = json.dumps({"score": score, "rationale": "r"})
    client.messages.create.return_value.content = [text]
    return client


FINDING = {"id": "7", "app": "Yuka", "need": "n", "description": "d", "batch_size": 3,
           "quotes": [{"text": "q", "result": "credited"}],
           "reviews": [{"n": 1, "stars": 1, "title": "t", "body": "q"}]}


def test_judge_missing_caches_and_never_pays_twice(tmp_path):
    cache_path = tmp_path / "cache.json"
    cache, client = {}, _judge_client()
    ja.judge_missing(client, [FINDING], cache, cache_path, workers=1)
    ja.judge_missing(client, [FINDING], cache, cache_path, workers=1)
    assert client.messages.create.call_count == 1
    saved = json.loads(cache_path.read_text())
    assert saved[ja.cache_key(FINDING)]["judgment"]["score"] == 2


def test_cache_key_changes_when_the_prompt_changes():
    assert ja.cache_key(FINDING) != ja.cache_key({**FINDING, "description": "edited"})
    assert ja.cache_key(FINDING).startswith("7:")


def test_judge_missing_keeps_going_after_a_failure(tmp_path):
    client = MagicMock()
    client.messages.create.side_effect = RuntimeError("boom")
    failed = ja.judge_missing(client, [FINDING], {}, tmp_path / "c.json", workers=1)
    assert failed == ["7"]


def test_build_report_lists_unjudged_unjudgeable_and_disagreements():
    other = {**FINDING, "id": "8", "batch_size": 0}
    third = {**FINDING, "id": "9", "description": "x"}
    export_data = {"exported_at": "t", "findings": [FINDING, other, third],
                   "ratings": {"7": {"verdict": "up", "score": None, "note": None},
                               "8": {"verdict": "down", "score": None, "note": None},
                               "9": {"verdict": "down", "score": None, "note": None}}}
    cache = {ja.cache_key(FINDING): {"judgment": {"score": 1, "rationale": "fixable"}}}
    report = ja.build_report(export_data, cache)
    assert report["unjudgeable"] == ["8"]
    assert report["not_yet_judged"] == ["9"]
    assert report["agreement"]["n"] == 1
    assert report["disagreements"][0]["id"] == "7"
