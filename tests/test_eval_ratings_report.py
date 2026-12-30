from evals.ratings_report import summarize


def finding(fid, split="dev", loop="L", app="A", quotes=("credited",)):
    return {"id": fid, "split": split, "loop": loop, "app": app,
            "quotes": [{"text": "q", "result": r} for r in quotes]}


def test_distribution_and_thumbs_up_rate():
    findings = [finding("a"), finding("b"), finding("c"), finding("d")]
    ratings = {"a": {"score": 0}, "b": {"score": 3}, "c": {"score": 4}, "d": {"score": 1}}
    out = summarize(findings, ratings, {})
    assert out["overall"]["rated"] == 4
    assert out["overall"]["distribution"] == {"0": 1, "1": 1, "2": 0, "3": 1, "4": 1}
    assert out["overall"]["thumbs_up_pct"] == 50.0
    assert out["overall"]["mean_score"] == 2.0


def test_unrated_findings_are_counted_not_scored():
    findings = [finding("a"), finding("b")]
    out = summarize(findings, {"a": {"score": 2}}, {})
    assert out["overall"]["rated"] == 1
    assert out["unrated"] == ["b"]


def test_splits_and_loops_are_reported_separately():
    findings = [finding("a", split="dev", loop="X"), finding("b", split="holdout", loop="Y")]
    out = summarize(findings, {"a": {"score": 4}, "b": {"score": 0}}, {})
    assert out["by_split"]["dev"]["thumbs_up_pct"] == 100.0
    assert out["by_split"]["holdout"]["thumbs_up_pct"] == 0.0
    assert set(out["by_loop"]) == {"X", "Y"}


def test_business_potential_mean_per_user_score():
    findings = [finding("a"), finding("b"), finding("c")]
    ratings = {"a": {"score": 0}, "b": {"score": 0}, "c": {"score": 3}}
    bp = {"a": 4, "b": 2, "c": 5}
    out = summarize(findings, ratings, bp)
    assert out["business_potential_by_score"] == {"0": 3.0, "3": 5.0}


def test_findings_with_unfound_quotes_are_tracked():
    findings = [finding("a", quotes=("credited", "not_found")), finding("b")]
    out = summarize(findings, {"a": {"score": 0}, "b": {"score": 3}}, {})
    assert out["with_bad_quotes"]["rated"] == 1
    assert out["with_bad_quotes"]["mean_score"] == 0.0


def test_judge_agreement_splits_blind_and_peeked_ratings():
    from evals.ratings_report import judge_agreement
    ratings = {"a": {"score": 3}, "b": {"score": 0}, "c": {"score": 2, "saw_claude": True}}
    out = judge_agreement(ratings, {"a": 3, "b": 1, "c": 2})
    assert out["blind"] == {"n": 2, "exact_pct": 50.0, "within_1_pct": 100.0, "thumbs_agree_pct": 100.0}
    assert out["peeked"]["n"] == 1
