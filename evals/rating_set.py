"""Build the set of findings the user rates against the opportunity rubric (Phase 4).

Takes one repeat of a saved analyzer run and attaches, per finding, the full
text of the reviews it cites and each quote's Eval 1 result.

Usage: python -m evals.rating_set --label fix-max-tokens [--repeat 1]
"""
import argparse
import json
from pathlib import Path

from evals.graders import quote_accuracy

EVALS_DIR = Path(__file__).parent


def build_rating_set(run_dir: Path, repeat: int = 1) -> dict:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text())
    dataset_dir = EVALS_DIR / "datasets" / meta["dataset"]
    manifest = json.loads((dataset_dir / "manifest.json").read_text())

    findings = []
    for entry in manifest["batches"]:
        output_path = run_dir / "outputs" / f"{entry['id']}__r{repeat}.json"
        if not output_path.exists():
            continue  # batch wasn't run (e.g. a dev-only run skips holdout)
        batch = json.loads((dataset_dir / entry["file"]).read_text())
        output = json.loads(output_path.read_text())["result"]
        reviews = batch["reviews"]
        quote_results = iter(quote_accuracy(reviews, output)["quotes"])
        for k, need in enumerate(output.get("unmet_needs", []), 1):
            cited = sorted({i for i in need.get("review_indices", []) if isinstance(i, int) and 1 <= i <= len(reviews)})
            findings.append({
                "id": f"{batch['id']}__n{k}",
                "batch_id": batch["id"],
                "split": batch["split"],
                "loop": batch["loop_name"],
                "app": batch["app_name"],
                "need": need.get("need", ""),
                "description": need.get("description", ""),
                "quotes": [{"text": q, "result": next(quote_results)["result"]} for q in need.get("evidence_quotes", [])],
                "reviews": [{"n": i, "stars": reviews[i - 1].get("star_rating"),
                             "title": reviews[i - 1].get("title", ""), "body": reviews[i - 1]["body"]} for i in cited],
            })
    return {"run": run_dir.name, "repeat": repeat, "findings": findings}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    out = EVALS_DIR / "labels" / f"phase4_findings_{args.label}_r{args.repeat}.json"
    out.parent.mkdir(exist_ok=True)
    data = build_rating_set(EVALS_DIR / "runs" / args.label, args.repeat)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print(f"{len(data['findings'])} findings → {out}")
