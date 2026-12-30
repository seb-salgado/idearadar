"""Assemble a harness scorecard from graded outputs and judge scores.

Pure functions only (no files, no API), so the numbers are easy to test.
evals.harness does the reading, running and writing.
"""
from typing import Optional

from evals.score import summarize

SCHEMA_VERSION = 2
THUMBS_UP = 3  # rubric: 3 or 4 is a 👍

# $ per million tokens (input, output). Anthropic list prices, checked 2026-09-24.
# Opus 5.5 always thinks first; thinking tokens are billed as output tokens.
PRICES = {
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

SPLITS_FOR = {"dev": ["dev"], "holdout": ["holdout"], "all": ["dev", "holdout", "all"]}


def cost_usd(model: str, input_tokens: Optional[int], output_tokens: Optional[int]) -> Optional[float]:
    if model not in PRICES or input_tokens is None or output_tokens is None:
        return None
    price_in, price_out = PRICES[model]
    return round((input_tokens * price_in + output_tokens * price_out) / 1_000_000, 4)


def _in_split(item_split: str, split: str) -> bool:
    return split == "all" or item_split == split


def judge_metrics(findings: list, judgments: dict) -> dict:
    """Eval 4 numbers for a list of findings. judgments maps (repeat, finding_id) -> judge result.
    Findings with no judgment yet count as pending, not as 0."""
    scored = [judgments[(f["repeat"], f["id"])] for f in findings if (f["repeat"], f["id"]) in judgments]
    scores = [j["score"] for j in scored]
    n = len(scores)
    return {
        "eval4_judged": n,
        "eval4_pending": len(findings) - n,
        "eval4_distribution": {str(s): scores.count(s) for s in range(5)},
        "eval4_mean_score": round(sum(scores) / n, 2) if n else None,
        "eval4_thumbs_up_pct": round(100 * sum(s >= THUMBS_UP for s in scores) / n, 1) if n else None,
        "eval4_gate_fail_pct": round(100 * sum(not j.get("gate", {}).get("pass", j["score"] > 0) for j in scored) / n, 1)
        if n else None,
    }


def split_metrics(per_batch: dict, findings: list, judgments: dict, split: str) -> dict:
    """Every per-split number in the scorecard. split is 'dev', 'holdout' or 'all'."""
    base = summarize(per_batch, None if split == "all" else split)
    base["findings_per_run"] = round(base["findings_total"] / base["total_runs"], 2) if base["total_runs"] else None
    return {**base, **judge_metrics([f for f in findings if _in_split(f["split"], split)], judgments)}


def token_usage(records: list) -> dict:
    return {"input_tokens": sum(r.get("input_tokens", 0) for r in records),
            "output_tokens": sum(r.get("output_tokens", 0) for r in records)}


def parse_git(value: str) -> dict:
    """run_analyzer stores git as 'abc1234' or 'abc1234-dirty'."""
    value = value or "unknown"
    return {"sha": value.removesuffix("-dirty"), "dirty": value.endswith("-dirty")}


def build_scorecard(*, label: str, split: str, run_meta: dict, dataset_meta: dict, per_batch: dict,
                    findings: list, judgments: dict, judge_info: dict, analyzer_records: list,
                    analyzer_fingerprint: dict, harness_git: dict, static_evals: dict,
                    started_at: str, finished_at: str) -> dict:
    """judge_info: {model, fingerprint, repeats_judged, usage: {input_tokens, output_tokens} | None, sources}."""
    analyzer_usage = token_usage(analyzer_records)
    analyzer_cost = cost_usd(run_meta["model"], **analyzer_usage)
    judge_usage = judge_info.get("usage")
    judge_cost = cost_usd(judge_info.get("model"), **judge_usage) if judge_usage else None
    return {
        "schema_version": SCHEMA_VERSION,
        "label": label,
        "split": split,
        "holdout_included": split in ("holdout", "all"),
        "started_at": started_at,
        "finished_at": finished_at,
        "run": {
            "started_at": run_meta.get("started_at"),
            "dataset": run_meta["dataset"],
            "dataset_frozen_at": dataset_meta.get("frozen_at"),
            "repeats": run_meta.get("repeats"),
            "git": parse_git(run_meta.get("git")),
            "analyzer_model": run_meta["model"],
            "analyzer_fingerprint": analyzer_fingerprint,
        },
        "harness_git": harness_git,
        "judge": judge_info,
        "splits": {s: split_metrics(per_batch, findings, judgments, s) for s in SPLITS_FOR[split]},
        "static_evals": static_evals,
        "cost": {
            "analyzer": {**analyzer_usage, "usd": analyzer_cost},
            "judge": {**(judge_usage or {"input_tokens": None, "output_tokens": None}), "usd": judge_cost},
            "total_usd": round(analyzer_cost + judge_cost, 4) if analyzer_cost is not None and judge_cost is not None
            else None,
            "note": "What producing these outputs and judge scores cost, including cached results from earlier runs.",
        },
        "per_batch": per_batch,
    }
