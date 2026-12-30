"""Eval 6: does the AI filter keep and drop the right reviews? Free: it reads saved decisions.

Themes get new names on every run, so the answers sit on reviews: a review is kept
when at least one kept theme holds it. "either" answers are never graded.

    python -m evals.triage_score                      # the decisions already in the app
    python -m evals.triage_score triage-1 triage-2    # runs made on datasets/triage_v1
    python -m evals.triage_score triage-1 --misses    # and list every wrong answer
    python -m evals.triage_score places-1 --dataset triage_places_v1    # the practice set
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Optional

from evals.freeze_dataset import DATASETS_DIR
from evals.triage_set import NAME, load

EVALS_DIR = Path(__file__).parent
KEYS = EVALS_DIR / "answer_key"
IN_THE_APP = "in-the-app"


def kept_reviews(themes: list[dict]) -> set[int]:
    return {i for t in themes if t.get("verdict") == "keep" for i in t.get("review_indices") or []}


def grade(batches: list[dict], key: dict, runs: list[dict]) -> list[dict]:
    """One row per graded review and repeat. runs: one {batch_id: themes} per repeat."""
    rows = []
    for repeat, decided in enumerate(runs, 1):
        for b in batches:
            if b["id"] not in decided:
                continue
            themes = decided[b["id"]]
            kept = kept_reviews(themes)
            for index, answer in key[b["id"]].items():
                if answer["answer"] == "either":
                    continue
                i = int(index)
                rows.append({"repeat": repeat, "split": b["split"], "category": b["loop_name"], "app": b["app_name"],
                             "batch": b["id"], "review": i, "title": b["reviews"][i - 1]["title"],
                             "answer": answer["answer"], "why": answer["why"], "need": answer.get("need"),
                             "got": "keep" if i in kept else "drop",
                             "verdicts": sorted({t["verdict"] for t in themes if i in (t.get("review_indices") or [])})})
    return rows


def _share(rows: list[dict], answer: str) -> dict:
    asked = [r for r in rows if r["answer"] == answer]
    wrong = sum(r["got"] != answer for r in asked)
    return {"wrong": wrong, "of": len(asked), "pct": round(100 * wrong / len(asked), 1) if asked else None}


def consistency(rows: list[dict]) -> dict:
    """Of the needs seen in two or more apps, how many got one answer everywhere.
    An app's answer is what happened to most of its reviews with that need."""
    apps = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r["need"]:
            apps[(r["repeat"], r["need"])][r["app"]].append(r["got"] == "keep")
    needs = {k: {app: sum(v) * 2 >= len(v) for app, v in by_app.items()} for k, by_app in apps.items() if len(by_app) > 1}
    same = sum(len(set(answers.values())) == 1 for answers in needs.values())
    split = sorted({need for (_, need), answers in needs.items() if len(set(answers.values())) > 1})
    return {"same": same, "of": len(needs), "split": split}


def summarize(rows: list[dict]) -> dict:
    def part(some):
        return {"wrongly_dropped": _share(some, "keep"), "wrongly_kept": _share(some, "drop")}
    return {
        **part(rows),
        "same_need_same_answer": consistency(rows),
        "by_category": {c: part([r for r in rows if r["category"] == c]) for c in sorted({r["category"] for r in rows})},
        "wrongly_dropped_by_reason": {w: _share([r for r in rows if r["why"] == w], "keep")
                                      for w in sorted({r["why"] for r in rows if r["answer"] == "keep"})},
        "wrongly_kept_by_reason": {w: _share([r for r in rows if r["why"] == w], "drop")
                                   for w in sorted({r["why"] for r in rows if r["answer"] == "drop"})},
    }


def load_runs(label: str, dataset_dir: Path, runs_dir: Path) -> tuple[list[dict], int]:
    """({batch_id: themes} per repeat, how many replies failed). A failed reply is left out, not graded as all drops."""
    if label == IN_THE_APP:
        return [json.loads((dataset_dir / "decided_in_the_app.json").read_text())], 0
    meta = json.loads((runs_dir / label / "meta.json").read_text())
    if meta["dataset"] != dataset_dir.name:
        raise ValueError(f"{label} ran on {meta['dataset']}, not {dataset_dir.name}")
    repeats, failed = defaultdict(dict), 0
    for path in sorted((runs_dir / label / "outputs").glob("*.json")):
        out = json.loads(path.read_text())
        if out["error"] or not isinstance(out["result"].get("triage"), list):
            failed += 1
        else:
            repeats[out["repeat"]][out["batch_id"]] = out["result"]["triage"]
    return [repeats[r] for r in sorted(repeats)], failed


def report(label: str, split: str, summary: dict, failed: int = 0) -> str:
    def cell(s):
        return f"{s['wrong']:3} of {s['of']:3}" + (f" ({s['pct']:.0f}%)" if s["pct"] is not None else "")
    same = summary["same_need_same_answer"]
    lines = [f"\n{label}, {split}" + (f", {failed} failed replies left out" if failed else ""),
             f"  {'Good needs wrongly dropped':28}{cell(summary['wrongly_dropped'])}",
             f"  {'Junk wrongly kept':28}{cell(summary['wrongly_kept'])}",
             f"  {'Same need, same answer':28}{same['same']:3} of {same['of']:3}" + (f"  split: {', '.join(same['split'])}" if same["split"] else ""),
             "", f"  {'Category':26}{'wrongly dropped':20}wrongly kept"]
    lines += [f"  {c:26}{cell(p['wrongly_dropped']):20}{cell(p['wrongly_kept'])}" for c, p in summary["by_category"].items()]
    for title, field in (("Wrongly dropped, by kind of need", "wrongly_dropped_by_reason"),
                         ("Wrongly kept, by kind of junk", "wrongly_kept_by_reason")):
        lines += ["", f"  {title}"] + [f"    {w:24}{cell(s)}" for w, s in summary[field].items()]
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None, runs_dir: Path = EVALS_DIR / "runs") -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("labels", nargs="*", default=[IN_THE_APP])
    parser.add_argument("--misses", action="store_true", help="list every wrong answer (dev only, so the holdout stays unseen)")
    parser.add_argument("--dataset", default=NAME)
    args = parser.parse_args(argv)
    dataset_dir = DATASETS_DIR / args.dataset
    if IN_THE_APP in args.labels and not (dataset_dir / "decided_in_the_app.json").exists():
        parser.error(f"the app has never read the reviews in {args.dataset}; name a run")
    batches, key = load(dataset_dir), json.loads((KEYS / f"{args.dataset}.json").read_text())
    for label in args.labels:
        runs, failed = load_runs(label, dataset_dir, runs_dir)
        rows = grade(batches, key, runs)
        for split in ("dev", "holdout"):
            some = [r for r in rows if r["split"] == split]
            if some:
                print(report(label, split, summarize(some), failed))
        if args.misses:
            for r in rows:
                if r["got"] != r["answer"] and r["split"] == "dev":
                    print(f"  should {r['answer']} ({r['why']}), got {', '.join(r['verdicts']) or 'no theme'}: "
                          f"{r['batch']} [{r['review']}] {r['title']}")


if __name__ == "__main__":
    main()
