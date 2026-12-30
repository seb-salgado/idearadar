"""Starts the runs of loops set to repeat.

Nothing about the timing lives in memory. Once a minute, check_due_loops reads
the database and works out from stored dates which loop is due, so restarting
the server or editing a loop can't move another loop's next run.
"""
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler

from backend import runs, storage
from backend.loop_setup import review_window
from backend.storage import get_current_run, get_last_run_starts, get_loops

INTERVAL_WEEKS = {
    "weekly": 1,
    "biweekly": 2,
    "monthly": 4,
}


def schedule_of(loop: dict) -> str:
    """How often a loop runs by itself, or "off". Anything it can't be counts as off."""
    interval = loop.get("schedule_interval")
    interval = "weekly" if interval is None else interval
    return interval if loop.get("schedule_enabled") and interval in INTERVAL_WEEKS else "off"


def keep_limits(loop: dict, fields: dict) -> dict:
    """The limits a loop has to save along with `fields`: with a schedule on, a
    later change of config.yaml may not make its runs dearer."""
    after = {**loop, **fields}
    return {"limits": review_window()} if schedule_of(after) != "off" and after.get("limits") is None else {}


STUCK_RUN_AFTER = runs.TIMEOUT
_scheduler = BackgroundScheduler()


def next_run_at(loop: dict, last_run_started: Optional[str]) -> Optional[datetime]:
    """When the loop runs next by itself, or None while its schedule is off.

    One interval after the latest of: the schedule being set, its last scheduled
    start, and its last run (so a run the user starts by hand counts too). A date in
    the past means the run was missed and starts at the next check.
    """
    schedule = schedule_of(loop)
    if schedule == "off":
        return None
    dates = [d for d in (loop.get("schedule_from"), last_run_started) if d]
    if not dates:
        return None
    return max(datetime.fromisoformat(d) for d in dates) + timedelta(weeks=INTERVAL_WEEKS[schedule])


def with_next_run(loops: list[dict], db_path: Optional[Path] = None) -> list[dict]:
    """The loops as the API returns them, each with its next_run_at (ISO or None)."""
    last_runs = get_last_run_starts(db_path)
    result = []
    for loop in loops:
        due = next_run_at(loop, last_runs.get(loop["id"]))
        result.append({**loop, "next_run_at": due.isoformat() if due else None})
    return result


def check_due_loops(db_path: Optional[Path] = None, now: Optional[datetime] = None) -> Optional[int]:
    """Start the run that has been due the longest, if any. Returns its loop id.

    Runs cost money, so at most one starts per check, and none while another run
    is going. A loop that missed several runs while the server was off gets one,
    not one per missed date: its countdown restarts when that run starts.
    A loop with schedule_enabled off never runs on its own: that is the
    permission guarantee.
    """
    now = now or datetime.now(tz=timezone.utc)
    runs.interrupt_stale(db_path, now)
    with storage.transaction(db_path) as conn:
        current = get_current_run(conn)
        if current and (current["state"] in runs.LIVE or
                        now - datetime.fromisoformat(current["started_at"]) < STUCK_RUN_AFTER):
            return None
        last_runs = get_last_run_starts(conn)
        due = []
        for loop in get_loops(conn):
            at = next_run_at(loop, last_runs.get(loop["id"]))
            if at and at <= now and loop["curated_apps"] and not loop["delete_requested_at"]:
                due.append((at, loop["id"]))
        if not due:
            return None
        _, loop_id = min(due)
        run_id = runs.reserve(conn, loop_id, trigger="schedule", now=now)
        conn.execute("UPDATE loops SET schedule_from=? WHERE id=?", (now.isoformat(), loop_id))
    runs.launch(run_id, db_path=db_path)
    return loop_id


def start(db_path: Optional[Path] = None) -> None:
    _scheduler.add_job(runs.interrupt_stale, "interval", seconds=10, args=[db_path],
                       id="interrupt_stale", replace_existing=True)
    _scheduler.add_job(check_due_loops, "interval", minutes=1, args=[db_path],
                       id="check_due_loops", replace_existing=True)
    if not _scheduler.running:
        _scheduler.start()


def get_scheduler():
    return _scheduler
