"""Run Step B (backend/matcher.py) on saved analyzer eval runs, so matching can be graded.

  One run:  python -m evals.run_matcher --label step-b --from-run step-a
  Two runs: python -m evals.run_matcher --label two-runs --from-run half-1 --then-run half-2

--from-run takes several labels (for example dev and holdout) and treats them
as one run. Each analyzer run must come from a dataset whose batches carry
loop_name and app_id (v2 and its halves). Writes evals/runs/<label>/grouping.json
with each loop's rows and opportunities ("states") and, in two-run mode, the
state after the first run ("after_first_run"). Print it for grading with
python -m evals.print_findings --grouping <label>.
"""
import argparse
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import NoReturn

from dotenv import load_dotenv

from backend.agent import OPPORTUNITY_SIGNAL_KEYS, source_ids_for
from backend.analyzer import create_client
from backend.matcher import MATCHER_MODEL, apply_match, match_findings
from evals.scorecard import cost_usd
from evals.score import load_batches, load_outputs

EVALS_DIR = Path(__file__).parent
EMPTY_STATE = {"rows": [], "opportunities": []}
# v2 was frozen before the user moved these calorie trackers out of Supplement
# scanners (2026-10-03), so evals move them the same way.
LOOP_MOVES = {"287529757": "Calorie tracker apps", "1145935738": "Calorie tracker apps"}


def _repeat_one(records: list):
    """The saved output of repeat 1, or None. (Not records[0]: file order is not repeat order.)"""
    return next((r for r in records if r.get("repeat") == 1), None)


def findings_from_run(run_dir: Path, dataset_dir: Path, start_id: int = 1,
                      loop_moves: dict = LOOP_MOVES) -> dict:
    """Repeat 1 of an analyzer run as matcher findings, by loop name. Ids count up from start_id."""
    batches = load_batches(dataset_dir)
    by_loop = defaultdict(list)
    next_id = start_id
    for batch_id, records in sorted(load_outputs(run_dir).items()):
        batch = batches[batch_id]
        record = _repeat_one(records)
        if record is None:
            raise ValueError(f"{run_dir}: {batch_id} has no saved repeat 1")
        loop_name = loop_moves.get(batch.get("app_id"), batch.get("loop_name"))
        for need in record["result"].get("unmet_needs", []):
            by_loop[loop_name].append({
                "id": next_id, "app_id": batch["app_id"], "app_name": batch["app_name"],
                "need": need["need"], "description": need["description"],
                "evidence_quotes": need.get("evidence_quotes", []), "score": need.get("opportunity_score"),
                "signals": {k: need.get(k) for k in OPPORTUNITY_SIGNAL_KEYS},
                "review_ids": source_ids_for(need.get("review_indices"), batch["reviews"]),
            })
            next_id += 1
    return dict(by_loop)


def _dataset_of(run_dir: Path, datasets_dir: Path) -> Path:
    return Path(datasets_dir) / json.loads((Path(run_dir) / "meta.json").read_text())["dataset"]


def findings_from_runs(run_dirs: list, datasets_dir: Path, start_id: int = 1) -> dict:
    """Several analyzer runs read as one, with unique finding ids."""
    merged = defaultdict(list)
    next_id = start_id
    for run_dir in run_dirs:
        part = findings_from_run(run_dir, _dataset_of(run_dir, datasets_dir), start_id=next_id)
        for loop_name, findings in part.items():
            merged[loop_name].extend(findings)
        next_id += sum(len(f) for f in part.values())
    return dict(merged)


def categories_of(dataset_dir: Path) -> dict:
    return {b.get("loop_name"): b.get("category") for b in load_batches(dataset_dir).values()}


def group_findings(client, findings_by_loop: dict, categories: dict, states: dict = None, now: str = "") -> dict:
    """Step B once per loop, building on `states` (the result of an earlier run)."""
    states = dict(states or {})
    for loop_name, findings in sorted(findings_by_loop.items()):
        state = states.get(loop_name, EMPTY_STATE)
        if hasattr(client, "current_loop"):
            client.current_loop = loop_name  # so a saved reply says which loop it answered
        plan = match_findings(client, loop_name, categories.get(loop_name) or "", state, findings)
        states[loop_name], _removed = apply_match(state, findings, plan, now=now)
    return states


class _UsageClient:
    """Wraps the Anthropic client to add up tokens, so the run can report its cost,
    and to keep every reply's text (with the loop it answered), so a run that fails
    can still be diagnosed. Keeping a reply never raises: a reply with no text block is "" ."""

    def __init__(self, client):
        self._client = client
        self.messages = self
        self.input_tokens = self.output_tokens = 0
        self.replies = []
        self.current_loop = None

    def create(self, **kwargs):
        message = self._client.messages.create(**kwargs)
        text = next((b.text for b in getattr(message, "content", None) or []
                     if getattr(b, "type", None) == "text"), "")
        self.replies.append({"loop": self.current_loop, "text": text})
        self.input_tokens += message.usage.input_tokens
        self.output_tokens += message.usage.output_tokens
        return message


def _new_run_dir(args, evals_dir: Path) -> Path:
    out_dir = evals_dir / "runs" / args.label
    if out_dir.exists():
        raise SystemExit(f"{out_dir} already exists; pick a new --label.")
    return out_dir


def _check_inputs(args, evals_dir: Path):
    """Stop before any paid call if a run label is wrong: each run needs a dir, a meta.json and its dataset."""
    labels = list(args.from_run) + ([args.then_run] if args.then_run else [])
    for label in labels:
        run_dir = evals_dir / "runs" / label
        if not run_dir.is_dir():
            raise SystemExit(f"No saved run called {label!r}: {run_dir} does not exist.")
        meta_path = run_dir / "meta.json"
        if not meta_path.is_file():
            raise SystemExit(f"Run {label!r} has no meta.json ({meta_path}), so its dataset is unknown.")
        try:
            dataset = json.loads(meta_path.read_text())["dataset"]
        except (ValueError, KeyError, TypeError):
            raise SystemExit(f"{meta_path} does not name a dataset.")
        if not (evals_dir / "datasets" / dataset).is_dir():
            raise SystemExit(f"Run {label!r} used dataset {dataset!r}, but "
                             f"{evals_dir / 'datasets' / dataset} does not exist.")


def _check_outputs(args, evals_dir: Path):
    """Stop before any paid call if an input run can't be trusted: every saved batch must be in the
    run's dataset, have a repeat 1, and not have failed (an errored analyzer run saves zero findings,
    which would read as "this app has nothing" instead of "this app was never analyzed")."""
    problems = []
    for label in list(args.from_run) + ([args.then_run] if args.then_run else []):
        run_dir = evals_dir / "runs" / label
        dataset_dir = _dataset_of(run_dir, evals_dir / "datasets")
        batches = load_batches(dataset_dir)
        for batch_id, records in sorted(load_outputs(run_dir).items()):
            record = _repeat_one(records)
            if batch_id not in batches:
                problems.append(f"{label}: {batch_id}: not a batch of dataset {dataset_dir.name!r}")
            elif record is None:
                problems.append(f"{label}: {batch_id}: no saved repeat 1")
            elif record.get("error") or record.get("stop_reason") == "max_tokens":
                problems.append(f"{label}: {batch_id}: "
                                f"{record.get('error') or 'reply cut off (stop_reason max_tokens)'}")
    if problems:
        raise SystemExit("These analyzer outputs can't be grouped; nothing was paid for:\n  "
                         + "\n  ".join(problems))


def _save_failure(out_dir: Path, client, error: Exception, after_first_run: dict = None) -> NoReturn:
    """Whatever goes wrong after paying (a plan that breaks a rule, a network error) must not lose
    the replies: keep them, then stop.
    When run 2 fails, run 1's state is kept too."""
    tokens = {"input": client.input_tokens, "output": client.output_tokens,
              "cost_usd": cost_usd(MATCHER_MODEL, client.input_tokens, client.output_tokens)}
    failure = {"error": str(error), "replies": client.replies, "tokens": tokens}
    if after_first_run is not None:
        failure["after_first_run"] = after_first_run
    out_dir.mkdir(parents=True)
    (out_dir / "failed.json").write_text(json.dumps(failure, indent=2, ensure_ascii=False))
    print(f"Failed: {error}")
    print(f"Cost: ${tokens['cost_usd']} (replies saved in {out_dir / 'failed.json'})")
    raise SystemExit(1)


def main(args, client, evals_dir: Path = EVALS_DIR):
    """Group the saved runs named in `args` and write runs/<label>/grouping.json under evals_dir.
    Everything is read and checked before the first paid call."""
    out_dir = _new_run_dir(args, evals_dir)
    _check_inputs(args, evals_dir)
    _check_outputs(args, evals_dir)
    datasets_dir = evals_dir / "datasets"
    first_dirs = [evals_dir / "runs" / label for label in args.from_run]
    categories = {}
    for run_dir in first_dirs:
        categories.update(categories_of(_dataset_of(run_dir, datasets_dir)))
    first = findings_from_runs(first_dirs, datasets_dir)
    if args.then_run:
        second_dir = evals_dir / "runs" / args.then_run
        second_categories = {**categories, **categories_of(_dataset_of(second_dir, datasets_dir))}
        start = 1 + sum(len(f) for f in first.values())
        second = findings_from_runs([second_dir], datasets_dir, start_id=start)
    try:
        states = group_findings(client, first, categories, now="run-1")
    except Exception as e:
        _save_failure(out_dir, client, e)
    output = {"model": MATCHER_MODEL, "from_runs": args.from_run, "states": states}
    if args.then_run:
        output["after_first_run"] = states
        try:
            output["states"] = group_findings(client, second, second_categories, states=states, now="run-2")
        except Exception as e:
            _save_failure(out_dir, client, e, after_first_run=states)
        output["then_run"] = args.then_run
    output["tokens"] = {"input": client.input_tokens, "output": client.output_tokens,
                        "cost_usd": cost_usd(MATCHER_MODEL, client.input_tokens, client.output_tokens)}
    out_dir.mkdir(parents=True)
    (out_dir / "grouping.json").write_text(json.dumps(output, indent=2, ensure_ascii=False))
    for loop_name, state in output["states"].items():
        print(f"  {loop_name}: {len(state['rows'])} rows, {len(state['opportunities'])} people")
    print(f"Cost: ${output['tokens']['cost_usd']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--from-run", nargs="+", required=True)
    parser.add_argument("--then-run")
    args = parser.parse_args()
    _new_run_dir(args, EVALS_DIR)  # a taken label stops here, before the API key is read
    load_dotenv(EVALS_DIR.parent / ".env", override=True)
    main(args, _UsageClient(create_client(os.environ["ANTHROPIC_API_KEY"])))
