"""Where an app stands in a loop, and what the user does to it on the Activity tab.

An app is on the loop's list, queued (the agent suggested it), removed, declined,
or none of these. Each action moves one app and leaves the others alone, and
remembers where it was, so Undo can put it back even after other things on the
loop have changed. The functions take a loop dict (backend/storage.py) and
change it in place; the caller saves it.
"""


def place_of(loop: dict, app_id: str) -> dict:
    """Everything the loop says about this app."""
    state = loop["agent_state"]
    curated = [str(a) for a in loop["curated_apps"]]
    queue = state.get("apps_to_try_next", [])
    queued = next((i for i, a in enumerate(queue) if _id(a) == app_id), None)
    return {
        "listed": curated.index(app_id) if app_id in curated else None,
        "queued": queued,
        "suggestion": queue[queued] if queued is not None else None,
        "removed": app_id in state.get("excluded_apps", []),
        "declined": app_id in state.get("declined_apps", []),
        "streak": state.get("consecutive_low_signal", {}).get(app_id),
    }


def put(loop: dict, app_id: str, place: dict) -> None:
    """Move the app to `place`, out of wherever it is now."""
    state = loop["agent_state"]
    curated = [str(a) for a in loop["curated_apps"] if str(a) != app_id]
    if place["listed"] is not None:
        curated.insert(place["listed"], app_id)
    loop["curated_apps"] = curated

    queue = [a for a in state.get("apps_to_try_next", []) if _id(a) != app_id]
    if place["queued"] is not None:
        queue.insert(place["queued"], place["suggestion"])
    state["apps_to_try_next"] = queue

    for key, there in (("excluded_apps", place["removed"]), ("declined_apps", place["declined"])):
        others = [a for a in state.get(key, []) if a != app_id]
        state[key] = others + [app_id] if there else others

    streaks = state.setdefault("consecutive_low_signal", {})
    streaks.pop(app_id, None)
    if place["streak"] is not None:
        streaks[app_id] = place["streak"]


NOWHERE = {"listed": None, "queued": None, "suggestion": None, "removed": False, "declined": False, "streak": None}


def act(loop: dict, what: str, app_id: str) -> bool:
    """Do one of the user's actions. False if there was nothing to do."""
    now = place_of(loop, app_id)
    if what in ("added", "restored"):
        if now["listed"] is not None and not now["removed"]:
            return False
        put(loop, app_id, {**NOWHERE, "listed": len(loop["curated_apps"])})
    elif what == "removed":
        if now["removed"] and now["listed"] is None:
            return False
        put(loop, app_id, {**NOWHERE, "removed": True})
    elif what == "declined":
        if now["queued"] is None:
            return False
        put(loop, app_id, {**now, "queued": None, "suggestion": None, "declined": True})
    else:
        raise ValueError(f"Unknown action: {what}")
    return True


def _id(app) -> str:
    """A queued app is {"id", "name"}, or in older loops a bare id."""
    return str(app.get("id") if isinstance(app, dict) else app)
