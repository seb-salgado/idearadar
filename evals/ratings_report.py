"""Summarize the user's opportunity ratings of a rating set into the Phase 4 baseline.

Ratings are exported from the Opportunity Rater page's `ratings` collection to
evals/labels/phase4_ratings_<label>_r<repeat>.json as {finding_id: {score, note, ...}}.

Usage: python -m evals.ratings_report --label fix-max-tokens [--repeat 1]
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Optional

EVALS_DIR = Path(__file__).parent


def _stats(scores: list) -> dict:
    n = len(scores)
    return {
        "rated": n,
        "distribution": {str(s): scores.count(s) for s in range(5)},
        "thumbs_up_pct": round(100 * sum(s >= 3 for s in scores) / n, 1) if n else 0.0,
        "mean_score": round(sum(scores) / n, 2) if n else None,
    }


def _mean(values: list) -> Optional[float]:
    return round(sum(values) / len(values), 2) if values else None


def judge_agreement(ratings: dict, judge_scores: dict) -> dict:
    """How often the judge matches the user. Ratings made after they peeked at the judge
    score are reported apart, since the judge may have swayed them."""
    def stats(ids):
        pairs = [(ratings[i]["score"], judge_scores[i]) for i in ids]
        n = len(pairs)
        return {
            "n": n,
            "exact_pct": round(100 * sum(a == b for a, b in pairs) / n, 1) if n else None,
            "within_1_pct": round(100 * sum(abs(a - b) <= 1 for a, b in pairs) / n, 1) if n else None,
            "thumbs_agree_pct": round(100 * sum((a >= 3) == (b >= 3) for a, b in pairs) / n, 1) if n else None,
        }
    ids = [i for i in ratings if i in judge_scores]
    return {"blind": stats([i for i in ids if not ratings[i].get("saw_claude")]),
            "peeked": stats([i for i in ids if ratings[i].get("saw_claude")])}


def summarize(findings: list, ratings: dict, business_potential: dict) -> dict:
    """business_potential maps finding id -> the analyzer's 1–5 score, for comparison."""
    rated = [f for f in findings if f["id"] in ratings]
    score = {f["id"]: ratings[f["id"]]["score"] for f in rated}

    by_split, by_loop, bp_by_score = defaultdict(list), defaultdict(list), defaultdict(list)
    for f in rated:
        by_split[f["split"]].append(score[f["id"]])
        by_loop[f["loop"]].append(score[f["id"]])
        if f["id"] in business_potential:
            bp_by_score[str(score[f["id"]])].append(business_potential[f["id"]])

    bad_quotes = [score[f["id"]] for f in rated if any(q["result"] != "credited" for q in f["quotes"])]
    return {
        "overall": _stats(list(score.values())),
        "unrated": [f["id"] for f in findings if f["id"] not in ratings],
        "by_split": {k: _stats(v) for k, v in sorted(by_split.items())},
        "by_loop": {k: _stats(v) for k, v in sorted(by_loop.items())},
        "business_potential_by_score": {k: _mean(v) for k, v in sorted(bp_by_score.items())},
        "with_bad_quotes": _stats(bad_quotes),
    }


def load_business_potential(run_dir: Path, repeat: int) -> dict:
    """Finding ids are <batch_id>__n<k>, k counting unmet_needs from 1 (see rating_set.py)."""
    bp = {}
    for path in Path(run_dir, "outputs").glob(f"*__r{repeat}.json"):
        record = json.loads(path.read_text())
        for k, need in enumerate((record.get("result") or {}).get("unmet_needs", []), 1):
            if isinstance(need.get("business_potential"), (int, float)):
                bp[f"{record['batch_id']}__n{k}"] = need["business_potential"]
    return bp


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    labels = EVALS_DIR / "labels"
    findings = json.loads((labels / f"phase4_findings_{args.label}_r{args.repeat}.json").read_text())["findings"]
    ratings = json.loads((labels / f"phase4_ratings_{args.label}_r{args.repeat}.json").read_text())
    bp = load_business_potential(EVALS_DIR / "runs" / args.label, args.repeat)
    report = summarize(findings, ratings, bp)
    judge_path = labels / f"phase4_judge_{args.label}_r{args.repeat}.json"
    if judge_path.exists():
        judged = json.loads(judge_path.read_text())["judgments"]
        report["judge_agreement"] = judge_agreement(ratings, {k: v["score"] for k, v in judged.items()})
    out = EVALS_DIR / "runs" / args.label / f"opportunity_baseline_r{args.repeat}.json"
    out.write_text(json.dumps(report, indent=1))
    print(json.dumps(report["overall"], indent=1))
    print(f"→ {out}")
