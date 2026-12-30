import json
from types import SimpleNamespace

import pytest

from backend import analyzer
from evals import compare, fingerprint, harness, judge, rating_set, scorecard

REVIEW = "I coach three kids and there is no way to track multiple athletes at once in this app"


# ---------- scorecard assembly ----------

def finding(fid, split="dev", repeat=1):
    return {"id": fid, "split": split, "repeat": repeat}


def test_judge_metrics_counts_scores_thumbs_gate_and_pending():
    findings = [finding(f"f{i}") for i in range(5)]
    judgments = {
        (1, "f0"): {"score": 0, "gate": {"pass": False}},
        (1, "f1"): {"score": 1, "gate": {"pass": True}},
        (1, "f2"): {"score": 3, "gate": {"pass": True}},
        (1, "f3"): {"score": 4, "gate": {"pass": True}},
    }
    m = scorecard.judge_metrics(findings, judgments)
    assert m["eval4_judged"] == 4 and m["eval4_pending"] == 1
    assert m["eval4_distribution"] == {"0": 1, "1": 1, "2": 0, "3": 1, "4": 1}
    assert m["eval4_mean_score"] == 2.0
    assert m["eval4_thumbs_up_pct"] == 50.0
    assert m["eval4_gate_fail_pct"] == 25.0


def test_judge_metrics_with_nothing_judged_is_none_not_zero():
    m = scorecard.judge_metrics([finding("f0")], {})
    assert m["eval4_mean_score"] is None and m["eval4_thumbs_up_pct"] is None and m["eval4_pending"] == 1


def test_judgments_are_keyed_by_repeat_so_same_ids_dont_collide():
    findings = [finding("b__n1", repeat=1), finding("b__n1", repeat=2)]
    judgments = {(1, "b__n1"): {"score": 0, "gate": {"pass": False}}, (2, "b__n1"): {"score": 4, "gate": {"pass": True}}}
    assert scorecard.judge_metrics(findings, judgments)["eval4_distribution"] == {"0": 1, "1": 0, "2": 0, "3": 0, "4": 1}


def batch_grade(split, runs=3, findings=12, truncated=0):
    return {"split": split, "reviews": 10, "quotes_total": 10, "quotes_credited": 9, "quotes_misattributed": 0,
            "quotes_not_found": 1, "bad_quotes": [], "stability": {"score": 0.8, "need_counts": [4, 4, 4]},
            "empty_outputs": 0, "truncated": truncated, "errors": 0, "findings": findings, "runs": runs}


def test_split_metrics_filters_by_split_and_all_covers_everything():
    per_batch = {"a": batch_grade("dev", truncated=1), "b": batch_grade("holdout")}
    findings = [finding("a__n1", "dev"), finding("b__n1", "holdout")]
    judgments = {(1, "a__n1"): {"score": 3, "gate": {"pass": True}}, (1, "b__n1"): {"score": 0, "gate": {"pass": False}}}
    dev = scorecard.split_metrics(per_batch, findings, judgments, "dev")
    everything = scorecard.split_metrics(per_batch, findings, judgments, "all")
    assert dev["batches"] == 1 and dev["truncated_outputs"] == 1 and dev["eval4_thumbs_up_pct"] == 100.0
    assert dev["findings_per_run"] == 4.0
    assert everything["batches"] == 2 and everything["eval4_judged"] == 2 and everything["eval4_thumbs_up_pct"] == 50.0


def test_cost_uses_list_prices_and_unknown_model_is_none():
    assert scorecard.cost_usd("claude-sonnet-4-6", 1_000_000, 100_000) == 4.5
    assert scorecard.cost_usd("claude-opus-5-5", 1_000_000, 1_000_000) == 24.0
    assert scorecard.cost_usd("some-future-model", 10, 10) is None


def test_parse_git_splits_dirty_flag():
    assert scorecard.parse_git("abc123-dirty") == {"sha": "abc123", "dirty": True}
    assert scorecard.parse_git("abc123") == {"sha": "abc123", "dirty": False}


# ---------- fingerprints ----------

def test_analyzer_fingerprint_is_stable_and_changes_with_the_output_schema(monkeypatch):
    first = fingerprint.analyzer_fingerprint()
    assert first == fingerprint.analyzer_fingerprint()
    monkeypatch.setattr(analyzer, "OUTPUT_SCHEMA", {"type": "object"})
    assert fingerprint.analyzer_fingerprint() != first


def test_judge_fingerprint_changes_with_the_rubric(monkeypatch):
    first = fingerprint.judge_fingerprint()
    monkeypatch.setattr(judge, "RUBRIC", "a different rubric")
    assert fingerprint.judge_fingerprint() != first


# ---------- the harness end to end, with a fake Claude ----------

class FakeClient:
    """Answers analyzer calls with one need and judge calls with a score."""

    def __init__(self, judge_score=3):
        self.messages = self
        self.calls = {"analyzer": 0, "judge": 0}
        self.judge_score = judge_score

    def create(self, **kwargs):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100)
        if kwargs["model"] == judge.MODEL:
            self.calls["judge"] += 1
            reply = {"gate": {"pass": self.judge_score > 0}, "score": self.judge_score}
            blocks = [SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=json.dumps(reply))]
            return SimpleNamespace(content=blocks, stop_reason="end_turn", usage=usage)
        self.calls["analyzer"] += 1
        reply = {"unmet_needs": [{"need": "track many athletes", "description": "d",
                                  "evidence_quotes": ["no way to track multiple athletes"], "review_indices": [1],
                                  "business_potential": 3}]}
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(reply))],
                               stop_reason="end_turn", usage=usage)


@pytest.fixture
def evals_dir(tmp_path, monkeypatch):
    ds = tmp_path / "datasets" / "v1"
    (ds / "batches").mkdir(parents=True)
    entries = []
    for bid, split in (("dev-app", "dev"), ("held-app", "holdout")):
        batch = {"id": bid, "split": split, "app_name": bid, "category": "c", "loop_name": "L",
                 "reviews": [{"title": "t", "body": REVIEW, "star_rating": 2}]}
        (ds / "batches" / f"{bid}.json").write_text(json.dumps(batch))
        entries.append({"id": bid, "file": f"batches/{bid}.json", "split": split})
    (ds / "manifest.json").write_text(json.dumps({"frozen_at": "then", "batches": entries}))
    (tmp_path / "runs").mkdir()
    (tmp_path / "labels").mkdir()
    for mod in (harness, rating_set):
        monkeypatch.setattr(mod, "EVALS_DIR", tmp_path)
    monkeypatch.setattr("evals.score.EVALS_DIR", tmp_path)
    monkeypatch.setattr(harness, "all_static_evals", lambda: {})
    monkeypatch.setattr(harness, "harness_git", lambda: {"sha": "test", "dirty": False})
    return tmp_path


def test_harness_runs_dev_only_by_default_and_writes_scorecard(evals_dir):
    client = FakeClient()
    sc = harness.run_harness("t1", repeats=2, client=client, runs_dir=evals_dir / "runs")

    assert client.calls == {"analyzer": 2, "judge": 1}  # dev batch ×2 repeats; judge r1 only
    assert list(sc["splits"]) == ["dev"] and sc["holdout_included"] is False
    dev = sc["splits"]["dev"]
    assert dev["eval1_quotes_credited_pct"] == 100.0 and dev["eval2_stability"] == 1.0
    assert dev["eval4_distribution"]["3"] == 1 and dev["eval4_thumbs_up_pct"] == 100.0
    assert sc["run"]["analyzer_fingerprint"]["value"] == fingerprint.analyzer_fingerprint()
    assert sc["judge"]["fingerprint"] == fingerprint.judge_fingerprint()
    assert sc["cost"]["analyzer"]["usd"] == scorecard.cost_usd("claude-sonnet-4-6", 2000, 200)
    assert sc["cost"]["judge"]["usd"] == scorecard.cost_usd(judge.MODEL, 1000, 100)
    assert json.loads((evals_dir / "runs" / "t1" / "scorecard.json").read_text())["label"] == "t1"
    assert not list((evals_dir / "runs" / "t1" / "outputs").glob("held-app*"))


def test_rescoring_a_run_reuses_saved_judge_scores(evals_dir):
    harness.run_harness("t2", repeats=1, client=FakeClient(), runs_dir=evals_dir / "runs")
    again = FakeClient()
    sc = harness.run_harness("t2", skip_run=True, client=again, runs_dir=evals_dir / "runs")
    assert again.calls == {"analyzer": 0, "judge": 0}
    assert sc["splits"]["dev"]["eval4_judged"] == 1


def test_judge_all_repeats_judges_each_repeat(evals_dir):
    client = FakeClient()
    sc = harness.run_harness("t3", repeats=2, judge_all_repeats=True, client=client, runs_dir=evals_dir / "runs")
    assert client.calls["judge"] == 2 and sc["judge"]["repeats_judged"] == [1, 2]


def test_split_all_includes_holdout(evals_dir):
    sc = harness.run_harness("t4", split="all", repeats=1, client=FakeClient(), runs_dir=evals_dir / "runs")
    assert list(sc["splits"]) == ["dev", "holdout", "all"] and sc["holdout_included"] is True
    assert sc["splits"]["all"]["batches"] == 2


def test_skip_judge_leaves_findings_pending(evals_dir):
    client = FakeClient()
    sc = harness.run_harness("t5", repeats=1, skip_judge=True, client=client, runs_dir=evals_dir / "runs")
    assert client.calls["judge"] == 0
    assert sc["splits"]["dev"]["eval4_pending"] == 1 and sc["cost"]["judge"]["usd"] == 0.0


def test_judge_cache_from_another_judge_prompt_is_rescored():
    stale = {"model": judge.MODEL, "fingerprint": "old", "judgments": {"x": {"score": 4}}, "usage": None}
    client = FakeClient(judge_score=1)
    f = {"id": "x", "app": "A", "need": "n", "description": "d", "quotes": [], "reviews": []}
    cache = harness.judge_missing(client, [f], stale, fingerprint="new", workers=1)
    assert cache["fingerprint"] == "new" and cache["judgments"]["x"]["score"] == 1
    assert cache["usage"] == {"input_tokens": 1000, "output_tokens": 100}


def test_legacy_phase4_judge_file_is_adopted(tmp_path):
    (tmp_path / "labels").mkdir()
    (tmp_path / "run").mkdir()
    (tmp_path / "labels" / "phase4_judge_old_r1.json").write_text(
        json.dumps({"model": "m", "judgments": {"x": {"score": 2}}}))
    cache = harness.load_judge_cache(tmp_path / "run", "old", 1, labels_dir=tmp_path / "labels")
    assert cache["judgments"] == {"x": {"score": 2}} and cache["usage"] is None
    assert cache["fingerprint"] is None  # not in git, so we can't vouch for which judge made it
    assert (tmp_path / "run" / "judge_r1.json").exists()


# ---------- static evals (Eval 3) ----------

SPEC = {"name": "Prefilter", "labels_glob": "labels/prefilter_user_v*.json", "result": "runs/prefilter/report_v1.json",
        "produce_with": "python -m evals.prefilter_report"}


def test_static_eval_is_pending_without_labels(tmp_path):
    assert harness.load_static_eval(SPEC, tmp_path)["status"] == "pending"


def test_static_eval_asks_for_a_run_when_labels_exist_but_no_result(tmp_path):
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "prefilter_user_v1.json").write_text("{}")
    assert harness.load_static_eval(SPEC, tmp_path)["status"] == "not run"


def test_static_eval_includes_result(tmp_path):
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "prefilter_user_v1.json").write_text("{}")
    (tmp_path / "runs" / "prefilter").mkdir(parents=True)
    (tmp_path / "runs" / "prefilter" / "report_v1.json").write_text(json.dumps({"wrongly_dropped_pct": 12.0}))
    e = harness.load_static_eval(SPEC, tmp_path)
    assert e["status"] == "ok" and e["result"] == {"wrongly_dropped_pct": 12.0}


# ---------- compare ----------

def make_scorecard(label, credited=90.0, stability=0.8, truncated=0, runs=42, thumbs=3.0, judge_fp="j1",
                   prompt_fp="p1", repeats=3, judged=10, splits=("dev",)):
    split = {"eval1_quotes_credited_pct": credited, "eval1_quotes_not_found_pct": 100 - credited,
             "eval1_quotes_misattributed_pct": 0.0, "eval2_stability": stability, "truncated_outputs": truncated,
             "error_outputs": 0, "empty_outputs": 0, "total_runs": runs, "findings_per_run": 4.0,
             "eval4_mean_score": 0.6, "eval4_thumbs_up_pct": thumbs, "eval4_gate_fail_pct": 60.0,
             "eval4_pending": 0, "eval4_judged": judged, "eval4_distribution": {"0": 6, "1": 2, "2": 1, "3": 1, "4": 0}}
    return {"schema_version": 2, "label": label,
            "run": {"dataset": "v1", "analyzer_model": "claude-sonnet-4-6", "repeats": repeats,
                    "git": {"sha": "abc", "dirty": False}, "analyzer_fingerprint": {"value": prompt_fp}},
            "judge": {"model": judge.MODEL, "fingerprint": judge_fp, "repeats_judged": [1]},
            "splits": {s: dict(split) for s in splits}, "cost": {"total_usd": 5.0}}


def rows_by_metric(result, split="dev"):
    return {r["metric"].rstrip(" *"): r for r in result["splits"][split]}


@pytest.mark.parametrize("a,b,direction,tol,expected", [
    (90, 93, "up", 0.5, "better"), (90, 87, "up", 0.5, "worse"), (90, 90.3, "up", 0.5, "same"),
    (8, 2, "down", 0, "better"), (2, 8, "down", 0, "worse"), (None, 3, "up", 0, "n/a"), (1, 2, "info", 0, ""),
])
def test_verdict(a, b, direction, tol, expected):
    assert compare.verdict(a, b, direction, tol) == expected


def test_compare_gives_a_verdict_per_metric():
    result = compare.compare(make_scorecard("a"), make_scorecard("b", credited=95.0, stability=0.7, thumbs=10.0,
                                                                  prompt_fp="p2"))
    rows = rows_by_metric(result)
    assert rows["quotes credited %"]["verdict"] == "better"
    assert rows["quotes not found %"]["verdict"] == "better"
    assert rows["stability (0-1)"]["verdict"] == "worse"
    assert rows["👍 rate % (score 3+)"]["verdict"] == "better"
    assert rows["judge mean score (0-4)"]["verdict"] == "same"
    assert result["warnings"] == []


def test_compare_shows_absolute_counts_of_good_findings():
    rows = rows_by_metric(compare.compare(make_scorecard("a"), make_scorecard("b", prompt_fp="p2")))
    assert rows["findings judged 2+ (count)"]["b"] == "2"
    assert rows["findings judged 3+ (count)"]["b"] == "1"


def test_compare_counts_chosen_none_outputs_and_tolerates_old_scorecards():
    b = make_scorecard("b", prompt_fp="p2")
    b["splits"]["dev"]["no_findings_outputs"] = 6
    rows = rows_by_metric(compare.compare(make_scorecard("a"), b))  # a has no such key (older scorecard)
    assert rows["chose-no-findings outputs"]["a"] == "0/42"
    assert rows["chose-no-findings outputs"]["b"] == "6/42"


def test_compare_uses_rates_when_run_counts_differ():
    a = make_scorecard("a", truncated=3, runs=42, repeats=3)
    b = make_scorecard("b", truncated=1, runs=14, repeats=1)  # same 7% rate
    assert rows_by_metric(compare.compare(a, b))["truncated outputs"]["verdict"] == "same"
    assert any("Different repeats" in w for w in compare.warnings(a, b))


def test_compare_warns_and_stars_judge_metrics_when_judges_differ():
    result = compare.compare(make_scorecard("a", judge_fp="j1"), make_scorecard("b", judge_fp="j2"))
    assert any("Judge differs" in w for w in result["warnings"])
    starred = [r["metric"] for r in result["splits"]["dev"] if r["metric"].endswith("*")]
    assert "👍 rate % (score 3+) *" in starred and not any("quotes" in m for m in starred)


def test_compare_warns_when_judge_fingerprint_is_unknown():
    assert any("Judge differs" in w for w in compare.warnings(make_scorecard("a", judge_fp=None),
                                                              make_scorecard("b", judge_fp=None)))


def test_compare_no_judge_warning_when_one_side_was_never_judged():
    assert not any("Judge" in w for w in compare.warnings(make_scorecard("a", judge_fp=None, judged=0),
                                                          make_scorecard("b")))


def test_compare_flags_same_prompt_as_noise():
    assert any("run-to-run noise" in w for w in compare.warnings(make_scorecard("a"), make_scorecard("b")))


def test_compare_shows_dev_only_unless_asked():
    a, b = make_scorecard("a", splits=("dev", "holdout")), make_scorecard("b", splits=("dev", "holdout"))
    assert list(compare.compare(a, b)["splits"]) == ["dev"]
    assert list(compare.compare(a, b, ("dev", "holdout"))["splits"]) == ["dev", "holdout"]
    assert "quotes credited %" in compare.render(a, b)


def test_score_py_does_not_overwrite_a_harness_scorecard(evals_dir):
    harness.run_harness("t6", repeats=1, skip_judge=True, client=FakeClient(), runs_dir=evals_dir / "runs")
    from evals.score import score_run
    score_run(evals_dir / "runs" / "t6")
    assert json.loads((evals_dir / "runs" / "t6" / "scorecard.json").read_text())["schema_version"] == 2
