"""Eval 5: does Claude's potential match the user's?

Every rating made in the app is ground truth the moment it's saved: this reads
them straight from the database, so there is nothing to export first. The
harness adds the result to every scorecard. Free: no Claude calls.

It compares the user's level with the one Claude gave when the user rated it. So it says
how well the prompt that made those findings did. Whether a new prompt does
better takes scoring the same findings again, which costs money and isn't built.

The user sees Claude's level while rating, so a match counts
for a little less than one made blind.

Usage: python -m evals.level_agreement [--db ideas.db]
"""
import argparse
import sqlite3
from pathlib import Path

from backend.storage import DB_PATH, get_level_ratings

NAME = "Potential matches the user's ratings"
# Fewer than this and one rating moves the numbers by more than 3 points.
ENOUGH = 30


def _pct(n: int, of: int) -> float:
    return round(100 * n / of, 1)


def agreement(ratings: list[dict]) -> dict:
    """`ratings` are {"level", "claude_score"}. A finding Claude left unscored
    has nothing to compare."""
    pairs = [(r["level"], r["claude_score"]) for r in ratings if r["claude_score"] is not None]
    n = len(pairs)
    if not n:
        return {"n": 0}
    return {
        "n": n,
        "enough": n >= ENOUGH,
        "exact_pct": _pct(sum(user == claude for user, claude in pairs), n),
        "within_1_pct": _pct(sum(abs(user - claude) <= 1 for user, claude in pairs), n),
        "too_high": sum(claude > user for user, claude in pairs),
        "too_low": sum(claude < user for user, claude in pairs),
    }


def current(db_path: Path = DB_PATH) -> dict:
    """The eval as a scorecard holds it, on every rating there is by now."""
    try:
        # Asked first: connecting would make an empty database.
        ratings = [r["rating"] for r in get_level_ratings(db_path)] if Path(db_path).exists() else []
    except sqlite3.OperationalError:  # A database from before ratings.
        ratings = []
    result = agreement(ratings)
    if not result["n"]:
        return {"name": NAME, "status": "pending", "reason": "no ratings yet"}
    return {"name": NAME, "status": "ok", "result": result,
            "reason": None if result["enough"] else f"only {result['n']} ratings, {ENOUGH} make it steady"}


def line(result: dict) -> str:
    return (f"{result['n']} rated  same level {result['exact_pct']}%  within one {result['within_1_pct']}%  "
            f"Claude too high {result['too_high']}, too low {result['too_low']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--db", type=Path, default=DB_PATH)
    found = current(parser.parse_args().db)
    print(line(found["result"]) if found["status"] == "ok" else found["reason"])
    if found["status"] == "ok" and found["reason"]:
        print(found["reason"])
