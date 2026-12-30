"""Freeze the Eval 3 dataset: reviews the prefilter drops, plus a small control of reviews it keeps.

Every scraped review is stored (only the 1–3★ ones are used here) in raw_reviews, rejected or not. The stored
passed_prefilter flag reflects the rules at the time (runs before 2026-09-22 used a
50-word floor and 90 days), so this script re-applies the *current* rules instead,
with "now" set to the moment each review was scraped (its run_id).

A review is sampled into a stratum only when exactly one rule rejects it. That makes
each stratum a clean counterfactual: removing that one rule would have let those
reviews through. Reviews rejected by 2+ rules are counted in the manifest but not sampled.

Usage: python -m evals.prefilter_set [--version prefilter_v1]
"""
import argparse
import json
import random
import re
import hashlib
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from backend.appstore_scraper import NOISE_WORDS
from backend.storage import DB_PATH, get_connection

DATASETS_DIR = Path(__file__).parent / "datasets"
CONFIG_PATH = Path(__file__).parent.parent / "config.yaml"
SEED = 20260924
MIN_WORDS = 20  # mirrors prefilter_review(); tests/test_prefilter_eval.py checks they agree
# NOISE_WORDS grouped by the thing they complain about, so a rule can be narrowed per family.
NOISE_FAMILIES = {
    "ads": {"ad", "ads", "advertisement", "advertisements"},
    "bug": {"bug", "bugs", "buggy"},
    "crash": {"crash", "crashes", "crashed", "crashing"},
    "glitch": {"glitch", "glitches", "glitchy"},
}
# How many reviews to sample per stratum. The noise stratum is split evenly across families
# (10 each) so rare families like "crash" get enough labels to judge on their own.
SIZES = {"noise_word": 40, "too_short": 30, "too_old": 30, "passed": 20}
PER_APP_CAP = {"noise_word": 4, "too_short": 4, "too_old": 4, "passed": 3}


def noise_family(word: str) -> str:
    return next(f for f, words in NOISE_FAMILIES.items() if word in words)


def rejection_reasons(review: dict, now: datetime, max_age_days: int,
                      min_words: int = MIN_WORDS) -> tuple[list[str], list[str]]:
    """Same rules as backend.appstore_scraper.prefilter_review, but reports every rule
    that fires (not just the first) and which noise words matched."""
    reasons = []
    try:
        created = datetime.fromisoformat(review.get("post_created_at") or "")
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if created < now - timedelta(days=max_age_days):
            reasons.append("too_old")
    except ValueError:
        reasons.append("too_old")  # production drops unparseable dates too
    body = review.get("body") or ""
    if len(body.split()) < min_words:
        reasons.append("too_short")
    matched = sorted(set(re.findall(r"\b[a-z]+\b", body.lower())) & NOISE_WORDS)
    if matched:
        reasons.append("noise_word")
    return reasons, matched


def _age_days(review: dict, now: datetime):
    try:
        created = datetime.fromisoformat(review["post_created_at"])
    except (KeyError, ValueError):
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (now - created).days


def classify(rows: list[dict], max_age_days: int) -> list[dict]:
    """Annotate each raw review with its stratum under the current rules."""
    out = []
    for r in rows:
        now = datetime.fromisoformat(r["run_id"])
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        reasons, matched = rejection_reasons(r, now, max_age_days)
        stratum = "passed" if not reasons else reasons[0] if len(reasons) == 1 else "multiple"
        out.append({
            "id": "pf_" + hashlib.sha1(r["source_id"].encode()).hexdigest()[:8],
            "source_id": r["source_id"],
            "loop": r.get("loop_name"),
            "app": r["app_name"],
            "stars": r.get("star_rating"),
            "title": r.get("title") or "",
            "body": r.get("body") or "",
            "post_created_at": r.get("post_created_at"),
            "scraped_at": r["run_id"],
            "stratum": stratum,
            "reasons": reasons,
            "noise_words": matched,
            "noise_families": sorted({noise_family(w) for w in matched}),
            "word_count": len((r.get("body") or "").split()),
            "age_days": _age_days(r, now),
            "stored_passed_prefilter": bool(r.get("passed_prefilter")),
        })
    return out


def _pick(pool: list[dict], n: int, cap: int, rng: random.Random, taken: set, per_app: Counter) -> list[dict]:
    """Seeded random pick of up to n reviews, at most `cap` per app, skipping ones already taken."""
    pool = sorted(pool, key=lambda r: r["id"])  # stable order before shuffling
    rng.shuffle(pool)
    picked = []
    for r in pool:
        if len(picked) == n:
            break
        if r["id"] in taken or per_app[r["app"]] >= cap:
            continue
        picked.append(r)
        taken.add(r["id"])
        per_app[r["app"]] += 1
    return picked


def sample(classified: list[dict], sizes: dict = SIZES, caps: dict = PER_APP_CAP, seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    taken: set = set()
    chosen = []
    by_stratum = defaultdict(list)
    for r in classified:
        by_stratum[r["stratum"]].append(r)

    # Noise: an even share per family, then top up from any family if one runs short.
    noise_counts: Counter = Counter()
    per_family = sizes["noise_word"] // len(NOISE_FAMILIES)
    for fam in NOISE_FAMILIES:
        pool = [r for r in by_stratum["noise_word"] if fam in r["noise_families"]]
        chosen += _pick(pool, per_family, caps["noise_word"], rng, taken, noise_counts)
    short = sizes["noise_word"] - sum(1 for r in chosen if r["stratum"] == "noise_word")
    chosen += _pick(by_stratum["noise_word"], short, caps["noise_word"], rng, taken, noise_counts)

    for stratum in ("too_short", "too_old", "passed"):
        chosen += _pick(by_stratum[stratum], sizes[stratum], caps[stratum], rng, taken, Counter())

    rng.shuffle(chosen)  # the labeler sees rejected and passed reviews mixed together
    return chosen


def load_rows(db_path: Path) -> list[dict]:
    with get_connection(db_path) as conn:
        return [dict(r) for r in conn.execute("""
            SELECT r.source_id, r.app_name, r.title, r.body, r.star_rating, r.post_created_at,
                   r.run_id, r.passed_prefilter, l.name AS loop_name
            FROM raw_reviews r LEFT JOIN loops l ON l.id = r.loop_id
            WHERE COALESCE(r.star_rating, 1) <= 3
            ORDER BY r.id
        """)]


def freeze_prefilter_set(db_path: Path, out_dir: Path, max_age_days: int,
                         sizes: dict = SIZES, seed: int = SEED) -> dict:
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists. Frozen datasets are never overwritten; use a new version.")
    classified = classify(load_rows(db_path), max_age_days)
    reviews = sample(classified, sizes=sizes, seed=seed)

    population = Counter(r["stratum"] for r in classified)
    family_population = Counter(f for r in classified if r["stratum"] == "noise_word" for f in r["noise_families"])
    manifest = {
        "frozen_at": datetime.now(tz=timezone.utc).isoformat(),
        "seed": seed,
        "rules": {"max_age_days": max_age_days, "min_words": MIN_WORDS, "noise_words": sorted(NOISE_WORDS)},
        "note": "Rules re-applied at each review's scrape time. Strata hold reviews rejected by exactly one rule; "
                "'multiple' reviews are counted but not sampled. 'passed' is the control sample.",
        "population": {"total": len(classified), **dict(sorted(population.items()))},
        "noise_family_population": dict(sorted(family_population.items())),
        "sampled": dict(sorted(Counter(r["stratum"] for r in reviews).items())),
        "sampled_noise_families": dict(sorted(Counter(f for r in reviews if r["stratum"] == "noise_word"
                                                      for f in r["noise_families"]).items())),
        "sampled_loops": dict(sorted(Counter(r["loop"] or "no loop" for r in reviews).items())),
        "total": len(reviews),
    }
    out_dir.mkdir(parents=True)
    (out_dir / "reviews.json").write_text(json.dumps({"reviews": reviews}, indent=1, ensure_ascii=False))
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--version", default="prefilter_v1")
    args = parser.parse_args()
    max_age = (yaml.safe_load(CONFIG_PATH.read_text()) or {}).get("appstore", {}).get("max_age_days", 90)
    m = freeze_prefilter_set(DB_PATH, DATASETS_DIR / args.version, max_age)
    print(json.dumps({k: m[k] for k in ("population", "sampled", "sampled_noise_families", "sampled_loops")}, indent=1))
    print(f"Froze {m['total']} reviews → {DATASETS_DIR / args.version}")
