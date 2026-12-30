"""Eval 6's exam: which reviews should survive the AI filter, in every category.

Freezes the exact batches of each watchlist's latest runs that have stored keep and
drop decisions, and draws a random sample of each app's reviews to label. The
decisions are saved in a separate file, and the sheet to label from never shows them.

    python -m evals.triage_set                     # build datasets/triage_v1 (free)
    python -m evals.triage_set --sheet Running     # print a category's reviews to label

A second set holds practice reviews for the kind of need the first set only has in its
held-out categories: a person, place or service outside the app lets the user down.
Those apps are in no watchlist, so their reviews come from Apple's public feed.

    python -m evals.triage_set --practice                    # fetch and freeze it (free)
    python -m evals.triage_set --dataset triage_places_v1 --sheet Parking
"""
import argparse
import json
import random
import re
from datetime import datetime, timezone
from pathlib import Path

from backend.appstore_scraper import choose_reviews, prefilter_review, scrape_app
from backend.storage import DB_PATH, get_connection, reviews_for_analysis, text_as_read
from evals.freeze_dataset import DATASETS_DIR, _slug

NAME = "triage_v1"
# The prompt is never tuned on these. Luggage storage is where the problem was first
# seen, so a general rule has to fix it without being written for it.
HOLDOUT = {"Luggage storage", "Budgeting apps", "Trip planning"}
SAMPLE = 18  # per app; smaller batches are labeled whole
SEED = 20261229
MAX_AGE_DAYS = 180
PRACTICE = "triage_places_v1"
# Three kinds of service, so a rule can't pass by learning one of them. All dev.
PRACTICE_APPS = [("Parking", "499097243", "SpotHero"), ("Parking", "595743376", "ParkWhiz"),
                 ("Food delivery", "719972451", "DoorDash"), ("Food delivery", "545599256", "Instacart"),
                 ("Pet sitting", "940734609", "Wag!")]
FIELDS = ("source_id", "title", "body", "star_rating", "post_created_at")


def batch_read(conn, run_id: str, app_id: str, cited: set) -> list[dict]:
    """The reviews Claude read for this app in this run. October's runs re-read older
    reviews and saved no list, so theirs is rebuilt, and refused unless it matches the
    run's own count and holds every review the decisions cite."""
    saved = [dict(r) for r in reviews_for_analysis(conn, run_id, app_id)]
    if saved:
        return saved
    passed = conn.execute("SELECT reviews_passed FROM run_app_results WHERE run_id=? AND app_id=?",
                          (run_id, app_id)).fetchone()
    seen, rebuilt = set(), []
    for r in conn.execute(f"SELECT source_id,{text_as_read(conn)},star_rating,post_created_at FROM raw_reviews "
                          "WHERE app_id=? AND run_id<=? ORDER BY post_created_at DESC, id DESC", (app_id, run_id)):
        if r["source_id"] not in seen and prefilter_review(dict(r), MAX_AGE_DAYS, now=datetime.fromisoformat(run_id)):
            seen.add(r["source_id"])
            rebuilt.append(dict(r))
    return rebuilt if passed and len(rebuilt) == passed[0] and cited <= seen else []


def pick(batch_id: str, ids: list[str], sample: int) -> list[str]:
    """A random sample to label, in batch order. The same batch always gives the same one."""
    picked = set(random.Random(f"{SEED}{batch_id}").sample(ids, min(sample, len(ids))))
    return [s for s in ids if s in picked]


def freeze(db_path: Path, out_dir: Path, holdout=HOLDOUT, sample: int = SAMPLE) -> dict:
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists. Frozen datasets are never overwritten; use a new version.")
    entries, batches, decided = [], [], {}
    with get_connection(db_path) as conn:
        picks = conn.execute("""
            SELECT t.loop_id, l.name, l.category, t.app_id, MAX(t.run_id) AS run_id
            FROM filter_themes t JOIN loops l ON l.id = t.loop_id
            GROUP BY t.loop_id, t.app_id ORDER BY l.name, t.app_id""").fetchall()
        for p in picks:
            themes = conn.execute("SELECT app_name, theme, verdict, review_source_ids FROM filter_themes "
                                  "WHERE loop_id=? AND run_id=? AND app_id=? ORDER BY id",
                                  (p["loop_id"], p["run_id"], p["app_id"])).fetchall()
            app = themes[0]["app_name"]
            cited = {s for t in themes for s in json.loads(t["review_source_ids"])}
            reviews = batch_read(conn, p["run_id"], p["app_id"], cited)
            if not reviews:
                print(f"  left out: {p['name']}, {app}: the reviews it read can't be rebuilt")
                continue
            batch_id = f"{_slug(p['name'])}__{_slug(app)}"
            ids = [r["source_id"] for r in reviews]
            to_label = pick(batch_id, ids, sample)
            split = "holdout" if p["name"] in holdout else "dev"
            batches.append({"id": batch_id, "split": split, "loop_name": p["name"], "app_name": app,
                            "category": p["category"], "app_id": p["app_id"], "run_id": p["run_id"],
                            "reviews": reviews, "to_label": to_label})
            decided[batch_id] = [{"theme": t["theme"], "verdict": t["verdict"],
                                  "review_indices": [ids.index(s) + 1 for s in json.loads(t["review_source_ids"]) if s in ids]}
                                 for t in themes]
            entries.append({"id": batch_id, "file": f"batches/{batch_id}.json", "split": split, "loop_name": p["name"],
                            "app_name": app, "app_id": p["app_id"], "reviews": len(reviews), "to_label": len(to_label)})
    manifest = _save(out_dir, entries, batches)
    (out_dir / "decided_in_the_app.json").write_text(json.dumps(decided, indent=1, ensure_ascii=False))
    return manifest


def freeze_practice(out_dir: Path, apps=PRACTICE_APPS, sample: int = SAMPLE, cap: int = 100) -> dict:
    """Fetch and freeze apps no watchlist follows, chosen the way a run chooses reviews."""
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists. Frozen datasets are never overwritten; use a new version.")
    now, entries, batches = datetime.now(tz=timezone.utc), [], []
    for category, app_id, app in apps:
        fetched = scrape_app(app_id, app, 0, category, cap, seen=set(), started_at=now, max_age_days=MAX_AGE_DAYS)
        chosen, why, _ = choose_reviews(fetched, set(), now, MAX_AGE_DAYS, cap)
        if not chosen:
            raise ValueError(f"No reviews for {app}: {why}")
        reviews = [{f: r[f] for f in FIELDS} for r in chosen]
        batch_id = f"{_slug(category)}__{_slug(app)}"
        to_label = pick(batch_id, [r["source_id"] for r in reviews], sample)
        batches.append({"id": batch_id, "split": "dev", "loop_name": category, "app_name": app, "category": category,
                        "app_id": app_id, "reviews": reviews, "to_label": to_label})
        entries.append({"id": batch_id, "file": f"batches/{batch_id}.json", "split": "dev", "loop_name": category,
                        "app_name": app, "app_id": app_id, "reviews": len(reviews), "to_label": len(to_label)})
    return _save(out_dir, entries, batches)


def _save(out_dir: Path, entries: list[dict], batches: list[dict]) -> dict:
    (out_dir / "batches").mkdir(parents=True)
    for batch in batches:
        (out_dir / "batches" / f"{batch['id']}.json").write_text(json.dumps(batch, indent=2, ensure_ascii=False))
    manifest = {"frozen_at": datetime.now(tz=timezone.utc).isoformat(), "max_age_days": MAX_AGE_DAYS,
                "total_reviews": sum(e["reviews"] for e in entries), "to_label": sum(e["to_label"] for e in entries),
                "batches": entries}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return manifest


def load(dataset_dir: Path) -> list[dict]:
    manifest = json.loads((dataset_dir / "manifest.json").read_text())
    return [json.loads((dataset_dir / b["file"]).read_text()) for b in manifest["batches"]]


def sheet(batches: list[dict], category: str) -> str:
    """The reviews to label, numbered as in their batch, without any decision."""
    lines = []
    for b in batches:
        if category.lower() in b["loop_name"].lower():
            lines.append(f"\n## {b['id']}")
            for i, r in enumerate(b["reviews"], 1):
                if r["source_id"] in b["to_label"]:
                    lines.append(f"[{i}] {r['title']} | " + re.sub(r"\s+", " ", r["body"]))
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sheet", metavar="CATEGORY")
    parser.add_argument("--dataset", default=NAME)
    parser.add_argument("--practice", action="store_true", help=f"fetch and freeze {PRACTICE}")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    args = parser.parse_args()
    if args.sheet is not None:  # "" prints every category
        print(sheet(load(DATASETS_DIR / args.dataset), args.sheet))
    else:
        m = freeze_practice(DATASETS_DIR / PRACTICE) if args.practice else freeze(args.db, DATASETS_DIR / NAME)
        for b in m["batches"]:
            print(f"  {b['split']:8} {b['to_label']:3} of {b['reviews']:3}  {b['id']}")
        print(f"{m['to_label']} reviews to label, {m['total_reviews']} in the batches")
