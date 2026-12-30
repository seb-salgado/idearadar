import json
from datetime import datetime, timedelta

import pytest

from backend.analyzer import build_analyzer_prompt
from evals import triage_score, triage_set
from evals.freeze_dataset import DATASETS_DIR


def batch(app="A", split="dev", n=4):
    return {"id": app, "split": split, "loop_name": "Cat", "app_name": app, "reviews": [{"title": f"t{i}"} for i in range(n)]}


def theme(verdict, *reviews):
    return {"theme": "x", "verdict": verdict, "review_indices": list(reviews)}


KEY = {"1": {"answer": "keep", "why": "forced"}, "2": {"answer": "drop", "why": "bug"},
       "3": {"answer": "either"}, "4": {"answer": "keep", "why": "method"}}


def test_counts_both_kinds_of_mistake_and_skips_either():
    rows = triage_score.grade([batch()], {"A": KEY}, [{"A": [theme("bug", 1), theme("keep", 2, 3)]}])
    s = triage_score.summarize(rows)
    assert s["wrongly_dropped"] == {"wrong": 2, "of": 2, "pct": 100.0}  # 4 is in no theme, which loses it too
    assert s["wrongly_kept"] == {"wrong": 1, "of": 1, "pct": 100.0}
    assert s["wrongly_dropped_by_reason"]["method"]["wrong"] == 1


def test_a_review_in_a_kept_and_a_dropped_theme_is_kept():
    rows = triage_score.grade([batch()], {"A": KEY}, [{"A": [theme("pricing", 1, 4), theme("keep", 1, 4)]}])
    assert triage_score.summarize(rows)["wrongly_dropped"]["wrong"] == 0


def test_keeping_everything_or_nothing_never_passes():
    everything = triage_score.summarize(triage_score.grade([batch()], {"A": KEY}, [{"A": [theme("keep", 1, 2, 3, 4)]}]))
    nothing = triage_score.summarize(triage_score.grade([batch()], {"A": KEY}, [{"A": []}]))
    assert everything["wrongly_kept"]["pct"] == 100 and nothing["wrongly_dropped"]["pct"] == 100


@pytest.mark.parametrize("second, same", [("keep", 1), ("bug", 0)])
def test_same_need_is_compared_across_apps(second, same):
    key = {a: {"1": {"answer": "keep", "why": "forced", "need": "n"}} for a in "AB"}
    rows = triage_score.grade([batch("A"), batch("B")], key, [{"A": [theme("keep", 1)], "B": [theme(second, 1)]}])
    c = triage_score.consistency(rows)
    assert (c["same"], c["of"], c["split"]) == (same, 1, [] if same else ["n"])


def test_a_need_in_one_app_has_nothing_to_compare():
    key = {"A": {"1": {"answer": "keep", "why": "forced", "need": "n"}}}
    assert triage_score.consistency(triage_score.grade([batch()], key, [{"A": []}]))["of"] == 0


def save_run(runs, dataset="triage_v1", error=None):
    (runs / "x" / "outputs").mkdir(parents=True)
    (runs / "x" / "meta.json").write_text(json.dumps({"dataset": dataset}))
    good = {"batch_id": "A", "repeat": 1, "error": None, "result": {"triage": [theme("keep", 1)]}}
    (runs / "x" / "outputs" / "A__r1.json").write_text(json.dumps(good))
    (runs / "x" / "outputs" / "A__r2.json").write_text(json.dumps(
        {**good, "repeat": 2, "error": "cut off", "result": {"unmet_needs": []}}))


def test_failed_replies_are_left_out_not_graded_as_drops(tmp_path):
    save_run(tmp_path)
    runs, failed = triage_score.load_runs("x", DATASETS_DIR / "triage_v1", tmp_path)
    assert failed == 1 and runs == [{"A": [theme("keep", 1)]}]


def test_refuses_a_run_made_on_other_reviews(tmp_path):
    save_run(tmp_path, dataset="v1")
    with pytest.raises(ValueError, match="not triage_v1"):
        triage_score.load_runs("x", DATASETS_DIR / "triage_v1", tmp_path)


def test_the_key_answers_every_picked_review_and_no_other():
    key = json.loads((triage_score.KEYS / "triage_places_v1.json").read_text())
    batches = triage_set.load(DATASETS_DIR / "triage_places_v1")
    assert {b["id"] for b in batches} == set(key)
    for b in batches:
        assert {b["reviews"][int(i) - 1]["source_id"] for i in key[b["id"]]} == set(b["to_label"])
    kept = [a["why"] for answers in key.values() for a in answers.values() if a["answer"] == "keep"]
    assert kept.count("real_world") >= 30


def test_the_practice_set_has_no_decisions_from_the_app(capsys):
    with pytest.raises(SystemExit):
        triage_score.main(["--dataset", "triage_places_v1"])
    assert "name a run" in capsys.readouterr().err


def test_practice_reviews_are_chosen_like_a_run_and_never_refetched(tmp_path, monkeypatch):
    now = datetime.now().astimezone()
    rows = [{"source_id": f"s{i}", "title": "t", "body": "word " * n, "star_rating": 1, "country": "us",
             "post_created_at": (now - timedelta(days=days)).isoformat()}
            for i, (n, days) in enumerate([(30, 1), (30, 2), (5, 3), (30, 400)])]  # the last two: too short, too old
    monkeypatch.setattr(triage_set, "scrape_app", lambda *a, **k: rows)
    made = triage_set.freeze_practice(tmp_path / "x", [("Cat", "1", "App")], sample=1)
    assert (made["total_reviews"], made["to_label"]) == (2, 1)
    assert set(triage_set.load(tmp_path / "x")[0]["reviews"][0]) == set(triage_set.FIELDS)
    with pytest.raises(FileExistsError):
        triage_set.freeze_practice(tmp_path / "x", [])


def test_misses_never_show_the_holdout(tmp_path, monkeypatch, capsys):
    data = tmp_path / "practice"
    data.mkdir()
    made = [batch("tuned"), batch("unseen", split="holdout")]
    for b in made:
        (data / f"{b['id']}.json").write_text(json.dumps(b))
    (data / "manifest.json").write_text(json.dumps({"batches": [{"file": f"{b['id']}.json"} for b in made]}))
    # Both get the same wrong answers.
    (data / "decided_in_the_app.json").write_text(json.dumps({b["id"]: [theme("bug", 1, 2, 3, 4)] for b in made}))
    (tmp_path / "practice.json").write_text(json.dumps({b["id"]: KEY for b in made}))
    monkeypatch.setattr(triage_score, "DATASETS_DIR", tmp_path)
    monkeypatch.setattr(triage_score, "KEYS", tmp_path)
    triage_score.main(["--dataset", "practice", "--misses"])
    shown = capsys.readouterr().out
    assert "in-the-app, holdout" in shown
    misses = [line for line in shown.splitlines() if "should " in line]
    assert misses and not [line for line in misses if "unseen" in line]


def test_the_sheet_to_label_hides_the_decisions():
    b = {**batch(n=2), "to_label": ["s1"]}
    b["reviews"] = [{"source_id": "s1", "title": "One", "body": "a\nb"}, {"source_id": "s2", "title": "Two", "body": "c"}]
    assert triage_set.sheet([b], "cat") == "\n## A\n[1] One | a b"


def test_the_prompt_names_no_held_out_category():
    prompt = build_analyzer_prompt("App", "cat", []).lower()
    assert not [w for w in ("luggage", "suitcase", "budgeting", "itinerary", "trip planning") if w in prompt]


RUN = "2026-10-04T10:00:00+00:00"


@pytest.fixture
def rebuilt(monkeypatch):
    """A run that saved no list of what it read, as in October."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE raw_reviews (id INTEGER PRIMARY KEY, source_id, title, body, star_rating, post_created_at, app_id, run_id)")
    conn.execute("CREATE TABLE run_app_results (run_id, app_id, reviews_passed)")
    conn.execute("INSERT INTO run_app_results VALUES (?, 'a', 2)", (RUN,))
    day = datetime.fromisoformat(RUN)
    for i, run in enumerate((RUN, RUN, "2026-11-01T10:00:00+00:00"), 1):  # the third came later
        conn.execute("INSERT INTO raw_reviews VALUES (?,?,'t',?,2,?,'a',?)",
                     (i, f"s{i}", "word " * 30, (day - timedelta(days=i)).isoformat(), run))
    monkeypatch.setattr(triage_set, "reviews_for_analysis", lambda *a: [])
    monkeypatch.setattr(triage_set, "text_as_read", lambda conn: "title, body")
    return conn


def test_rebuilds_what_an_october_run_read(rebuilt):
    assert [r["source_id"] for r in triage_set.batch_read(rebuilt, RUN, "a", {"s1"})] == ["s1", "s2"]


def test_refuses_a_rebuild_that_does_not_match_the_run(rebuilt):
    assert triage_set.batch_read(rebuilt, RUN, "a", {"s3"}) == []
    rebuilt.execute("UPDATE run_app_results SET reviews_passed = 5")
    assert triage_set.batch_read(rebuilt, RUN, "a", {"s1"}) == []
