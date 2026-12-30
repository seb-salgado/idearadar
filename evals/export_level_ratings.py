"""Export the user's agree / disagree on findings to evals/labels/level_ratings_v1.json.

This is the ground truth for levels (2026-10-27, one per merged finding since
2026-12-21): what the user says each rated finding's opportunity potential is, next to
the level Claude gave it at rating time. Each is the finding the user saw at rating
time (kept with the rating, so a clean start doesn't lose it), with its apps, the
saved findings behind it and the full text of their reviews, so a later eval can
score the same ones again and be compared with the user.
Free: no Claude calls.

Levels are the dashboard's: 1 Very low ... 5 Very high, 0 not an opportunity.
The user sees Claude's level while rating, so these lean toward Claude; a blind
check of the judge needs a separate batch (evals plan, 2026-10-01).

Bump VERSION (a new file, the old one kept) when what a level means changes,
so scores against the old ground truth stay comparable.

Usage: python -m evals.export_level_ratings [--db ideas.db]
"""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from backend.storage import DB_PATH, get_connection, get_level_ratings, text_as_read

VERSION = "v1"
EVALS_DIR = Path(__file__).parent
OUT_PATH = EVALS_DIR / "labels" / f"level_ratings_{VERSION}.json"
LEVELS = {0: "Not an opportunity", 1: "Very low", 2: "Low", 3: "Medium", 4: "High", 5: "Very high"}


def _reviews(conn, finding_ids: list[int]) -> list[dict]:
    """The reviews these findings cite, once each, newest first."""
    marks = ", ".join("?" * len(finding_ids))
    return [dict(r) for r in conn.execute(
        f"SELECT DISTINCT r.source_id, r.star_rating, {text_as_read(conn)}, r.post_created_at "
        "FROM finding_reviews fr JOIN raw_reviews r ON r.source_id = fr.review_source_id "
        f"WHERE fr.finding_id IN ({marks}) ORDER BY r.post_created_at DESC, r.source_id", finding_ids)]


def export(db_path: Path) -> dict:
    rated = get_level_ratings(db_path)
    with get_connection(db_path) as conn:
        loop_names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM loops")}
        findings = [{"id": r["id"], "loop": loop_names.get(r["loop_id"]), "apps": r["apps"],
                     "name": r["name"], "description": r["description"],
                     "claude_rationale": r["rationale"], "finding_ids": r["finding_ids"],
                     "reviews": _reviews(conn, r["finding_ids"])} for r in rated]
    return {
        "version": VERSION,
        "exported_at": datetime.now(tz=timezone.utc).isoformat(),
        "db": str(db_path),
        "blind": False,  # the panel shows Claude's level while the user rates
        "levels": LEVELS,
        # Keyed by finding id: the user's verdict and level, and Claude's level at rating time.
        "ratings": {str(r["id"]): r["rating"] for r in rated},
        "findings": findings,
    }


def summary(data: dict) -> list[str]:
    """How often Claude's level (at rating time) was the user's, and the misses."""
    ratings = data["ratings"]
    if not ratings:
        return ["No rated findings yet."]
    names = {str(f["id"]): (", ".join(a["app_name"] for a in f["apps"]), f["name"]) for f in data["findings"]}
    agreed = sum(1 for r in ratings.values() if r["verdict"] == "agree")
    lines = [f"{len(ratings)} rated findings: Claude matched you on {agreed} ({agreed / len(ratings):.0%})."]
    misses = [(i, r) for i, r in ratings.items() if r["verdict"] == "disagree"]
    if misses:
        moves = Counter("too high" if (r["claude_score"] or 0) > r["level"] else "too low" for _, r in misses)
        lines.append(f"Misses: {moves['too high']} too high, {moves['too low']} too low.")
        for i, r in misses:
            apps, name = names[i]
            said = LEVELS.get(r["claude_score"], "Unscored")
            line = f"  {apps}: {name}. Claude {said}, you {LEVELS[r['level']]}"
            lines.append(line + (f". {r['note']}" if r["note"] else ""))
    return lines


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args()
    data = export(args.db)
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print("\n".join(summary(data)))
    print(f"→ {args.out}")
