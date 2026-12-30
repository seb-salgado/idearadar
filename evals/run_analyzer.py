"""Run the current analyzer on a frozen dataset and save every output.

This is the only eval step that calls Claude. Grading (evals.score) reads
the saved outputs, so it is free and can be rerun any time.

Usage: python -m evals.run_analyzer --label baseline [--repeats 3] [--dataset v1] [--split dev|holdout|all]
"""
import argparse
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from backend.analyzer import EFFORT, MODEL, analyze_app_batch, create_client, response_text
from evals.fingerprint import analyzer_fingerprint

EVALS_DIR = Path(__file__).parent


class _RecordingClient:
    """Wraps the Anthropic client so we keep the raw reply and stop_reason,
    which analyze_app_batch throws away."""

    def __init__(self, client):
        self._client = client
        self.last = None
        self.messages = self

    def create(self, **kwargs):
        self.last = self._client.messages.create(**kwargs)
        return self.last


def _run_one(client, batch: dict, repeat: int, out_dir: Path, max_age_days: int = 90) -> None:
    recorder = _RecordingClient(client)
    error = None
    try:
        result = analyze_app_batch(recorder, batch["app_name"], batch["category"], batch["reviews"],
                                   max_age_days=max_age_days)
    except ValueError as e:  # cut off or bad JSON: score it as an empty output
        result, error = {"unmet_needs": []}, str(e)
    msg = recorder.last
    record = {
        "batch_id": batch["id"],
        "split": batch["split"],
        "repeat": repeat,
        "stop_reason": msg.stop_reason,
        "input_tokens": msg.usage.input_tokens,
        "output_tokens": msg.usage.output_tokens,
        "raw_text": response_text(msg),
        "result": result,
        "error": error,
    }
    path = out_dir / "outputs" / f"{batch['id']}__r{repeat}.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False))
    print(f"  {batch['id']} r{repeat}: {len(result.get('unmet_needs', []))} needs, stop={msg.stop_reason}"
          + (f"  ERROR: {error[:80]}" if error else ""))


def _git_sha() -> str:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain", "backend/"], text=True).strip()
        return f"{sha}-dirty" if dirty else sha
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def run_dataset(client, dataset_dir: Path, out_dir: Path, repeats: int = 3, workers: int = 4,
                splits: Optional[set] = None) -> None:
    """splits limits the run to those batches (e.g. {"dev"}); None runs every batch."""
    dataset_dir, out_dir = Path(dataset_dir), Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists; pick a new --label.")
    (out_dir / "outputs").mkdir(parents=True)
    manifest = json.loads((dataset_dir / "manifest.json").read_text())
    # v2 and later record the window they were frozen with; v1 used 90 days.
    max_age_days = manifest.get("max_age_days", 90)
    batches = [json.loads((dataset_dir / b["file"]).read_text()) for b in manifest["batches"]
               if splits is None or b["split"] in splits]

    (out_dir / "meta.json").write_text(json.dumps({
        "started_at": datetime.now(tz=timezone.utc).isoformat(),
        "dataset": str(dataset_dir.name),
        "model": MODEL,
        "effort": EFFORT,
        "git": _git_sha(),
        "repeats": repeats,
        "max_age_days": max_age_days,
        "splits": sorted(splits) if splits else ["dev", "holdout"],
        "analyzer_fingerprint": analyzer_fingerprint(),
    }, indent=2))

    jobs = [(b, r) for b in batches for r in range(1, repeats + 1)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(_run_one, client, b, r, out_dir, max_age_days) for b, r in jobs]:
            future.result()  # surface any API error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--dataset", default="triage_places_v1")
    parser.add_argument("--split", choices=["dev", "holdout", "all"], default="all")
    args = parser.parse_args()
    load_dotenv(EVALS_DIR.parent / ".env", override=True)
    run_dataset(
        create_client(os.environ["ANTHROPIC_API_KEY"]),
        EVALS_DIR / "datasets" / args.dataset,
        EVALS_DIR / "runs" / args.label,
        repeats=args.repeats,
        splits=None if args.split == "all" else {args.split},
    )
