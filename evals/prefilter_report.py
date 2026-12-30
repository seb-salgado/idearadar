"""Eval 3 report: how much real signal does the rule-based prefilter throw away?

Reads the user's labels from evals/labels/prefilter_user_<v>.json as
{review_id: {"label": "yes"|"no", "note": str, "saw_claude": bool}} (export steps in
evals/import_labels.py) and, if present, Claude's pre-labels from prefilter_claude_<v>.json.

"Wrongly dropped rate" for a rule = share of reviews rejected by that rule alone that
The user says contain a real need. The control sample (reviews that passed) gives the base
rate, so a rule is judged by how its rate compares with what gets through.

Usage: python -m evals.prefilter_report [--version prefilter_v1]
"""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Optional

EVALS_DIR = Path(__file__).parent
REJECT_STRATA = ("noise_word", "too_short", "too_old")
# A rule drops needs at >= DROP_RATIO x the base rate: it is barely filtering, drop it.
# Below KEEP_RATIO x the base rate: it mostly removes noise, keep it. In between: borderline.
DROP_RATIO = 0.5
KEEP_RATIO = 0.25
MIN_N = 10        # fewer labels than this in a rule: no verdict
MIN_GROUP_N = 5   # fewer than this in a sub-group (a noise family, a length band): ignored for narrowing


def wilson(yes: int, n: int, z: float = 1.96) -> Optional[list]:
    """95% confidence interval for a proportion. Better than ±1.96·SE for small n and rates near 0."""
    if n == 0:
        return None
    p = yes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1)]


def rate(items: list, labels: dict) -> dict:
    labelled = [r for r in items if r["id"] in labels]
    yes = sum(labels[r["id"]]["label"] == "yes" for r in labelled)
    n = len(labelled)
    return {"n": n, "yes": yes, "pct": round(100 * yes / n, 1) if n else None, "ci95": wilson(yes, n)}


def _length_band(r):
    return "under 10 words" if r["word_count"] < 10 else "10-19 words"


def _age_band(r):
    return "180-365 days" if (r["age_days"] or 0) <= 365 else "over a year"


SUBGROUPS = {
    "noise_word": ("noise family", lambda r: r["noise_families"]),
    "too_short": ("length", lambda r: [_length_band(r)]),
    "too_old": ("age", lambda r: [_age_band(r)]),
}


# The verdict only measures lost signal. Each rule also saves something the labels can't see.
CAVEATS = {
    "noise_word": "Dropping it sends more bug/ad reviews to Claude; the prompt already tells it to skip those.",
    "too_short": "Short reviews cost few tokens, but 'drop' here more likely means lowering the floor than removing it.",
    "too_old": "Age isn't about signal quality: an old need may already be fixed. 'drop' means widen the window, "
               "weighed against staleness (the user can't tell from the text whether the app has since fixed it).",
}


def grouped(items: list, labels: dict, key) -> dict:
    groups = defaultdict(list)
    for r in items:
        for g in key(r):
            groups[g].append(r)
    return {g: rate(v, labels) for g, v in sorted(groups.items())}


def recommend(rule: dict, base_pct: Optional[float], subgroups: dict) -> dict:
    """keep / drop / narrow, from the rule's wrongly-dropped rate relative to the base rate."""
    if rule["n"] < MIN_N or base_pct is None:
        return {"verdict": "not enough labels", "why": f"needs {MIN_N}+ labels here and a labelled control sample"}
    base = max(base_pct, 1.0)  # avoid dividing by a 0% base rate

    def level(pct):
        return "high" if pct >= DROP_RATIO * base else "low" if pct < KEEP_RATIO * base else "mid"

    big = {g: s for g, s in subgroups.items() if s["n"] >= MIN_GROUP_N}
    highs = sorted(g for g, s in big.items() if level(s["pct"]) == "high")
    lows = sorted(g for g, s in big.items() if level(s["pct"]) == "low")
    ratio = f"{rule['pct']}% vs base {base_pct}%"
    if highs and lows:
        return {"verdict": "narrow", "why": f"{ratio}; loses real needs in {', '.join(highs)} "
                f"but mostly noise in {', '.join(lows)}", "stop_filtering": highs, "keep_filtering": lows}
    overall = level(rule["pct"])
    if overall == "high":
        return {"verdict": "drop", "why": f"{ratio}; drops real needs at {int(DROP_RATIO * 100)}%+ of the base rate"}
    if overall == "low":
        return {"verdict": "keep", "why": f"{ratio}; what it drops is mostly noise"}
    return {"verdict": "keep (borderline)", "why": f"{ratio}; between {int(KEEP_RATIO * 100)}% and "
            f"{int(DROP_RATIO * 100)}% of the base rate, and no sub-group stands out. More labels would settle it"}


def agreement(reviews: list, user: dict, claude: dict) -> dict:
    """Claude vs the user. Labels given after the user peeked at Claude's are counted apart,
    since seeing Claude's answer may have swayed them."""
    def stats(ids):
        n = len(ids)
        agree = sum(user[i]["label"] == claude[i]["label"] for i in ids)
        claude_yes_user_no = sum(claude[i]["label"] == "yes" and user[i]["label"] == "no" for i in ids)
        claude_no_user_yes = sum(claude[i]["label"] == "no" and user[i]["label"] == "yes" for i in ids)
        return {"n": n, "agree_pct": round(100 * agree / n, 1) if n else None,
                "claude_yes_user_no": claude_yes_user_no, "claude_no_user_yes": claude_no_user_yes}
    ids = [r["id"] for r in reviews if r["id"] in user and r["id"] in claude]
    return {"blind": stats([i for i in ids if not user[i].get("saw_claude")]),
            "peeked": stats([i for i in ids if user[i].get("saw_claude")])}


def summarize(reviews: list, population: dict, user: dict, claude: Optional[dict] = None) -> dict:
    by_stratum = defaultdict(list)
    for r in reviews:
        by_stratum[r["stratum"]].append(r)
    control = rate(by_stratum["passed"], user)

    rules = {}
    for s in REJECT_STRATA:
        items = by_stratum[s]
        name, key = SUBGROUPS[s]
        sub = grouped(items, user, key)
        rules[s] = {**rate(items, user), "by_" + name.replace(" ", "_"): sub,
                    "population": population.get(s, 0),
                    "recommendation": {**recommend(rate(items, user), control["pct"], sub), "caveat": CAVEATS[s]}}
        if rules[s]["pct"] is not None:
            rules[s]["est_real_needs_lost"] = round(population.get(s, 0) * rules[s]["pct"] / 100)
    rules["noise_word"]["by_word"] = grouped(by_stratum["noise_word"], user, lambda r: r["noise_words"])

    rejected = [r for s in REJECT_STRATA for r in by_stratum[s]]
    # The sample over-represents small strata on purpose, so the overall rate is re-weighted
    # by how many reviews each rule actually rejects.
    weighted = [(population.get(s, 0), rules[s]["pct"]) for s in REJECT_STRATA if rules[s]["pct"] is not None]
    total_pop = sum(w for w, _ in weighted)
    report = {
        "labelled": sum(r["id"] in user for r in reviews),
        "total": len(reviews),
        "unlabelled": [r["id"] for r in reviews if r["id"] not in user],
        "wrongly_dropped": {
            "sample": rate(rejected, user),
            "population_weighted_pct": round(sum(w * p for w, p in weighted) / total_pop, 1) if total_pop else None,
        },
        "control_base_rate": control,
        "rules": rules,
        "saw_claude": sum(bool(v.get("saw_claude")) for v in user.values()),
    }
    if claude:
        report["claude_agreement"] = agreement(reviews, user, claude)
        report["claude_only"] = {s: rate(by_stratum[s], claude) for s in (*REJECT_STRATA, "passed")}
    return report


def _print(report: dict):
    w = report["wrongly_dropped"]
    print(f"Labelled {report['labelled']}/{report['total']} (the user peeked at Claude on {report['saw_claude']})")
    print(f"Wrongly dropped: {w['sample']['pct']}% of sampled rejects, {w['population_weighted_pct']}% weighted")
    print(f"Control base rate: {report['control_base_rate']['pct']}% (n={report['control_base_rate']['n']})")
    for s in REJECT_STRATA:
        r = report["rules"][s]
        print(f"  {s:10} {r['pct']}% (n={r['n']}, CI {r['ci95']}) → {r['recommendation']['verdict']}: "
              f"{r['recommendation']['why']}")
    if "claude_agreement" in report:
        a = report["claude_agreement"]
        print(f"Claude agreement: blind {a['blind']['agree_pct']}% (n={a['blind']['n']}), "
              f"peeked {a['peeked']['agree_pct']}% (n={a['peeked']['n']})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--version", default="prefilter_v1")
    args = parser.parse_args()
    v = args.version.removeprefix("prefilter_")
    dataset = EVALS_DIR / "datasets" / args.version
    reviews = json.loads((dataset / "reviews.json").read_text())["reviews"]
    population = json.loads((dataset / "manifest.json").read_text())["population"]
    user = json.loads((EVALS_DIR / "labels" / f"prefilter_user_{v}.json").read_text())
    claude_path = EVALS_DIR / "labels" / f"prefilter_claude_{v}.json"
    claude = json.loads(claude_path.read_text())["labels"] if claude_path.exists() else None
    report = summarize(reviews, population, user, claude)
    out = EVALS_DIR / "runs" / "prefilter" / f"report_{v}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    _print(report)
    print(f"→ {out}")
