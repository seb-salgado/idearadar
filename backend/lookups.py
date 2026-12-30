"""What the chat assistant may look up: loops, their runs and findings, and the
App Store. Read-only, kept small because Claude pays to read it, and without a
database id in it, so none can be repeated to the user.
"""
import re
from datetime import date
from typing import Optional

import httpx

from backend import runs, storage as s
from backend.appstore_scraper import ITUNES_LOOKUP_URL, search_apps
from backend.countries import DEFAULT, countries_of, names_of
from backend.loop_setup import price_of, review_window
from backend.scheduler import schedule_of, with_next_run

MAX_RUNS = 3
MAX_FINDINGS = 8

NO_RECORD = "no record of what happened"

# What became of an app in a run, in the words of the run card.
OUTCOMES = {
    "waiting": "waiting", "fetching": "getting reviews", "fetched": "waiting",
    "reading": "reading {reviews} reviews",
    "read": "{findings} findings from {reviews} reviews",
    "nothing_found": "no unmet needs in {reviews} reviews",
    "no_new_reviews": "no new reviews, all were read in earlier runs",
    "no_recent_reviews": "no recent reviews found with the ratings it reads",
    "nothing_usable": "nothing usable in {reviews} reviews, all too short or about bugs or ads",
    "empty": "Apple returned no reviews, reason unknown",
    "fetch_failed": "couldn’t get reviews, Apple’s feed failed",
    "read_failed": "its reviews couldn’t be read",
    "not_reached": "not reached before the run ended",
    "not_recorded": NO_RECORD,
}


def full_run_price(loop: dict) -> float:
    limits = loop["limits"] or review_window()
    return price_of(len(set(loop["curated_apps"])), limits)


def loop_responses(loops: list[dict], conn) -> list[dict]:
    """The loops as every screen reads them."""
    latest, read, last = s.get_latest_runs(conn), s.get_read_apps(conn), s.get_last_outcomes(conn)
    out = []
    for loop in with_next_run(loops, conn):
        limits = loop["limits"] or review_window()
        apps = set(map(str, loop["curated_apps"]))
        out.append({**loop, "limits": limits, "latest_run": latest.get(loop["id"]),
                    "full_run_estimate_usd": full_run_price(loop),
                    "has_been_read": {a: (loop["id"], a) in read for a in apps},
                    "last_outcome": {a: last.get((loop["id"], a)) for a in apps}})
    return out


def listed_loops(conn) -> list[dict]:
    """Every loop but those being deleted: they're gone once the user confirms, even
    while their run is still stopping."""
    return loop_responses([loop for loop in s.get_loops(conn) if not loop["delete_requested_at"]], conn)


def loops_for_chat(conn) -> list[dict]:
    """The loops as backend/chat.py checks proposals against them."""
    out = []
    for loop in listed_loops(conn):
        known = s.get_apps_db_info(conn, loop["id"])
        latest = loop["latest_run"]
        last = runs.get(latest["id"], conn) if latest else {"apps": [], "legacy": False}
        ids = {a["app_id"] for a in last["apps"]}
        unread = {a["app_id"]: _outcome(a) for a in last["apps"] if a["can_retry"]}
        if last["legacy"]:
            unread.update({a: NO_RECORD for a in map(str, loop["curated_apps"]) if a not in ids})
        out.append({
            **{k: loop[k] for k in ("id", "name", "limits", "revision", "next_run_at", "has_been_read")},
            "category": loop["category"] or "",
            "schedule": schedule_of(loop),
            "latest_run": latest, "running": bool(latest and latest["state"] in runs.LIVE),
            "last_run_apps": list(ids), "failed": unread,
            "apps": [{"id": a, "name": loop["app_names"].get(a) or known.get(a, {}).get("app_name") or a,
                      "icon_url": known.get(a, {}).get("icon_url") or loop["app_icons"].get(a)}
                     for a in map(str, loop["curated_apps"])],
        })
    return out


def _reviews_per_app(limits: dict):
    return limits["max_reviews_per_app"] or "all"


def about_loop(loop: dict) -> dict:
    """A loop as Claude reads it, in every request. Its schedule and its last run
    are both spelled out, so neither has to be guessed from the other."""
    latest, read = loop.get("latest_run"), loop.get("has_been_read") or {}
    failed = {} if loop["running"] else loop.get("failed") or {}
    about = {
        "name": loop["name"], "category": loop["category"], "apps": [a["name"] for a in loop["apps"]],
        "schedule": loop["schedule"], "next_scheduled_run": (loop.get("next_run_at") or "")[:10],
        "last_run": f"started {latest['id'][:10]}, {latest['state'].replace('_', ' ')}" if latest else "never",
        "not_read_in_the_last_run": {a["name"]: failed[a["id"]] for a in loop["apps"] if a["id"] in failed},
        "other_apps_never_read": [a["name"] for a in loop["apps"]
                                  if latest and read.get(a["id"]) is False and a["id"] not in failed],
    }
    if loop.get("limits"):
        about.update(period_days=loop["limits"]["max_age_days"] or "all time", reviews_per_app=_reviews_per_app(loop["limits"]))
        if countries_of(loop["limits"]) != DEFAULT:
            about["app_store_countries"] = names_of(loop["limits"])
    return {k: v for k, v in about.items() if v or k == "apps"}


def _outcome(app: dict) -> str:
    text = OUTCOMES[app["state"]].format(**app)
    if app["oldest_review_at"]:
        text += f", dated {app['oldest_review_at'][:10]} to {app['newest_review_at'][:10]}"
    if app["partial"]:
        text += ", but some pages failed"
    return text + (", can be tried again" if app["can_retry"] else "")


def about_run(run: dict, names: Optional[dict] = None) -> dict:
    """A run (from the shared serializer) as Claude reads it."""
    names, result = names or {}, run["result"] or {}
    apps = {names.get(a["app_id"], a["name"]): _outcome(a) for a in run["apps"]}
    if run["legacy"]:
        # Older runs kept nothing about some apps. That isn't the same as an empty feed.
        recorded = {a["app_id"] for a in run["apps"]}
        apps.update({name: NO_RECORD for i, name in names.items() if i not in recorded})
    about = {
        "started": run["started_at"][:16].replace("T", " ") + " UTC",
        "state": run["state"].replace("_", " "),
        "read": {"subset": "only some of the loop's apps", "regroup": "nothing, it sorted earlier findings"}.get(run["scope"]),
        "apps": apps,
        "unmet_needs": result.get("unmet_needs"), "strongest": result.get("strongest"),
        "findings_not_sorted_yet": result.get("ungrouped_findings"),
        "problem": (run["error"] or {}).get("message"),
    }
    return {k: v for k, v in about.items() if v is not None and v != {}}


def runs_of(loop: dict) -> dict:
    names = {a["id"]: a["name"] for a in loop["apps"]}
    found = runs.of_loop(loop["id"])
    return {"runs_in_total": len(found), "newest_first": [about_run(r, names) for r in found[:MAX_RUNS]]}


def findings_of(loop: dict) -> dict:
    """The loop's unmet needs, best scored first, as the Findings table shows them."""
    names = {a["id"]: a["name"] for a in loop["apps"]}
    people = sorted(s.get_people(loop["id"]), key=lambda p: (-(p["score"] or 0), -p["review_count"]))
    return {"unmet_needs_in_total": len(people), "best_first": [{
        "need": p["name"], "about": (p["description"] or "")[:200], "score_of_5": p["score"], "reviews": p["review_count"],
        "apps": [names.get(a["app_id"], a["app_name"]) for a in p["apps"]],
    } for p in people[:MAX_FINDINGS]]}


def app_store(term: str) -> list[dict]:
    """App Store apps for a name, or the one behind an App Store link."""
    link = re.search(r"\bid(\d{6,})\b", term)
    if not link:
        return search_apps(term, limit=5)
    with httpx.Client(timeout=10) as client:
        response = client.get(ITUNES_LOOKUP_URL, params={"id": link[1]})
        response.raise_for_status()
    return [{"id": link[1], "name": r["trackName"], "maker": r.get("artistName"), "icon_url": r.get("artworkUrl100")}
            for r in response.json().get("results", []) if r.get("kind") == "software" and r.get("trackName")]


def today() -> str:
    return date.today().isoformat()
