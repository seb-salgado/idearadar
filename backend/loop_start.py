"""Starting a new loop, the same way from a chat card and from the New loop dialog."""
from backend import runs, storage as s


def schedule_fields(value):
    if not value:
        return {}
    if value not in ("weekly", "biweekly", "monthly", "off"):
        raise runs.Refused("card_not_open")
    return dict(schedule_enabled=value != "off", schedule_interval=None if value == "off" else value)


def start_loop(conn, plan, *, trigger, price_usd, chat_id=None, card_id=None) -> tuple[int, str]:
    """Create the loop, note it in Activity and reserve its first run: all or nothing,
    in the caller's transaction. The caller launches the run after committing."""
    apps = plan["apps"]
    if len(apps) > s.MAX_APPS_PER_LOOP:
        raise runs.Refused("loop_full")
    loop_id = s.create_loop(dict(name=plan["name"], category=plan["category"], curated_apps=[a["id"] for a in apps],
        app_names={a["id"]: a["name"] for a in apps}, limits=plan["limits"],
        app_icons={a["id"]: a["icon_url"] for a in apps if a.get("icon_url")},
        **schedule_fields(plan["schedule"])), conn, saved_limits=plan["limits"])
    s.add_loop_event(loop_id, "created", chat_id=chat_id, db_path=conn)
    try:
        run_id = runs.reserve(conn, loop_id, trigger=trigger, chat_id=chat_id, card_id=card_id, price_usd=price_usd)
    except runs.Refused as refused:
        # The new loop is rolled back, so nobody may be sent to it.
        if refused.detail["loop_id"] == loop_id:
            refused.detail["loop_id"] = None
        raise
    return loop_id, run_id
