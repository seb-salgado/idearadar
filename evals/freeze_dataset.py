"""Freeze review batches from ideas.db into a fixed eval dataset.

An app's reviews are ordered by the positions saved for that run, across
all analysis batches. Legacy runs fall back to raw review order.

v2 and later are pooled instead (freeze_pooled_dataset): one batch per app in a
loop's app list, holding every stored review of that app that passes the current
prefilter as of one fixed date. That is what a full re-read of the stored reviews
sees, which is how the real findings were made on 2026-10-02.

Usage: python -m evals.freeze_dataset [--version v1]
       python -m evals.freeze_dataset --version v2 --pooled --as-of 2026-10-02T23:59:00+00:00
       python -m evals.freeze_dataset --halves-of v2
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from backend.appstore_scraper import prefilter_review
from backend.storage import DB_PATH, get_connection, reviews_for_analysis, text_as_read

DATASETS_DIR = Path(__file__).parent / "datasets"
MIN_REVIEWS = 8
# Hidden while tuning prompts, so a better score on them means real improvement,
# not a prompt that memorized the batches it was tuned on. One per loop where the
# loop has enough batches; none of these apps are rubric anchors.
HOLDOUT_APPS = {
    "Weather Underground: Local Map",
    "LumaFusion",
    "Reframe: Drink Less & Thrive",
}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def freeze_dataset(db_path: Path, out_dir: Path, min_reviews: int = MIN_REVIEWS,
                   holdout_apps: set[str] = HOLDOUT_APPS) -> dict:
    """Write one JSON file per batch plus manifest.json. Returns the manifest."""
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists. Frozen datasets are never overwritten; use a new version.")

    with get_connection(db_path) as conn:
        loops = {row["id"]: row for row in conn.execute("SELECT id, name, category FROM loops")}
        # Latest ok run per (loop, app) that had enough reviews to analyze.
        picks = conn.execute("""
            SELECT loop_id, app_name, app_id, MAX(run_id) AS run_id
            FROM run_app_results
            WHERE status = 'ok' AND reviews_passed >= ?
            GROUP BY loop_id, app_id
            ORDER BY loop_id, app_name
        """, (min_reviews,)).fetchall()

        batches = []
        for pick in picks:
            reviews = reviews_for_analysis(conn, pick["run_id"], pick["app_id"])
            if len(reviews) < min_reviews:
                continue  # run predates raw review storage; can't rebuild it

            findings = conn.execute("""
                SELECT need, description, evidence_quotes, frequency, opportunity_score,
                       opportunity_rationale, opportunity_signals
                FROM findings WHERE run_id = ? AND app_id = ? ORDER BY id
            """, (pick["run_id"], pick["app_id"])).fetchall()

            loop = loops.get(pick["loop_id"])
            batch_id = f"{_slug(loop['name'] if loop else 'no-loop')}__{_slug(pick['app_name'])}__{pick['run_id'][:10]}"
            if any(b["id"] == batch_id for b in batches):
                batch_id += f"__{pick['app_id']}"
            batches.append({
                "id": batch_id,
                "split": "holdout" if pick["app_name"] in holdout_apps else "dev",
                "loop_name": loop["name"] if loop else None,
                "category": loop["category"] if loop else None,
                "app_name": pick["app_name"],
                "app_id": pick["app_id"],
                "run_id": pick["run_id"],
                "reviews": [dict(r) for r in reviews],
                "original_findings": [
                    {**dict(f), "evidence_quotes": json.loads(f["evidence_quotes"])} for f in findings
                ],
            })

    (out_dir / "batches").mkdir(parents=True)
    for batch in batches:
        (out_dir / "batches" / f"{batch['id']}.json").write_text(json.dumps(batch, indent=2, ensure_ascii=False))

    manifest = {
        "frozen_at": datetime.now(tz=timezone.utc).isoformat(),
        "min_reviews": min_reviews,
        "total_reviews": sum(len(b["reviews"]) for b in batches),
        "batches": [
            {
                "id": b["id"], "file": f"batches/{b['id']}.json", "split": b["split"],
                "loop_name": b["loop_name"], "app_name": b["app_name"], "run_id": b["run_id"],
                "reviews": len(b["reviews"]), "original_findings": len(b["original_findings"]),
            }
            for b in batches
        ],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return manifest


def freeze_pooled_dataset(db_path: Path, out_dir: Path, as_of: str, max_age_days: int,
                          holdout_apps: set[str] = HOLDOUT_APPS) -> dict:
    """Write one JSON file per app plus manifest.json. Returns the manifest.

    Reviews are matched by app id, so an app the App Store renamed stays one batch.
    """
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists. Frozen datasets are never overwritten; use a new version.")
    now = datetime.fromisoformat(as_of)

    with get_connection(db_path) as conn:
        loops = conn.execute("SELECT id, name, category, curated_apps FROM loops ORDER BY id").fetchall()
        batches = []
        for loop in loops:
            for app_id in json.loads(loop["curated_apps"] or "[]"):
                rows = conn.execute(f"""
                    SELECT source_id, app_name, {text_as_read(conn)}, star_rating, post_created_at
                    FROM raw_reviews WHERE app_id = ? AND COALESCE(star_rating, 1) <= 3
                    ORDER BY post_created_at DESC, id DESC
                """, (app_id,)).fetchall()
                seen, reviews = set(), []
                for r in rows:
                    if r["source_id"] in seen or not prefilter_review(dict(r), max_age_days, now=now):
                        continue
                    seen.add(r["source_id"])
                    reviews.append({k: r[k] for k in ("source_id", "title", "body", "star_rating", "post_created_at")})
                if not reviews:
                    continue
                app_name = rows[0]["app_name"]  # newest review carries the current name
                findings = conn.execute("""
                    SELECT need, description, evidence_quotes, frequency, opportunity_score,
                           opportunity_rationale, opportunity_signals
                    FROM findings WHERE app_id = ? ORDER BY id
                """, (app_id,)).fetchall()
                batches.append({
                    "id": f"{_slug(loop['name'])}__{_slug(app_name)}",
                    "split": "holdout" if app_name in holdout_apps else "dev",
                    "loop_name": loop["name"],
                    "category": loop["category"],
                    "app_name": app_name,
                    "app_id": app_id,
                    "run_id": None,
                    "reviews": reviews,
                    "original_findings": [
                        {**dict(f), "evidence_quotes": json.loads(f["evidence_quotes"])} for f in findings
                    ],
                })

    (out_dir / "batches").mkdir(parents=True)
    for batch in batches:
        (out_dir / "batches" / f"{batch['id']}.json").write_text(json.dumps(batch, indent=2, ensure_ascii=False))

    manifest = {
        "frozen_at": datetime.now(tz=timezone.utc).isoformat(),
        "pooled": True,
        "as_of": as_of,
        "max_age_days": max_age_days,
        "total_reviews": sum(len(b["reviews"]) for b in batches),
        "batches": [
            {
                "id": b["id"], "file": f"batches/{b['id']}.json", "split": b["split"],
                "loop_name": b["loop_name"], "app_name": b["app_name"], "app_id": b["app_id"],
                "reviews": len(b["reviews"]), "original_findings": len(b["original_findings"]),
            }
            for b in batches
        ],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return manifest


def split_halves(src_dir: Path, first_dir: Path, second_dir: Path) -> tuple[dict, dict]:
    """Split each batch's reviews by date into two pretend runs: the older half,
    then the newer half. Tests Step B's matching across runs. Returns both manifests."""
    src_dir = Path(src_dir)
    for out in (first_dir, second_dir):
        if Path(out).exists():
            raise FileExistsError(f"{out} already exists. Frozen datasets are never overwritten.")
    manifest = json.loads((src_dir / "manifest.json").read_text())
    halves: tuple[list, list] = ([], [])
    for entry in manifest["batches"]:
        batch = json.loads((src_dir / entry["file"]).read_text())
        reviews = sorted(batch["reviews"], key=lambda r: r["post_created_at"])
        cut = len(reviews) // 2
        for half, part in zip(halves, (reviews[:cut], reviews[cut:])):
            if part:
                half.append({**batch, "reviews": part, "original_findings": []})
    manifests = []
    for number, (out, half) in enumerate(zip((first_dir, second_dir), halves), start=1):
        out = Path(out)
        (out / "batches").mkdir(parents=True)
        for b in half:
            (out / "batches" / f"{b['id']}.json").write_text(json.dumps(b, indent=2, ensure_ascii=False))
        m = {**{k: v for k, v in manifest.items() if k != "batches"},
             "frozen_at": datetime.now(tz=timezone.utc).isoformat(), "halves_of": src_dir.name, "half": number,
             "total_reviews": sum(len(b["reviews"]) for b in half),
             "batches": [{"id": b["id"], "file": f"batches/{b['id']}.json", "split": b["split"],
                          "loop_name": b.get("loop_name"), "app_name": b["app_name"], "app_id": b.get("app_id"),
                          "reviews": len(b["reviews"]), "original_findings": 0} for b in half]}
        (out / "manifest.json").write_text(json.dumps(m, indent=2, ensure_ascii=False))
        manifests.append(m)
    return manifests[0], manifests[1]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--version", default="v1")
    parser.add_argument("--pooled", action="store_true", help="every stored review per app (v2 and later)")
    parser.add_argument("--as-of", help="with --pooled: the date the prefilter is applied at (ISO, with timezone)")
    parser.add_argument("--max-age-days", type=int, default=180)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--halves-of", help="split this frozen dataset into <name>-run1 and <name>-run2")
    args = parser.parse_args()
    if args.halves_of:
        src = DATASETS_DIR / args.halves_of
        a, b = split_halves(src, DATASETS_DIR / f"{args.halves_of}-run1", DATASETS_DIR / f"{args.halves_of}-run2")
        print(f"Run 1: {a['total_reviews']} reviews in {len(a['batches'])} batches; "
              f"run 2: {b['total_reviews']} reviews in {len(b['batches'])} batches")
        raise SystemExit(0)
    if args.pooled:
        if not args.as_of:
            parser.error("--pooled needs --as-of, so the frozen set never depends on the day it's built")
        m = freeze_pooled_dataset(args.db, DATASETS_DIR / args.version, args.as_of, args.max_age_days)
    else:
        m = freeze_dataset(args.db, DATASETS_DIR / args.version)
    for b in m["batches"]:
        print(f"  {b['split']:8} {b['reviews']:3} reviews  {b['original_findings']} findings  {b['id']}")
    print(f"Froze {len(m['batches'])} batches, {m['total_reviews']} reviews → {DATASETS_DIR / args.version}")
