"""Export the user's dashboard 👍/👎 ratings (Phase 7) to evals/labels/dashboard_ratings.json.

Each rated finding is written in the same shape as the Phase 4 rating set
(evals/rating_set.py), so the Eval 4 judge can score it as-is: the finding,
its evidence quotes with their Eval 1 result, and the full text of the reviews
it cites. The dashboard never shows a judge score, so every rating is blind.

Cited reviews come from the finding's stored review_indices. Findings saved
before that column existed fall back to the reviews its quotes appear in.

Usage: python -m evals.export_dashboard_ratings [--db ideas.db]
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from backend.storage import DB_PATH, get_connection, get_rated_findings, reviews_for_analysis
from evals.graders import _fragments, _appears_in, _normalize, quote_accuracy

EVALS_DIR = Path(__file__).parent
OUT_PATH = EVALS_DIR / "labels" / "dashboard_ratings.json"


def _cited_indices(finding: dict, quotes: list[str], batch: list[dict]) -> tuple[list[int], str]:
    stored = json.loads(finding.get("review_indices") or "null")
    if isinstance(stored, list):
        return sorted({i for i in stored if isinstance(i, int) and 1 <= i <= len(batch)}), "review_indices"
    texts = [_normalize(f"{r.get('title') or ''} {r['body']}") for r in batch]
    frags = [f for f in (_fragments(q) for q in quotes) if f]
    return [n for n, t in enumerate(texts, 1) if any(_appears_in(f, t) for f in frags)], "quote_match"


def to_judge_finding(conn, finding: dict, loop_names: dict) -> dict:
    """One DB finding in the rating-set shape evals/judge.py expects."""
    quotes = json.loads(finding["evidence_quotes"] or "[]")
    batch = [dict(r) for r in reviews_for_analysis(conn, finding["run_id"], finding["app_id"])]
    cited, cited_by = _cited_indices(finding, quotes, batch)
    graded = quote_accuracy(batch, {"unmet_needs": [{"evidence_quotes": quotes, "review_indices": cited}]})
    return {
        "id": str(finding["id"]),
        "loop": loop_names.get(finding["loop_id"]),
        "app": finding["app_name"],
        "run_id": finding["run_id"],
        "need": finding["need"],
        "description": finding["description"],
        "frequency": finding["frequency"],
        "batch_size": len(batch),
        "cited_by": cited_by,
        "quotes": [{"text": q["quote"], "result": q["result"]} for q in graded["quotes"]],
        "reviews": [{"n": n, "stars": batch[n - 1].get("star_rating"),
                     "title": batch[n - 1].get("title") or "", "body": batch[n - 1]["body"]} for n in cited],
    }


def export(db_path: Path) -> dict:
    rated = get_rated_findings(db_path)
    with get_connection(db_path) as conn:
        loop_names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM loops")}
        findings = [to_judge_finding(conn, f, loop_names) for f in rated]
    return {
        "exported_at": datetime.now(tz=timezone.utc).isoformat(),
        "db": str(db_path),
        "blind": True,  # the dashboard never shows a judge score
        "ratings": {str(f["id"]): f["rating"] for f in rated},
        "findings": findings,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args()
    data = export(args.db)
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    verdicts = [r["verdict"] for r in data["ratings"].values()]
    print(f"{len(verdicts)} ratings ({verdicts.count('up')} up, {verdicts.count('down')} down) → {args.out}")
