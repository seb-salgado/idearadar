"""Print an eval run's findings, or its grouping, as Markdown for hand grading.

Each finding or grid row gets an id to use in a grades file (evals/key_report.py):
  analyzer runs: <batch_id>#<n>              (n = position in that batch's findings)
  grouping runs: <loop name>/<opportunity key>

  python -m evals.print_findings --run step-a > step-a.md
  python -m evals.print_findings --grouping step-b > step-b.md
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from evals.score import load_batches, load_outputs

EVALS_DIR = Path(__file__).parent


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def analyzer_view(run_dir: Path, dataset_dir: Path) -> str:
    batches = load_batches(dataset_dir)
    by_loop = defaultdict(list)
    for batch_id, records in sorted(load_outputs(run_dir).items()):
        by_loop[batches[batch_id].get("loop_name") or "no loop"].append((batch_id, records[0]))
    lines = []
    for loop_name in sorted(by_loop):
        lines.append(f"## {loop_name}\n")
        for batch_id, record in by_loop[loop_name]:
            batch = batches[batch_id]
            needs = record["result"].get("unmet_needs", [])
            header = (f"### {batch['app_name']} ({batch['split']}, {_count(len(batch['reviews']), 'review')} read, "
                      f"{_count(len(needs), 'finding')})")
            if record.get("error") or record.get("stop_reason") == "max_tokens":
                header += f" · NO RESULT: {record.get('error') or 'cut off at max_tokens'}"
            if record.get("repeat") != 1:
                header += f" · showing repeat {record.get('repeat')}"
            lines.append(header + "\n")
            for n, need in enumerate(needs, 1):
                cited = {i for i in need.get("review_indices", [])
                         if isinstance(i, int) and 1 <= i <= len(batch["reviews"])}
                lines.append(f"- `{batch_id}#{n}` score {need.get('opportunity_score')} · "
                             f"{_count(len(cited), 'review')} · **{need['need']}**")
                lines.append(f"  - user: {need.get('user')}")
                lines.append(f"  - {need.get('description')}")
                for quote in need.get("evidence_quotes") or []:
                    lines.append(f'  - "{quote}"')
            lines.append("")
    return "\n".join(lines)


def grouping_view(grouping: dict) -> str:
    lines = []
    for loop_name, state in sorted(grouping["states"].items()):
        rows = {r["key"]: r for r in state["rows"]}
        lines.append(f"## {loop_name}\n")

        def order(opp):
            return (-(opp.get("display_score") or 0), -len({rows[k]["app_name"] for k in opp["row_keys"]}))

        for opp in sorted(state["opportunities"], key=order):
            members = [rows[k] for k in opp["row_keys"]]
            apps = {r["app_name"] for r in members}
            reviews = {rid for r in members for rid in r.get("review_ids", [])}
            lines.append(f"- `{loop_name}/{opp['key']}` ★{opp.get('display_score')} · {_count(len(apps), 'app')} · "
                         f"{_count(len(reviews), 'review')} · **{opp['name']}**")
            for r in members:
                lines.append(f"  - {r['app_name']} ({r['key']}, score {r.get('score')}, "
                             f"{_count(len(r.get('review_ids', [])), 'review')}): {r['name']}")
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--run", help="an analyzer eval run label")
    which.add_argument("--grouping", help="a run_matcher label")
    args = parser.parse_args()
    if args.run:
        run_dir = EVALS_DIR / "runs" / args.run
        meta = json.loads((run_dir / "meta.json").read_text())
        print(analyzer_view(run_dir, EVALS_DIR / "datasets" / meta["dataset"]))
    else:
        print(grouping_view(json.loads((EVALS_DIR / "runs" / args.grouping / "grouping.json").read_text())))
