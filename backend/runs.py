"""One writer at a time for run transitions, never across a network call."""
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from backend import storage as s
from backend.loop_setup import price_of, review_window

log = logging.getLogger(__name__)
LIVE = ("starting", "running", "stopping")
LIVE_RUN = "SELECT * FROM runs WHERE state IN ('starting','running','stopping')"
STEPS = ("get_reviews", "read_reviews", "group_findings", "finish_up")
TIMEOUT = timedelta(minutes=1)
HEARTBEAT_SECONDS = 10
# A few beats missed: look whether the worker's process is still there.
QUIET = timedelta(seconds=30)
# How long a process that is there may go without a beat. Counted while the
# computer is awake, so after a night of sleep it still has these minutes.
SILENT_SECONDS = 5 * 60
# The heartbeat has a thread of its own, so it stops when the work itself gets
# nowhere for this long. The longest step is one Claude call: 3 tries of 10 minutes.
STUCK_SECONDS = 45 * 60
REGROUP_USD = .55


def now_utc():
    return datetime.now(timezone.utc)


def awake():
    """Seconds this computer has been awake since it started, the same in every process."""
    return time.clock_gettime(getattr(time, "CLOCK_UPTIME_RAW", time.CLOCK_MONOTONIC))


def process_began(pid):
    """When the process with this id started, or None when there is none. With the
    id it names one process, since the system gives ids out again."""
    out = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True,
                         timeout=5, env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.split(None, 1)
    # Z: it has ended, and only waits for its parent to notice.
    return out[1].strip() if len(out) == 2 and not out[0].startswith("Z") else None


class Refused(Exception):
    def __init__(self, code, loop_id=None, run_id=None, message=None, **extra):
        self.status, default = {
            "already_running": (409, "It's already running."),
            "another_run": (409, "Another watchlist is running."),
            "name_taken": (409, "A watchlist already has that name."),
            "loop_full": (409, "A watchlist can have at most 8 apps."),
            "card_outdated": (409, "The watchlist has changed since this plan."),
            "nothing_to_group": (422, "There are no findings left to sort."),
            "nothing_to_retry": (422, "There are no apps left to try again."),
            "card_not_open": (409, "This card is no longer open."),
            "loop_deleted": (410, "The watchlist was deleted."),
            "price_changed": (409, "The price has changed."),
            "invalid_price": (422, "Send the price that was shown."),
            "invalid_schedule": (422, "Choose weekly, biweekly or monthly."),
            "no_apps": (422, "There are no apps to read."),
            "invalid_limits": (422, "Choose a supported review period and review count."),
            "not_found": (404, "I couldn't find that."),
        }[code]
        self.detail = dict(code=code, message=message or default, loop_id=loop_id, run_id=run_id, **extra)


def row_for(conn, run_id):
    # Without a state it's a re-read script's row, still being written.
    row = conn.execute("SELECT * FROM runs WHERE run_id=? AND state IS NOT NULL", (run_id,)).fetchone()
    if not row:
        raise Refused("not_found", run_id=run_id)
    return dict(row)


def app_rows(conn, run_id):
    return [dict(a) for a in conn.execute(
        "SELECT * FROM run_app_results WHERE run_id=? AND legacy_duplicate=0 ORDER BY position,id", (run_id,))]


def cut_short_at(app, started_at, limits):
    """Where Apple's feed ended, when that was before the run's period did."""
    oldest = app["feed_oldest_at"]
    if app["feed_end"] != "limit" or not oldest or not limits:
        return None
    if limits["max_age_days"] is None:
        return oldest
    start = datetime.fromisoformat(started_at) - timedelta(days=limits["max_age_days"])
    return oldest if datetime.fromisoformat(oldest) > start else None


def serialize(conn, row):
    run = dict(row)
    legacy = bool(run["legacy"]) or not run["steps"]
    previous = conn.execute("""SELECT MAX(finished_at) FROM runs
        WHERE loop_id=? AND run_id<>? AND finished_at<=?""",
        (run["loop_id"], run["run_id"], run["started_at"])).fetchone()[0]
    saved = {k: json.loads(run[k]) if run[k] else None for k in ("steps", "limits", "result", "error")}
    apps = []
    for app in app_rows(conn, run["run_id"]):
        state = app["state"] or "not_recorded"
        missing = state == "not_recorded"
        apps.append(dict(app_id=app["app_id"], name=app["app_name"], icon_url=app["icon_url"],
                         state=state, reviews=None if missing else app["reviews"],
                         findings=None if missing else app["findings_count"],
                         partial=bool(app["partial"]),
                         oldest_review_at=app["oldest_review_at"], newest_review_at=app["newest_review_at"],
                         cut_short_at=cut_short_at(app, run["started_at"], saved["limits"]),
                         can_retry=bool(app["can_retry"])))
    if saved["result"]:
        saved["result"].setdefault("earlier_findings", None)
        saved["result"].update(still_offered(conn, run, saved["result"]))
    chat = dict(chat_id=run["chat_id"], card_id=run["card_id"]) if run["chat_id"] else None
    return dict(id=run["run_id"], loop_id=run["loop_id"], loop_name=run["loop_name"],
                trigger=run["trigger"], scope=run["scope"], chat=chat, retry_of=run["retry_of"],
                previous_run_at=previous, legacy=legacy, state=run["state"], step=run["step"],
                started_at=run["started_at"], ended_at=run.get("finished_at"), apps=apps, **saved)


def still_offered(conn, run, result):
    """What's left to do of a run's result, on the loop of today and after the runs since."""
    retry, regroup = result.get("retry"), result.get("regroup")
    retry = retry and retry_offer(conn, run["loop_id"], retry["app_ids"], run["started_at"], run["run_id"])
    # A retry sorts everything that waits too, so the two are never offered together.
    return dict(retry=retry, regroup=regroup if regroup and not retry and ungrouped(conn, run["loop_id"]) else None)


def retry_offer(conn, loop_id, app_ids, since=None, but=None):
    """The apps of these that are still in the loop and that no run after `since`
    (`but` this one) has read, and what reading them costs. None when none are left."""
    loop = s.get_loop(loop_id, conn)
    left = set(map(str, loop["curated_apps"])) if loop else set()
    if since:
        left -= {r[0] for r in conn.execute("""SELECT a.app_id FROM run_app_results a JOIN runs r ON r.run_id=a.run_id
            WHERE r.loop_id=? AND r.run_id IS NOT ? AND (r.started_at>? OR r.finished_at>?) AND a.legacy_duplicate=0
              AND a.state IN ('read','nothing_found','no_new_reviews','no_recent_reviews','nothing_usable')""",
            (loop_id, but, since, since))}
    ids = [a for a in app_ids if a in left]
    if not ids:
        return None
    limits = loop["limits"] or review_window()
    return dict(app_ids=ids, estimate_usd=price_of(len(ids), limits))


def shown_price(value):
    """The price a button showed, which every click that starts a run sends."""
    if type(value) not in (int, float) or not 0 <= value < float("inf"):
        raise Refused("invalid_price")
    return value


def get(run_id, db_path=None):
    with s.snapshot(db_path) as conn:
        return serialize(conn, row_for(conn, run_id))


def live(db_path=None):
    """The run going now, in any loop, or None."""
    with s.snapshot(db_path) as conn:
        row = conn.execute(LIVE_RUN).fetchone()
        return serialize(conn, row) if row else None


def of_loop(loop_id, db_path=None):
    """Every run of a loop, newest first."""
    with s.snapshot(db_path) as conn:
        require_loop(conn, loop_id)
        rows = conn.execute("""SELECT * FROM runs WHERE loop_id=? AND state IS NOT NULL
                               ORDER BY started_at DESC,id DESC""", (loop_id,)).fetchall()
        return [serialize(conn, row) for row in rows]


def ungrouped(conn, loop_id):
    return conn.execute(f"SELECT COUNT(*) FROM ({s._UNGROUPED_FINDING_IDS})", (loop_id,)).fetchone()[0]


def require_loop(conn, loop_id, *, deleting=False):
    loop = s.get_loop(loop_id, conn)
    if not loop:
        deleted = conn.execute("SELECT 1 FROM deleted_loops WHERE id=?", (loop_id,)).fetchone()
        raise Refused("loop_deleted" if deleted else "not_found", loop_id)
    if loop["delete_requested_at"] and not deleting:
        raise Refused("loop_deleted", loop_id)
    return loop


def reserve(conn, loop_id, *, trigger="button", app_ids=None, retry_of=None, regroup=False,
            chat_id=None, card_id=None, defaults=None, now=None, price_usd=None):
    """`price_usd` is what the button showed: a run that would cost more is refused.
    Only a start without a button, like the schedule's, has none."""
    loop = require_loop(conn, loop_id)
    current = s.get_current_run(conn)
    if current and (current["state"] in LIVE or
                    (now or now_utc()) - datetime.fromisoformat(current["started_at"]) < TIMEOUT):
        other = current["loop_id"]
        if other == loop_id:
            raise Refused("already_running", loop_id, current["run_id"])
        raise Refused("another_run", other, current["run_id"],
                      f"{current['loop_name']} is running. Start this when it's done.")

    ids = list(dict.fromkeys(map(str, loop["curated_apps"])))
    limits = loop["limits"] or defaults or review_window()
    scope = "full" if app_ids is None else "subset"
    if retry_of is not None:
        parent = row_for(conn, retry_of)
        if parent["loop_id"] != loop_id:
            raise Refused("not_found", loop_id, retry_of)
        if regroup:
            if not ungrouped(conn, loop_id):
                raise Refused("nothing_to_group", loop_id, retry_of)
            ids, scope = [], "regroup"
        else:
            if not parent["result"]:
                raise Refused("nothing_to_retry", loop_id, retry_of)
            result = json.loads(parent["result"])
            left = still_offered(conn, parent, result)
            allowed = (result["retry"] or {}).get("app_ids", [])
            missing = (left["retry"] or {}).get("app_ids", [])
            if app_ids is None:
                app_ids = allowed
            if not set(app_ids) <= set(allowed) or not set(app_ids) & set(missing):
                raise Refused("nothing_to_retry", loop_id, retry_of)
            # Never fewer or other apps than the button named.
            if not set(app_ids) <= set(missing):
                raise Refused("card_outdated", loop_id, retry_of, "Which apps are missing has changed since. Look again.")
            scope = "subset"
    if scope == "subset":
        if not retry_of and not set(app_ids) <= set(ids):
            raise Refused("no_apps", loop_id)
        ids = [a for a in ids if a in app_ids]
    if not ids and not regroup:
        raise Refused("nothing_to_retry" if retry_of else "no_apps", loop_id, retry_of)
    price = REGROUP_USD if regroup else price_of(len(ids), limits)
    if price_usd is not None and price > price_usd:
        raise Refused("price_changed", loop_id, price_usd=price)

    run_id = (now or now_utc()).isoformat()
    steps = [{"key": k, "state": "skipped" if regroup and k in STEPS[:2] else "waiting"} for k in STEPS]
    conn.execute("""INSERT INTO runs (run_id,started_at,heartbeat_at,status,state,loop_id,loop_name,
        run_category,trigger,scope,chat_id,card_id,retry_of,steps,limits,claude_was_called)
        VALUES (?,?,?,'running','starting',?,?,?,?,?,?,?,?,?,?,0)""",
        (run_id, run_id, run_id, loop_id, loop["name"], loop["category"], trigger, scope, chat_id,
         card_id, retry_of, json.dumps(steps), json.dumps(limits)))
    known = s.get_apps_db_info(conn, loop_id)
    for position, app_id in enumerate(ids):
        saved = known.get(app_id, {})
        name = loop["app_names"].get(app_id) or saved.get("app_name") or app_id
        icon = saved.get("icon_url") or loop["app_icons"].get(app_id)
        s.save_run_app_result(dict(run_id=run_id, loop_id=loop_id, app_id=app_id, app_name=name,
            position=position, icon_url=icon, status="waiting", state="waiting", reviews_scraped=0,
            reviews_passed=0, findings_count=0, error_message=None, scraped_at=run_id), conn=conn)
    return run_id


def spawn(run_id):
    return subprocess.Popen([sys.executable, "-m", "backend.agent", "--run-id", run_id])


def launch(run_id, worker=spawn, db_path=None):
    try:
        process = worker(run_id)
    except Exception:
        log.exception("Run %s couldn't start", run_id)
        with s.transaction(db_path) as conn:
            finish(conn, run_id, interrupted=True, code="launch_failed", message="The run couldn't start.")
        return
    if process:
        try:
            fields = worker_fields(process.pid)
            with s.transaction(db_path) as conn:
                conn.execute("UPDATE runs SET worker_pid=?,worker_began=?,heartbeat_awake=? WHERE run_id=? AND worker_pid IS NULL",
                             (*fields, run_id))
        except sqlite3.Error:    # The worker notes it itself too.
            log.exception("Couldn't note the process of run %s", run_id)


def worker_fields(pid):
    try:
        began = process_began(pid)
    except (OSError, subprocess.SubprocessError):
        began = None
    return pid, began, awake()


class Ended(Exception):
    """The worker lost the right to write."""


class Stopped(Exception):
    """Reached a boundary between apps or grouping batches."""


@contextmanager
def writing(run_id, *, boundary=False):
    with s.transaction() as conn:
        row = conn.execute("SELECT state FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not row or row["state"] not in LIVE:
            raise Ended()
        if boundary and row["state"] == "stopping":
            raise Stopped()
        progressed(run_id)
        yield conn


_progress = {}


def progressed(run_id):
    """The work of this process got further, so its heartbeat may go on."""
    _progress[run_id] = awake()


def check_stop(run_id):
    """Leave at once when Stop was pressed or the run was ended, without a write."""
    progressed(run_id)
    with s.connection() as conn:
        row = conn.execute("SELECT state FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if not row or row["state"] not in LIVE:
        raise Ended()
    if row["state"] == "stopping":
        raise Stopped()


def paid(conn, run_id):
    conn.execute("UPDATE runs SET claude_was_called=1 WHERE run_id=?", (run_id,))


def advance(run_id, key, previous="done"):
    with writing(run_id, boundary=True) as conn:
        row = row_for(conn, run_id)
        steps = json.loads(row["steps"])
        for step in steps:
            if step["state"] == "now":
                step["state"] = previous
            if step["key"] == key:
                step["state"] = "now"
            elif step["state"] == "waiting" and STEPS.index(step["key"]) < STEPS.index(key):
                step["state"] = "skipped"
        conn.execute("UPDATE runs SET state='running', step=?, steps=? WHERE run_id=?",
                     (key, json.dumps(steps), run_id))


def stop(conn, run_id):
    row = row_for(conn, run_id)
    if row["state"] in ("starting", "running"):
        steps = json.loads(row["steps"])
        key = row["step"] or next(st["key"] for st in steps if st["state"] == "waiting")
        for step in steps:
            if step["key"] == key:
                step["state"] = "now"
            elif step["state"] == "waiting" and STEPS.index(step["key"]) < STEPS.index(key):
                step["state"] = "skipped"
        conn.execute("UPDATE runs SET state='stopping',stop_requested_at=?,step=?,steps=? WHERE run_id=?",
                     (now_utc().isoformat(), key, json.dumps(steps), run_id))
    return get(run_id, conn)


def interrupt(conn, run_id, grouping=None):
    finish(conn, run_id, interrupted=True, grouping=grouping, code="interrupted", message="The run was cut short.")


def lost(run, now):
    """Whether nobody works on this live run any more. After sleep its last beat
    is old too, so what counts is whether its process is there."""
    silent = now - datetime.fromisoformat(run["heartbeat_at"])
    if silent < QUIET:
        return False
    if not run["worker_pid"]:
        return silent >= TIMEOUT
    try:
        began = process_began(run["worker_pid"])
        if not began or began != (run["worker_began"] or began):
            return True
    except (OSError, subprocess.SubprocessError):
        log.exception("Couldn't look for the process of run %s", run["run_id"])
    return awake() - run["heartbeat_awake"] >= SILENT_SECONDS


def interrupt_stale(db_path=None, now=None):
    """End the live run if its worker is gone or hangs."""
    def look(conn):
        row = conn.execute(LIVE_RUN).fetchone()
        return dict(row) if row else {}

    # Every poll comes here, so take the write lock only for a dead run.
    with s.connection(db_path) as conn:
        run = look(conn)
    if not run or not lost(run, now or now_utc()):
        return
    with s.transaction(db_path) as conn:
        # Not when it gave a sign of life in between.
        if all(look(conn).get(k) == run[k] for k in ("run_id", "heartbeat_at", "worker_pid")):
            interrupt(conn, run["run_id"])


@contextmanager
def heartbeat(run_id):
    done = threading.Event()
    progressed(run_id)

    def beat():
        while not done.wait(HEARTBEAT_SECONDS):
            if awake() - _progress[run_id] > STUCK_SECONDS:
                continue
            try:
                with s.transaction() as conn:
                    if not conn.execute(f"UPDATE runs SET heartbeat_at=?,heartbeat_awake=? WHERE run_id=? AND state IN {LIVE}",
                                        (now_utc().isoformat(), awake(), run_id)).rowcount:
                        return
            except sqlite3.Error:
                continue

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()
        _progress.pop(run_id, None)


def end_state(apps, scope, grouping, gaps, interrupted, stopped):
    if interrupted:
        return "interrupted"
    if stopped:
        return "stopped"
    if scope == "regroup":
        return "finished" if grouping == "done" else "failed"
    if all(a["state"] in ("empty", "fetch_failed", "read_failed", "not_reached") for a in apps):
        return "failed"
    if gaps or any(a["can_retry"] for a in apps):
        return "finished_with_gaps"
    return "finished"


def finish(conn, run_id, *, interrupted=False, code=None, message=None, grouping=None):
    row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if not row or row["state"] not in LIVE:
        return
    if message:
        s.append_run_log(run_id, message, conn)
    loop_id = row["loop_id"]
    stopped = row["state"] == "stopping"
    conn.execute("""UPDATE run_app_results SET state='not_reached',status='not_reached',can_retry=1,
        reviews=0,oldest_review_at=NULL,newest_review_at=NULL WHERE run_id=?
        AND state IN ('waiting','fetching','fetched','reading')""", (run_id,))
    apps = app_rows(conn, run_id)
    read = [a for a in apps if a["state"] in ("read", "nothing_found")]
    retry = [a["app_id"] for a in apps if a["can_retry"]]
    remaining = ungrouped(conn, loop_id)
    steps = json.loads(row["steps"])
    if not grouping:
        previous = steps[2]["state"]
        if previous in ("done", "failed"):
            grouping = previous
        else:
            grouping = "stopped" if remaining and (stopped or interrupted) else "skipped"
    state = end_state(apps, row["scope"], grouping, remaining or code, interrupted, stopped)
    for step in steps:
        if step["state"] == "now":
            step["state"] = "stopped" if stopped and not interrupted else "failed" if interrupted or code else "done"
        elif step["state"] == "waiting":
            step["state"] = "skipped"
    touched = {r[0] for r in conn.execute("""SELECT DISTINCT p.opportunity_id FROM app_people p
        JOIN app_people_findings pf ON pf.app_person_id=p.id JOIN findings f ON f.id=pf.finding_id
        WHERE p.loop_id=? AND (p.score IS NULL OR p.score<>0)
          AND (f.run_id=? OR f.id IN (SELECT value FROM json_each(?)))""",
        (loop_id, run_id, row["grouped_ids"]))}
    people = [p for p in s._people_view(conn, loop_id) if p["id"] in touched] if touched else []
    best = max(people, key=lambda p: p["score"] or 0, default=None)
    earlier = conn.execute("SELECT COUNT(*) FROM findings WHERE run_id<>? AND id IN (SELECT value FROM json_each(?))",
                           (run_id, row["grouped_ids"])).fetchone()[0]
    result = dict(apps_read=len(read), reviews_read=sum(a["reviews"] for a in read),
                  findings=sum(a["findings_count"] for a in read), earlier_findings=earlier, unmet_needs=len(people),
                  strongest=best["name"] if best else None, grouping=grouping,
                  claude_was_called=bool(row["claude_was_called"]), ungrouped_findings=remaining,
                  retry=retry_offer(conn, loop_id, retry),
                  regroup={"estimate_usd": REGROUP_USD} if remaining else None)
    failed_step = row["step"]
    if not code and (state == "failed" or steps[1]["state"] == "failed"):
        if row["scope"] == "regroup":
            failed_step, code, message = "group_findings", "grouping_failed", "I couldn't sort the findings."
        elif any(a["state"] == "read_failed" for a in apps):
            failed_step, code, message = "read_reviews", "read_failed", "I couldn't read any reviews."
        else:
            failed_step, code, message = "get_reviews", "fetch_failed", "I couldn't get reviews for any app."
        for step in steps:
            if step["key"] == failed_step:
                step["state"] = "failed"
    error = dict(code=code, message=message, step=failed_step) if code else None
    status = "error" if state in ("interrupted", "failed") else "done"
    conn.execute("""UPDATE runs SET state=?,status=?,finished_at=?,step=NULL,steps=?,result=?,error=?,
        reviews_scraped=?,reviews_passed=?,findings_count=?,error_message=? WHERE run_id=?""",
        (state, status, now_utc().isoformat(), json.dumps(steps), json.dumps(result),
         json.dumps(error) if error else None, sum(json.loads(row["fetched_by_app"] or "{}").values()),
         result["reviews_read"], result["findings"], message, run_id))
    conn.execute("UPDATE loops SET unread=1 WHERE id=?", (loop_id,))
    if row["chat_id"]:
        from backend.cards import add_result
        add_result(conn, get(run_id, conn))
    if s.get_loop(loop_id, conn)["delete_requested_at"]:
        delete(conn, loop_id)


def delete(conn, loop_id):
    from backend.cards import mark_deleted
    require_loop(conn, loop_id, deleting=True)
    mark_deleted(conn, loop_id)
    live = s.get_current_run(conn, loop_id)
    if live and live["state"] in LIVE:
        stop(conn, live["run_id"])
        conn.execute("UPDATE loops SET delete_requested_at=? WHERE id=?", (now_utc().isoformat(), loop_id))
        return live["run_id"]
    s.delete_loop(loop_id, conn)
