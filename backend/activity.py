"""The Activity tab: what a loop's runs did and which apps it watches, in one
answer. Counts come from what the runs stored; only what they don't store is
read out of their logs, whose lines backend/agent.py writes.
"""
import json
import re
from pathlib import Path
from typing import Optional

from backend.storage import (
    MAX_APPS_PER_LOOP, get_apps_db_info, get_findings_by_run, get_loop_changes, get_loop_events,
    get_people, get_read_review_counts, get_reviews_naming, get_run_history, short_app_name,
)


def _number(pattern: str, log: str) -> Optional[int]:
    found = re.search(pattern, log)
    return int(found.group(1)) if found else None


def opening(notes: Optional[str]) -> Optional[str]:
    """The first sentence of the agent's notes, without their "Run summary:"
    label. The rest (about 900 words) goes app by app over what the page
    already shows."""
    if not notes or not notes.strip():
        return None
    first = re.sub(r"^\W*run\b[^:.\n]{0,40}:\W*", "", notes.strip(), flags=re.IGNORECASE).split("\n")[0].strip()
    return re.split(r"(?<=[.!?])\s+(?=[A-Z])", first, maxsplit=1)[0] or None


def grouping_of(log: str) -> dict:
    """How merging the run's findings by person went."""
    grouped = _number(r"Grouped (\d+) findings", log)
    problem = None
    if "on resume" in log:
        problem = "resumed"
    elif "Grouping paused" in log:
        problem = "paused"
    elif "Grouping failed" in log:
        problem = "failed"
    return {"grouped": grouped, "grouping_problem": problem}


def run_entry(run: dict, findings: Optional[list[dict]], names: dict[str, str]) -> dict:
    """One run as the page shows it. `findings` is None when what it found is no
    longer stored: then only the number it counted at the time is left. `names`
    are the loop's app names by id."""
    log = run["log"] or ""
    # None for a run that didn't record it per app (before 2026-12-20).
    fetched = json.loads(run["fetched_by_app"]) if run["fetched_by_app"] else None
    apps = []
    for a in run["apps"]:
        count = a["findings_count"] if findings is None else sum(
            a["app_id"] in [app["app_id"] for app in f["apps"]] for f in findings)
        apps.append({"app_id": a["app_id"], "name": a["app_name"],
                     "fetched": None if fetched is None else fetched.get(a["app_id"], 0),
                     "reviews": a["reviews_scraped"], "findings": count,
                     # Before merging, so these add up to the totals in the log.
                     "found": a["findings_count"], "failed": a["status"] == "error"})
    # An app whose reviews were all too old or too short has no result of its
    # own, but they're in the run's total.
    recorded = {a["app_id"] for a in apps}
    apps += [{"app_id": app_id, "name": names.get(app_id) or app_id, "fetched": count,
              "reviews": 0, "findings": 0, "found": 0, "failed": False}
             for app_id, count in (fetched or {}).items() if app_id not in recorded]
    apps.sort(key=lambda a: (-a["findings"], -a["reviews"], -(a["fetched"] or 0)))
    return {
        "run_id": run["run_id"],
        # A re-read went over stored reviews again: none of them are new.
        "kind": "reread" if log.startswith("Re-reading") else "scrape",
        "status": run["status"],
        "started_at": run["started_at"],
        "finished_at": run["finished_at"],
        "error_message": run["error_message"],
        "fetched": _number(r"(\d+) raw reviews fetched", log),
        "reviews": sum(a["reviews"] for a in apps),
        "findings_count": run["findings_count"] if findings is None else len(findings),
        "findings": findings or [],
        "apps": apps,
        **grouping_of(log),
        "notes": opening(run["notes"]),
        # As they were written: frontend/lib/activity.ts reads the steps out of them.
        "log_lines": [line for line in log.split("\n") if line.strip()],
    }


def reviews_naming(loop: dict, app: dict, db_path: Optional[Path] = None) -> list[dict]:
    """The reviews of the loop's apps that name a suggested one."""
    names = list(dict.fromkeys(n for n in (app.get("called"), short_app_name(app["name"])) if n))
    return get_reviews_naming([str(a) for a in loop["curated_apps"]], names, db_path)


def get_suggested_apps(loop: dict, db_path: Optional[Path] = None) -> list[dict]:
    """The apps the agent suggests, longest waiting first, with its reason (None
    when no review gave one) and the reviews that name the app,
    which are looked up here and not taken from the agent."""
    state = loop["agent_state"]
    watched = [str(a) for a in loop["curated_apps"]]
    skip = {*watched, *map(str, state.get("excluded_apps", []))}
    suggested = []
    for a in state.get("apps_to_try_next", []):
        a = a if isinstance(a, dict) else {"id": a}
        app_id = str(a["id"])
        if app_id in skip:
            continue
        name = a.get("name") or loop["app_names"].get(app_id) or app_id
        suggested.append({"app_id": app_id, "name": name, "reason": a.get("reason"),
                          "reviews": reviews_naming(loop, {**a, "name": name}, db_path)})
    return suggested


def get_activity(loop: dict, db_path: Optional[Path] = None) -> dict:
    loop_id, state = loop["id"], loop["agent_state"]
    found = get_findings_by_run(loop_id, db_path)
    known = get_apps_db_info(db_path, loop_id=loop_id)
    reviews = get_read_review_counts(loop_id, db_path)
    # A finding counts for every app it was found in.
    found_in = [a["app_id"] for p in get_people(loop_id, db_path) for a in p["apps"]]

    def app(app_id: str, name: Optional[str] = None) -> dict:
        info = known.get(app_id, {})
        return {"app_id": app_id, "name": info.get("app_name") or name or loop["app_names"].get(app_id) or app_id,
                "icon_url": info.get("icon_url"), "findings": found_in.count(app_id)}

    listed = [str(a) for a in loop["curated_apps"]]
    removed = [str(a) for a in state.get("excluded_apps", []) if str(a) not in listed]
    return {
        # The ones giving the most first.
        "apps": sorted(map(app, listed), key=lambda a: (-a["findings"], -reviews.get(a["app_id"], 0))),
        "removed": [app(a) for a in reversed(removed)],
        "app_limit": MAX_APPS_PER_LOOP,
        "changes": [{k: c[k] for k in ("id", "what", "app_id", "app_name", "at", "chat_id")}
                    for c in get_loop_changes(loop_id, db_path)],
        "events": get_loop_events(loop_id, db_path),
        "runs": [run_entry(r, found.get(r["run_id"]), loop["app_names"]) for r in get_run_history(loop_id, db_path)
                 if r["status"] != "running"],
    }
