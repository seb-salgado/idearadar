"""How well the Eval 4 judge agrees with the user's blind dashboard ratings (Phase 7).

Reads evals/labels/dashboard_ratings.json (run `python -m evals.export_dashboard_ratings`
first), judges every rated finding the judge hasn't scored yet, and reports agreement.

Judge results are cached in evals/labels/dashboard_judge_cache.json, keyed by
finding id + a hash of the exact judge prompt and model. A finding is judged
once and never paid for again, unless the rubric, the prompt, the model or the
finding itself changes (then the hash changes and it's judged fresh).

👍 on the user's side ↔ judge score ≥ 3, per backend/prompts/opportunity_rubric.md.

Usage: python -m evals.judge_agreement [--dry-run] [--workers 6]
"""
import argparse
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from evals import judge
from evals.export_dashboard_ratings import OUT_PATH as RATINGS_PATH

EVALS_DIR = Path(__file__).parent
CACHE_PATH = EVALS_DIR / "labels" / "dashboard_judge_cache.json"
REPORT_PATH = EVALS_DIR / "runs" / "dashboard" / "judge_agreement.json"


def prompt_hash(finding: dict) -> str:
    return hashlib.sha256(f"{judge.MODEL}\n{judge.build_prompt(finding)}".encode()).hexdigest()[:16]


def cache_key(finding: dict) -> str:
    return f"{finding['id']}:{prompt_hash(finding)}"


def load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def judge_missing(client, findings: list, cache: dict, cache_path: Path, workers: int = 6) -> list:
    """Judge findings not in the cache. Saves the cache after every result, so a
    crash halfway still keeps what was paid for. Returns ids that failed."""
    todo = [f for f in findings if cache_key(f) not in cache]
    failed = []
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(judge.judge_finding, client, f): f for f in todo}
        for fut in as_completed(futures):
            f = futures[fut]
            try:
                judgment = fut.result()
            except Exception as e:  # one bad reply shouldn't lose the rest
                print(f"  judge failed on {f['id']} ({f['app']}): {e}")
                failed.append(f["id"])
                continue
            cache[cache_key(f)] = {"model": judge.MODEL, "judged_at": datetime.now(tz=timezone.utc).isoformat(),
                                   "judgment": judgment}
            cache_path.parent.mkdir(exist_ok=True)
            cache_path.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
    return failed


def _pct(k: int, n: int) -> Optional[float]:
    return round(100 * k / n, 1) if n else None


def _kappa(pairs: list) -> Optional[float]:
    """Cohen's kappa: agreement corrected for what two raters would hit by chance.
    Matters here because most findings are 👎, so "always 👎" already scores high."""
    n = len(pairs)
    if not n:
        return None
    observed = sum(a == b for a, b in pairs) / n
    labels = {x for p in pairs for x in p}
    expected = sum((sum(a == l for a, _ in pairs) / n) * (sum(b == l for _, b in pairs) / n) for l in labels)
    return round((observed - expected) / (1 - expected), 3) if expected < 1 else None


def agreement(ratings: dict, judge_scores: dict) -> dict:
    """ratings: {id: {verdict, score?}}. judge_scores: {id: 0–4}."""
    ids = [i for i in ratings if i in judge_scores]
    thumbs = [(ratings[i]["verdict"] == "up", judge_scores[i] >= 3) for i in ids]
    confusion = {f"user_{s}": {f"judge_{j}": sum((a, b) == (s == "up", j == "up") for a, b in thumbs)
                              for j in ("up", "down")} for s in ("up", "down")}
    scored = [(ratings[i]["score"], judge_scores[i]) for i in ids if ratings[i].get("score") is not None]
    return {
        "n": len(ids),
        "thumbs": {
            "agree_pct": _pct(sum(a == b for a, b in thumbs), len(thumbs)),
            "kappa": _kappa(thumbs),
            "confusion": confusion,
        },
        "score": {
            "n": len(scored),
            "exact_pct": _pct(sum(a == b for a, b in scored), len(scored)),
            "within_1_pct": _pct(sum(abs(a - b) <= 1 for a, b in scored), len(scored)),
            "confusion": {str(s): {str(j): sum(p == (s, j) for p in scored) for j in range(5)} for s in range(5)},
        },
    }


def build_report(export: dict, cache: dict) -> dict:
    by_id = {f["id"]: f for f in export["findings"]}
    unjudgeable = [i for i, f in by_id.items() if f["batch_size"] == 0]
    judged = {i: cache[cache_key(f)]["judgment"] for i, f in by_id.items() if cache_key(f) in cache}
    ratings = export["ratings"]
    report = {
        "exported_at": export["exported_at"],
        "judge_model": judge.MODEL,
        "rated": len(ratings),
        "unjudgeable": unjudgeable,
        "not_yet_judged": [i for i in ratings if i not in judged and i not in unjudgeable],
        "agreement": agreement(ratings, {i: j["score"] for i, j in judged.items()}),
        "disagreements": [
            {"id": i, "app": by_id[i]["app"], "need": by_id[i]["need"],
             "user": ratings[i]["verdict"], "user_score": ratings[i].get("score"), "user_note": ratings[i].get("note"),
             "judge_score": j["score"], "judge_rationale": j.get("rationale")}
            for i, j in judged.items()
            if (ratings[i]["verdict"] == "up") != (j["score"] >= 3)
            or (ratings[i].get("score") is not None and ratings[i]["score"] != j["score"])
        ],
    }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ratings", type=Path, default=RATINGS_PATH)
    parser.add_argument("--dry-run", action="store_true", help="show how many findings would be judged, call nothing")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if not args.ratings.exists():
        raise SystemExit(f"{args.ratings} not found. Run `python -m evals.export_dashboard_ratings` first.")
    export = json.loads(args.ratings.read_text())
    cache = load_json(CACHE_PATH, {})
    judgeable = [f for f in export["findings"] if f["batch_size"] > 0]
    todo = [f for f in judgeable if cache_key(f) not in cache]
    print(f"{len(export['ratings'])} rated, {len(judgeable)} judgeable, {len(todo)} need the judge "
          f"({judge.MODEL}), {len(judgeable) - len(todo)} cached")
    if args.dry_run:
        raise SystemExit(0)
    if todo:
        load_dotenv()
        from backend.analyzer import create_client
        judge_missing(create_client(os.environ["ANTHROPIC_API_KEY"]), todo, cache, CACHE_PATH, args.workers)
    report = build_report(export, cache)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(json.dumps(report["agreement"], indent=1))
    print(f"→ {REPORT_PATH}")
