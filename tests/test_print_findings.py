import json

from evals.print_findings import analyzer_view, grouping_view


def write_run(tmp_path):
    ds = tmp_path / "ds"
    (ds / "batches").mkdir(parents=True)
    batch = {"id": "calorie__bitepal", "split": "dev", "loop_name": "Calorie tracker apps", "app_name": "BitePal",
             "app_id": "1", "category": "calorie tracking",
             "reviews": [{"source_id": "s1", "title": "t", "body": "the raccoon judged me", "star_rating": 2}]}
    (ds / "batches" / "calorie__bitepal.json").write_text(json.dumps(batch))
    (ds / "manifest.json").write_text(json.dumps(
        {"batches": [{"id": "calorie__bitepal", "file": "batches/calorie__bitepal.json", "split": "dev"}]}))
    run = tmp_path / "run"
    (run / "outputs").mkdir(parents=True)
    need = {"user": "people who feel judged", "need": "people who feel judged about their weight",
            "description": "d", "evidence_quotes": ["the raccoon judged me"], "review_indices": [1],
            "opportunity_score": 2}
    (run / "outputs" / "calorie__bitepal__r1.json").write_text(json.dumps(
        {"batch_id": "calorie__bitepal", "repeat": 1, "result": {"unmet_needs": [need]}}))
    return ds, run


def test_analyzer_view_lists_each_finding_with_a_gradable_id(tmp_path):
    ds, run = write_run(tmp_path)
    text = analyzer_view(run, ds)
    assert "## Calorie tracker apps" in text
    assert "`calorie__bitepal#1`" in text
    assert "people who feel judged about their weight" in text
    assert "1 review ·" in text


def test_grouping_view_lists_opportunities_by_score(tmp_path):
    grouping = {"states": {"Calorie tracker apps": {
        "rows": [{"key": "r1", "app_name": "BitePal", "name": "judged", "score": 2, "review_ids": ["s1"]},
                 {"key": "r2", "app_name": "MyFitnessPal", "name": "judged too", "score": 3,
                  "review_ids": ["s2", "s3"]}],
        "opportunities": [{"key": "o1", "name": "people who feel judged", "display_score": 5,
                           "row_keys": ["r1", "r2"]}]}}}
    text = grouping_view(grouping)
    assert "`Calorie tracker apps/o1`" in text
    assert "★5 · 2 apps · 3 reviews" in text
    assert "BitePal (r1, score 2, 1 review): judged" in text


def rewrite_output(run, **changes):
    path = run / "outputs" / "calorie__bitepal__r1.json"
    record = json.loads(path.read_text())
    record.update(changes)
    path.write_text(json.dumps(record))


def test_analyzer_view_flags_a_batch_whose_output_errored(tmp_path):
    ds, run = write_run(tmp_path)
    rewrite_output(run, result={"unmet_needs": []}, error="boom")
    assert "NO RESULT: boom" in analyzer_view(run, ds)


def test_analyzer_view_flags_a_batch_cut_off_at_max_tokens(tmp_path):
    ds, run = write_run(tmp_path)
    rewrite_output(run, result={"unmet_needs": []}, stop_reason="max_tokens")
    assert "NO RESULT: cut off at max_tokens" in analyzer_view(run, ds)


def test_analyzer_view_does_not_flag_a_healthy_batch(tmp_path):
    ds, run = write_run(tmp_path)
    text = analyzer_view(run, ds)
    assert "NO RESULT" not in text
    assert "showing repeat" not in text


def test_analyzer_view_prints_every_evidence_quote(tmp_path):
    ds, run = write_run(tmp_path)
    record = json.loads((run / "outputs" / "calorie__bitepal__r1.json").read_text())
    record["result"]["unmet_needs"][0]["evidence_quotes"] = ["quote one", "quote two", "quote three"]
    rewrite_output(run, result=record["result"])
    text = analyzer_view(run, ds)
    assert '"quote one"' in text and '"quote two"' in text and '"quote three"' in text


def test_analyzer_view_says_when_it_is_not_showing_repeat_one(tmp_path):
    ds, run = write_run(tmp_path)
    (run / "outputs" / "calorie__bitepal__r1.json").rename(run / "outputs" / "calorie__bitepal__r2.json")
    rewrite_path = run / "outputs" / "calorie__bitepal__r2.json"
    record = json.loads(rewrite_path.read_text())
    record["repeat"] = 2
    rewrite_path.write_text(json.dumps(record))
    assert "showing repeat 2" in analyzer_view(run, ds)
