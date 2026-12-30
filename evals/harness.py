"""Run every eval against the current analyzer prompt and save one scorecard.

Answers "did this change help?" with numbers. Steps:
  1. run the analyzer on the frozen dataset          (calls Claude, Sonnet)
  2. Eval 1 (quotes are real) + Eval 2 (stability)    (free, code)
  3. Eval 4 (opportunity judge) on repeat 1           (calls Claude, Opus)
  4. Eval 3 (prefilter) if its labels exist           (free, static)
  5. Eval 5: Claude's potential vs. the user's ratings      (free, read from the app)
and writes evals/runs/<label>/scorecard.json. Compare two with evals.compare.

Runs the dev split by default. Holdout is only for the final check of a
finished prompt, so it needs --split holdout or --split all.

Usage:
  python -m evals.harness --label my-change [--repeats 3] [--split dev|holdout|all]
                          [--skip-run] [--skip-judge] [--judge-all-repeats]
"""
import argparse
import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from backend.storage import DB_PATH
from evals import judge, level_agreement
from evals.fingerprint import analyzer_fingerprint, judge_fingerprint
from evals.rating_set import build_rating_set
from evals.run_analyzer import run_dataset
from evals.scorecard import SPLITS_FOR, build_scorecard
from evals.score import grade_batch, load_batches, load_outputs

EVALS_DIR = Path(__file__).parent
REPO_DIR = EVALS_DIR.parent

# Every eval the harness knows. "per-run" evals grade this run's outputs.
# "static" evals don't depend on the analyzer prompt (Eval 3 grades the
# rule-based prefilter), so the harness just attaches their latest result.
EVALS = {
    "eval1": {"name": "Evidence is real", "kind": "per-run", "metric": "eval1_quotes_credited_pct"},
    "eval2": {"name": "Output is stable", "kind": "per-run", "metric": "eval2_stability"},
    "eval3": {"name": "Prefilter doesn't lose signal", "kind": "static",
              "labels_glob": "labels/prefilter_user_v*.json",
              "result": "runs/prefilter/report_v1.json",
              "produce_with": "python -m evals.prefilter_report"},
    "eval4": {"name": "Quality of findings (opportunity judge)", "kind": "per-run", "metric": "eval4_thumbs_up_pct"},
    "eval5": {"name": level_agreement.NAME, "kind": "ratings"},
}


def _now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _git(*args) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO_DIR, text=True, stderr=subprocess.DEVNULL).strip()


def harness_git() -> dict:
    """Commit the harness ran at, dirty if backend/ or eval code has uncommitted changes."""
    try:
        dirty = _git("status", "--porcelain", "--", "backend/", "evals/", ":!evals/runs", ":!evals/labels")
        return {"sha": _git("rev-parse", "--short", "HEAD"), "dirty": bool(dirty)}
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {"sha": "unknown", "dirty": None}


# ---------- Eval 3 and other static evals ----------

def load_static_eval(spec: dict, evals_dir: Path = EVALS_DIR) -> dict:
    labels = sorted(evals_dir.glob(spec["labels_glob"]))
    result = evals_dir / spec["result"]
    if not labels:
        return {"name": spec["name"], "status": "pending", "reason": "no labels yet"}
    if not result.exists():
        return {"name": spec["name"], "status": "not run", "reason": f"labels exist; run `{spec['produce_with']}`"}
    stale = max(p.stat().st_mtime for p in labels) > result.stat().st_mtime
    return {"name": spec["name"], "status": "stale" if stale else "ok",
            "reason": f"labels changed since the result; rerun `{spec['produce_with']}`" if stale else None,
            "result_file": str(result.relative_to(evals_dir.parent)),
            "result": json.loads(result.read_text())}


def static_evals(evals_dir: Path = EVALS_DIR) -> dict:
    return {k: load_static_eval(v, evals_dir) for k, v in EVALS.items() if v["kind"] == "static"}


def all_static_evals(evals_dir: Path = EVALS_DIR, db_path: Path = DB_PATH) -> dict:
    """The static evals, plus Eval 5 on every rating saved in the app by now."""
    return {**static_evals(evals_dir), "eval5": level_agreement.current(db_path)}


# ---------- Eval 4 judge, with a cache per run and repeat ----------

class _UsageClient:
    """Wraps the Anthropic client and adds up token usage across threads."""

    def __init__(self, client):
        self._client = client
        self._lock = threading.Lock()
        self.input_tokens = self.output_tokens = 0
        self.messages = self

    def create(self, **kwargs):
        msg = self._client.messages.create(**kwargs)
        with self._lock:
            self.input_tokens += msg.usage.input_tokens
            self.output_tokens += msg.usage.output_tokens
        return msg


def _judge_cache_path(run_dir: Path, repeat: int) -> Path:
    return run_dir / f"judge_r{repeat}.json"


def _unchanged_since(path: Path, watched: list) -> bool:
    """True if the watched files are the same now as in the commit that last added `path`."""
    try:
        commit = _git("log", "-1", "--format=%H", "--", str(path.relative_to(REPO_DIR)))
        if not commit:
            return False
        subprocess.check_call(["git", "diff", "--quiet", commit, "--", *watched], cwd=REPO_DIR)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
        return False


def load_judge_cache(run_dir: Path, label: str, repeat: int, labels_dir: Path = EVALS_DIR / "labels") -> Optional[dict]:
    """Judge scores saved for this run, or the Phase 4 label file for it (adopted once)."""
    path = _judge_cache_path(run_dir, repeat)
    if path.exists():
        return json.loads(path.read_text())
    legacy = labels_dir / f"phase4_judge_{label}_r{repeat}.json"
    if not legacy.exists():
        return None
    data = json.loads(legacy.read_text())
    # The Phase 4 file has no fingerprint. It gets today's only if the judge and
    # rubric haven't changed since it was committed; otherwise it's unknown.
    same = _unchanged_since(legacy, ["evals/judge.py", "backend/prompts/opportunity_rubric.md"])
    cache = {"model": data["model"], "fingerprint": judge_fingerprint() if same else None,
             "judgments": data["judgments"], "usage": None,
             "source": f"adopted from labels/{legacy.name}"}
    path.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
    return cache


def judge_missing(client, findings: list, cache: Optional[dict], fingerprint: str, workers: int = 6) -> dict:
    """Judge findings the cache doesn't have yet. A cache made with a different judge
    prompt is thrown away, since mixing two judges makes the numbers meaningless."""
    if cache is None or cache.get("fingerprint") != fingerprint:
        cache = {"model": judge.MODEL, "fingerprint": fingerprint, "judgments": {},
                 "usage": {"input_tokens": 0, "output_tokens": 0}, "source": "evals.harness"}
    todo = [f for f in findings if f["id"] not in cache["judgments"]]
    if not todo:
        return cache
    print(f"  judging {len(todo)} findings with {judge.MODEL}...")
    counting = _UsageClient(client)

    def one(f):
        try:
            return f["id"], judge.judge_finding(counting, f), None
        except Exception as e:  # keep the others; report this one
            return f["id"], None, e

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(one, todo))
    cache["judgments"].update({fid: r for fid, r, e in results if r is not None})
    if cache.get("usage") is not None:
        cache["usage"]["input_tokens"] += counting.input_tokens
        cache["usage"]["output_tokens"] += counting.output_tokens
    failed = [(fid, e) for fid, r, e in results if e is not None]
    for fid, e in failed:
        print(f"  judge failed on {fid}: {e}")
    return cache


# ---------- the harness ----------

ANALYZER_FILES = ["backend/analyzer.py", "backend/prompts/"]


def resolve_analyzer_fingerprint(meta: dict) -> dict:
    """Which analyzer prompt produced this run. New runs record it in meta.json.
    For older runs it's recomputed, but only trusted if the analyzer code is the
    same now as at the run's commit; otherwise it's unknown (None)."""
    if meta.get("analyzer_fingerprint"):
        return {"value": meta["analyzer_fingerprint"],
                "source": meta.get("analyzer_fingerprint_source", "recorded when the run started")}
    sha = meta.get("git", "unknown")
    if sha != "unknown" and not sha.endswith("-dirty"):
        try:
            subprocess.check_call(["git", "diff", "--quiet", sha, "--", *ANALYZER_FILES], cwd=REPO_DIR,
                                  stderr=subprocess.DEVNULL)
            return {"value": analyzer_fingerprint(),
                    "source": f"recomputed; analyzer code unchanged since {sha}"}
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
    return {"value": None, "source": f"unknown: run predates fingerprints and analyzer code changed since {sha}"}


def run_harness(label: str, split: str = "dev", repeats: int = 3, skip_run: bool = False,
                skip_judge: bool = False, judge_all_repeats: bool = False, client=None,
                runs_dir: Path = EVALS_DIR / "runs", dataset: str = "v1") -> dict:
    started_at = _now()
    run_dir = Path(runs_dir) / label
    splits = set(SPLITS_FOR[split]) - {"all"}
    if split != "dev":
        print("⚠ Holdout included. Use these numbers for a final check only, never to tune a prompt.")

    if not skip_run:
        print(f"Running analyzer on {dataset} ({', '.join(sorted(splits))}), {repeats} repeats...")
        run_dataset(client, EVALS_DIR / "datasets" / dataset, run_dir, repeats=repeats, splits=splits)
    elif not (run_dir / "meta.json").exists():
        raise FileNotFoundError(f"--skip-run needs an existing run at {run_dir}")

    meta = json.loads((run_dir / "meta.json").read_text())
    dataset_dir = EVALS_DIR / "datasets" / meta["dataset"]
    batches = load_batches(dataset_dir)
    outputs = {b: recs for b, recs in load_outputs(run_dir).items() if batches[b]["split"] in splits}
    if not outputs:
        raise ValueError(f"{run_dir} has no outputs for split {split}")

    # Eval 1 + 2
    per_batch = {b: grade_batch(batches[b], recs) for b, recs in outputs.items()}

    # Eval 4
    all_repeats = sorted({r["repeat"] for recs in outputs.values() for r in recs})
    judged_repeats = all_repeats if judge_all_repeats else all_repeats[:1]
    fingerprint = judge_fingerprint()
    findings, judgments, caches = [], {}, []
    for repeat in judged_repeats:
        rs = [dict(f, repeat=repeat) for f in build_rating_set(run_dir, repeat)["findings"] if f["split"] in splits]
        findings += rs
        cache = load_judge_cache(run_dir, label, repeat)
        if not skip_judge:
            cache = judge_missing(client, rs, cache, fingerprint)
        if cache is not None:
            _judge_cache_path(run_dir, repeat).write_text(json.dumps(cache, indent=1, ensure_ascii=False))
            caches.append(cache)
            judgments.update({(repeat, fid): j for fid, j in cache["judgments"].items()})

    usages = [c.get("usage") for c in caches]
    judge_info = {
        "model": caches[0]["model"] if caches else judge.MODEL,
        "fingerprint": caches[0].get("fingerprint") if caches else None,
        "current_fingerprint": fingerprint,
        "repeats_judged": judged_repeats,
        "sources": sorted({c.get("source", "?") for c in caches}),
        "usage": None if None in usages else {
            "input_tokens": sum(u["input_tokens"] for u in usages),
            "output_tokens": sum(u["output_tokens"] for u in usages)},
    }
    if len({c.get("fingerprint") for c in caches}) > 1:
        judge_info["fingerprint"] = "mixed"
    if judge_info["fingerprint"] not in (fingerprint, None):
        print(f"⚠ Judge scores come from an older judge prompt ({judge_info['fingerprint']}, now {fingerprint}). "
              f"Rerun without --skip-judge to rescore.")

    fp = resolve_analyzer_fingerprint(meta)
    scorecard = build_scorecard(
        label=label, split=split, run_meta=meta,
        dataset_meta=json.loads((dataset_dir / "manifest.json").read_text()),
        per_batch=per_batch, findings=findings, judgments=judgments, judge_info=judge_info,
        analyzer_records=[r for recs in outputs.values() for r in recs],
        analyzer_fingerprint=fp,
        harness_git=harness_git(), static_evals=all_static_evals(),
        started_at=started_at, finished_at=_now(),
    )
    (run_dir / "scorecard.json").write_text(json.dumps(scorecard, indent=2, ensure_ascii=False))
    return scorecard


def print_scorecard(sc: dict) -> None:
    run = sc["run"]
    print(f"\n{sc['label']}  git {run['git']['sha']}{'-dirty' if run['git']['dirty'] else ''}  "
          f"prompt {run['analyzer_fingerprint']['value']}  judge {sc['judge']['fingerprint']}  "
          f"dataset {run['dataset']}  repeats {run['repeats']}")
    for name, s in sc["splits"].items():
        dist = " ".join(f"{k}×{v}" for k, v in s["eval4_distribution"].items())
        print(f"  {name:8} quotes credited {s['eval1_quotes_credited_pct']}%  stability {s['eval2_stability']}  "
              f"trunc {s['truncated_outputs']} err {s['error_outputs']} empty {s['empty_outputs']} /{s['total_runs']}  "
              f"findings {s['findings_total']}")
        print(f"  {'':8} judge: {dist}  mean {s['eval4_mean_score']}  👍 {s['eval4_thumbs_up_pct']}%  "
              f"gate-0 {s['eval4_gate_fail_pct']}%  pending {s['eval4_pending']}")
    for key, e in sc["static_evals"].items():
        print(f"  {key}: {e['status']}" + (f" ({e['reason']})" if e.get("reason") else ""))
        if key == "eval5" and e["status"] == "ok":
            print("   " + level_agreement.line(e["result"]))
    c = sc["cost"]
    print(f"  cost: analyzer ${c['analyzer']['usd']}  judge ${c['judge']['usd']}  total ${c['total_usd']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--split", choices=["dev", "holdout", "all"], default="dev")
    parser.add_argument("--dataset", default="triage_places_v1")
    parser.add_argument("--skip-run", action="store_true", help="grade an existing run instead of calling the analyzer")
    parser.add_argument("--skip-judge", action="store_true", help="don't call the judge; use saved judge scores only")
    parser.add_argument("--judge-all-repeats", action="store_true", help="judge every repeat, not just r1 (costs ×repeats)")
    args = parser.parse_args()
    client = None
    if not (args.skip_run and args.skip_judge):
        load_dotenv(REPO_DIR / ".env", override=True)
        from backend.analyzer import create_client
        client = create_client(os.environ["ANTHROPIC_API_KEY"])
    print_scorecard(run_harness(args.label, split=args.split, repeats=args.repeats, skip_run=args.skip_run,
                                skip_judge=args.skip_judge, judge_all_repeats=args.judge_all_repeats,
                                client=client, dataset=args.dataset))
    print(f"→ {EVALS_DIR / 'runs' / args.label / 'scorecard.json'}")
