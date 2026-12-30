"""Grade a saved analyzer run with Eval 1 and Eval 2, and write scorecard.json.

The harness (evals.harness) reuses grade_batch and summarize and writes a fuller
scorecard; this script stays as the quick, free, Eval-1-and-2-only view.

Usage: python -m evals.score --label baseline
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Optional

from evals.graders import quote_accuracy, stability

EVALS_DIR = Path(__file__).parent


def _pct(n: int, d: int) -> float:
    return round(100 * n / d, 1) if d else 0.0


def _mean(values: list) -> Optional[float]:
    return round(sum(values) / len(values), 3) if values else None


def load_batches(dataset_dir: Path) -> dict:
    manifest = json.loads((Path(dataset_dir) / "manifest.json").read_text())
    return {b["id"]: json.loads((Path(dataset_dir) / b["file"]).read_text()) for b in manifest["batches"]}


def load_outputs(run_dir: Path) -> dict:
    """batch_id -> list of saved output records (one per repeat), in repeat order."""
    outputs = defaultdict(list)
    for path in sorted((Path(run_dir) / "outputs").glob("*.json")):
        record = json.loads(path.read_text())
        outputs[record["batch_id"]].append(record)
    return dict(outputs)


def _chose_none(record: dict) -> bool:
    """True when the analyzer ran fine and decided nothing qualified: it triaged
    the reviews and rejected every theme. That's an answer, not an empty failure.
    (Prompts before Phase 8 have no triage, so their empty outputs stay failures.)"""
    return not record.get("error") and bool(record["result"].get("triage"))


def grade_batch(batch: dict, records: list) -> dict:
    """Eval 1 and Eval 2 for one batch, across all its repeats."""
    reviews = batch["reviews"]
    quotes = [quote_accuracy(reviews, r["result"]) for r in records]
    return {
        "split": batch["split"],
        "reviews": len(reviews),
        "quotes_total": sum(q["total"] for q in quotes),
        "quotes_credited": sum(q["credited"] for q in quotes),
        "quotes_misattributed": sum(q["misattributed"] for q in quotes),
        "quotes_not_found": sum(q["not_found"] for q in quotes),
        "bad_quotes": [q for qa in quotes for q in qa["quotes"] if q["result"] != "credited"],
        "stability": stability([r["result"] for r in records], n_reviews=len(reviews)),
        "empty_outputs": sum(not r["result"].get("unmet_needs") and not _chose_none(r) for r in records),
        "no_findings_outputs": sum(not r["result"].get("unmet_needs") and _chose_none(r) for r in records),
        "truncated": sum(r["stop_reason"] == "max_tokens" for r in records),
        "errors": sum(bool(r.get("error")) for r in records),
        "findings": sum(len(r["result"].get("unmet_needs", [])) for r in records),
        "runs": len(records),
    }


def summarize(per_batch: dict, split: Optional[str]) -> dict:
    """Roll per-batch grades up into one split's numbers (split=None means every batch)."""
    rows = [b for b in per_batch.values() if split is None or b["split"] == split]
    total = sum(b["quotes_total"] for b in rows)
    scored = [b["stability"]["score"] for b in rows if b["stability"]["score"] is not None]
    return {
        "batches": len(rows),
        "eval1_quotes_credited_pct": _pct(sum(b["quotes_credited"] for b in rows), total),
        "eval1_quotes_misattributed_pct": _pct(sum(b["quotes_misattributed"] for b in rows), total),
        "eval1_quotes_not_found_pct": _pct(sum(b["quotes_not_found"] for b in rows), total),
        "eval2_stability": _mean(scored),
        "eval2_batches_scored": len(scored),
        "empty_outputs": sum(b["empty_outputs"] for b in rows),
        "no_findings_outputs": sum(b.get("no_findings_outputs", 0) for b in rows),
        "truncated_outputs": sum(b["truncated"] for b in rows),
        "error_outputs": sum(b.get("errors", 0) for b in rows),
        "findings_total": sum(b.get("findings", 0) for b in rows),
        "total_runs": sum(b["runs"] for b in rows),
    }


def score_run(run_dir: Path, write: bool = True) -> dict:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text())
    batches = load_batches(EVALS_DIR / "datasets" / meta["dataset"])
    per_batch = {batch_id: grade_batch(batches[batch_id], records)
                 for batch_id, records in load_outputs(run_dir).items()}
    scorecard = {
        "meta": meta,
        "all": summarize(per_batch, None),
        "dev": summarize(per_batch, "dev"),
        "holdout": summarize(per_batch, "holdout"),
        "per_batch": per_batch,
    }
    if write:
        path = run_dir / "scorecard.json"
        if path.exists() and json.loads(path.read_text()).get("schema_version", 1) >= 2:
            print(f"Not overwriting {path}: it's a harness scorecard (python -m evals.harness).")
        else:
            path.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False))
    return scorecard


def _print(scorecard: dict) -> None:
    for name in ("all", "dev", "holdout"):
        s = scorecard[name]
        print(f"{name:8} batches={s['batches']:2}  quotes credited {s['eval1_quotes_credited_pct']:5}%  "
              f"misattributed {s['eval1_quotes_misattributed_pct']:5}%  not found {s['eval1_quotes_not_found_pct']:5}%  "
              f"stability {s['eval2_stability']}  empty {s['empty_outputs']}/{s['total_runs']}  "
              f"truncated {s['truncated_outputs']}/{s['total_runs']}")
    print("\nper batch:")
    for batch_id, b in sorted(scorecard["per_batch"].items(), key=lambda kv: kv[1]["stability"]["score"] or -1):
        print(f"  {str(b['stability']['score']):5}  needs {b['stability']['need_counts']}  "
              f"quotes {b['quotes_credited']}/{b['quotes_total']}  trunc {b['truncated']}  {batch_id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    _print(score_run(EVALS_DIR / "runs" / args.label))
