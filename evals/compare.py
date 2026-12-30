"""Compare two harness scorecards side by side: did B beat A?

Usage: python -m evals.compare <labelA> <labelB> [--split dev|holdout|all|every]
  e.g. python -m evals.compare fix-max-tokens opportunity-prompt-v1

Each metric gets a verdict: better, worse, or same. "Same" means the change is
within a small tolerance. The tolerances are rough guesses at run-to-run noise,
not measured, so treat a small "better" as a hint and rerun before trusting it.
"""
import argparse
import json
import sys
from pathlib import Path

EVALS_DIR = Path(__file__).parent

# (key, label, direction, tolerance, judge-based?). direction: up = higher is better,
# down = lower is better, info = shown but not judged. Keys ending in _rate are
# computed below as count / total_runs, so runs with different repeats compare fairly.
METRICS = [
    ("eval1_quotes_credited_pct", "quotes credited %", "up", 0.5, False),
    ("eval1_quotes_not_found_pct", "quotes not found %", "down", 0.5, False),
    ("eval1_quotes_misattributed_pct", "quotes misattributed %", "down", 0.5, False),
    ("eval2_stability", "stability (0-1)", "up", 0.01, False),
    ("truncated_rate", "truncated outputs", "down", 0, False),
    ("error_rate", "error outputs", "down", 0, False),
    ("empty_rate", "empty outputs", "down", 0, False),
    ("no_findings_rate", "chose-no-findings outputs", "info", 0, False),
    ("findings_per_run", "findings per run", "info", 0, False),
    ("eval4_mean_score", "judge mean score (0-4)", "up", 0.05, True),
    ("eval4_thumbs_up_pct", "👍 rate % (score 3+)", "up", 0.5, True),
    ("eval4_gate_fail_pct", "gate-0 rate % (fails gate)", "down", 0.5, True),
    ("judge_2plus", "findings judged 2+ (count)", "info", 0, True),
    ("judge_3plus", "findings judged 3+ (count)", "info", 0, True),
    ("eval4_pending", "findings not yet judged", "info", 0, True),
]
_RATES = {"truncated_rate": "truncated_outputs", "error_rate": "error_outputs", "empty_rate": "empty_outputs",
          "no_findings_rate": "no_findings_outputs"}
# Absolute counts from the judge distribution. Rates alone can rise just by
# returning fewer weak findings, so these show whether good findings were gained or lost.
_AT_LEAST = {"judge_2plus": 2, "judge_3plus": 3}


def _at_least(split: dict, k: int):
    if not split.get("eval4_judged"):
        return None
    return sum(v for s, v in split["eval4_distribution"].items() if int(s) >= k)


def load(label: str, runs_dir: Path = EVALS_DIR / "runs") -> dict:
    path = Path(runs_dir) / label / "scorecard.json"
    if not path.exists():
        sys.exit(f"No scorecard at {path}. Run: python -m evals.harness --label {label}")
    sc = json.loads(path.read_text())
    if sc.get("schema_version", 1) < 2:
        sys.exit(f"{path} is an old-style scorecard. Rebuild it for free with: "
                 f"python -m evals.harness --label {label} --skip-run --skip-judge --split all")
    return sc


def verdict(a, b, direction: str, tol: float) -> str:
    if a is None or b is None:
        return "n/a"
    if direction == "info":
        return ""
    delta = b - a
    if abs(delta) <= tol + 1e-9:
        return "same"
    return "better" if (delta > 0) == (direction == "up") else "worse"


def _value(split: dict, key: str):
    if key in _RATES:
        runs = split.get("total_runs")
        return split.get(_RATES[key], 0) / runs if runs else None
    if key in _AT_LEAST:
        return _at_least(split, _AT_LEAST[key])
    return split.get(key)


def _shown(split: dict, key: str) -> str:
    if key in _RATES:
        return f"{split.get(_RATES[key], 0)}/{split['total_runs']}"
    v = _value(split, key)
    return "—" if v is None else str(v)


def _dist(split: dict) -> str:
    return "/".join(map(str, split["eval4_distribution"].values())) if split["eval4_judged"] else "—"


def warnings(a: dict, b: dict) -> list:
    out = []
    ra, rb = a["run"], b["run"]
    if ra["dataset"] != rb["dataset"]:
        out.append(f"Different datasets ({ra['dataset']} vs {rb['dataset']}): no metric is comparable.")
    if ra["analyzer_model"] != rb["analyzer_model"]:
        out.append(f"Different analyzer models ({ra['analyzer_model']} vs {rb['analyzer_model']}).")
    if ra.get("repeats") != rb.get("repeats"):
        out.append(f"Different repeats ({ra.get('repeats')} vs {rb.get('repeats')}): stability is averaged over "
                   f"different numbers of run pairs, so compare it loosely.")
    fa, fb = ra["analyzer_fingerprint"]["value"], rb["analyzer_fingerprint"]["value"]
    if fa and fa == fb:
        out.append("Same analyzer prompt in both: any difference is run-to-run noise.")
    ja, jb = a["judge"], b["judge"]
    has_judged = any(s["eval4_judged"] for s in a["splits"].values()) and \
        any(s["eval4_judged"] for s in b["splits"].values())
    if has_judged:
        if ja["model"] != jb["model"] or ja["fingerprint"] != jb["fingerprint"] or ja["fingerprint"] in (None, "mixed"):
            out.append(f"Judge differs (A: {ja['model']} {ja['fingerprint']}, B: {jb['model']} {jb['fingerprint']}). "
                       f"Judge metrics (marked *) can't be compared fairly: rescore both with the same judge.")
        if ja["repeats_judged"] != jb["repeats_judged"]:
            out.append(f"Judged different repeats (A: {ja['repeats_judged']}, B: {jb['repeats_judged']}).")
    for sc in (a, b):
        if sc["run"]["git"]["dirty"]:
            out.append(f"{sc['label']} ran with uncommitted changes, so its commit doesn't fully describe it.")
    return out


def compare(a: dict, b: dict, splits_wanted: tuple = ("dev",)) -> dict:
    """Rows per wanted split present in both scorecards, plus warnings."""
    judge_warned = any("Judge differs" in w for w in warnings(a, b))
    splits = {}
    for name in splits_wanted:
        if name not in a["splits"] or name not in b["splits"]:
            continue
        sa, sb = a["splits"][name], b["splits"][name]
        rows = []
        for key, label, direction, tol, is_judge in METRICS:
            va, vb = _value(sa, key), _value(sb, key)
            rows.append({
                "metric": label + (" *" if is_judge and judge_warned else ""),
                "a": _shown(sa, key), "b": _shown(sb, key),
                "delta": None if va is None or vb is None else round(vb - va, 3),
                "verdict": verdict(va, vb, direction, tol),
            })
        rows.append({"metric": "judge scores 0/1/2/3/4", "a": _dist(sa), "b": _dist(sb), "delta": None, "verdict": ""})
        splits[name] = rows
    ca, cb = a["cost"]["total_usd"], b["cost"]["total_usd"]
    cost = {"metric": "cost of the run ($)", "a": str(ca), "b": str(cb),
            "delta": None if ca is None or cb is None else round(cb - ca, 2), "verdict": ""}
    return {"warnings": warnings(a, b), "splits": splits, "cost": cost}


def _fmt_delta(row: dict) -> str:
    d = row["delta"]
    if d is None:
        return ""
    if "outputs" in row["metric"]:  # rates: show as percentage points of runs
        return f"{d * 100:+.1f}pp"
    return f"{d:+g}"


def render(a: dict, b: dict, splits_wanted: tuple = ("dev",)) -> str:
    result = compare(a, b, splits_wanted)
    lines = []
    for tag, sc in (("A", a), ("B", b)):
        r = sc["run"]
        lines.append(f"{tag}: {sc['label']:24} git {r['git']['sha']}{'-dirty' if r['git']['dirty'] else ''}  "
                     f"prompt {r['analyzer_fingerprint']['value']}  judge {sc['judge']['fingerprint']}")
    lines += [f"⚠ {w}" for w in result["warnings"]]
    if not result["splits"]:
        lines.append(f"Neither scorecard pair has {'/'.join(splits_wanted)}. Check --split.")
    for name, rows in result["splits"].items():
        lines.append(f"\n{name:30} {'A':>12} {'B':>12} {'Δ':>9}  verdict")
        for row in rows:
            lines.append(f"  {row['metric']:28} {row['a']:>12} {row['b']:>12} {_fmt_delta(row):>9}  {row['verdict']}")
    c = result["cost"]
    lines.append(f"\n  {c['metric']:28} {c['a']:>12} {c['b']:>12} {_fmt_delta(c):>9}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("label_a")
    parser.add_argument("label_b")
    parser.add_argument("--split", choices=["dev", "holdout", "all", "every"], default="dev",
                        help="dev by default; holdout only for the final check of a finished prompt")
    args = parser.parse_args()
    wanted = ("dev", "holdout", "all") if args.split == "every" else (args.split,)
    print(render(load(args.label_a), load(args.label_b), wanted))
