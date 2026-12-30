import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from tests.clicks import Clicks

import backend.storage as storage_module
from backend import scheduler
from backend.storage import (
    create_loop, create_run, finish_run, get_loop, init_db, init_findings_db, init_loops_db, init_runs_db,
    migrate_v2, update_loop,
)


@pytest.fixture
def db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    for init in (init_db, migrate_v2, init_findings_db, init_runs_db, init_loops_db):
        init(db_path)
    monkeypatch.setattr(storage_module, "DB_PATH", db_path)
    return db_path


@pytest.fixture(autouse=True)
def popen(no_real_agent):
    """No test may start a real run: they cost money."""
    commands = []
    no_real_agent.append(commands.append)
    return commands


@pytest.fixture
def client(db):
    from backend.api import app
    return Clicks(app)  # no `with`: the startup hook never runs


def ago(**kw) -> datetime:
    return datetime.now(tz=timezone.utc) - timedelta(**kw)


def repeating(name="A", interval="weekly", since=None) -> int:
    """A loop set to repeat, whose countdown started at `since` (default: now)."""
    loop_id = create_loop({"name": name, "category": "x", "curated_apps": ["1"], "schedule_enabled": True,
                           "schedule_interval": interval})
    if since:
        with sqlite3.connect(storage_module.DB_PATH) as conn:
            conn.execute("UPDATE loops SET schedule_from = ? WHERE id = ?", (since.isoformat(), loop_id))
    return loop_id


def next_run(loop_id):
    loop = scheduler.with_next_run([get_loop(loop_id)])[0]
    return loop["next_run_at"] and datetime.fromisoformat(loop["next_run_at"])


# --- When the next run is ---------------------------------------------------

@pytest.mark.parametrize("interval,days", [("weekly", 7), ("biweekly", 14), ("monthly", 28)])
def test_next_run_is_one_interval_after_the_schedule_was_set(db, interval, days):
    since = ago(days=2)
    assert next_run(repeating(interval=interval, since=since)) == since + timedelta(days=days)


def test_no_next_run_while_the_schedule_is_off(db):
    loop_id = create_loop({"name": "A", "category": "x"})
    create_run("r1", ago(days=3).isoformat(), loop_id=loop_id)
    assert next_run(loop_id) is None


def test_a_run_started_by_hand_counts(db):
    loop_id = repeating(since=ago(days=5))
    started = ago(days=1)
    create_run("r1", started.isoformat(), loop_id=loop_id)
    assert next_run(loop_id) == started + timedelta(days=7)


def test_turning_the_schedule_on_counts_from_now_not_from_an_old_run(db):
    loop_id = create_loop({"name": "A", "category": "x"})
    create_run("r1", ago(days=90).isoformat(), loop_id=loop_id)
    update_loop(loop_id, schedule_enabled=True, schedule_interval="weekly")
    assert next_run(loop_id) > ago(days=-6)


def test_only_a_changed_schedule_restarts_the_countdown(db):
    since = ago(days=10)
    loop_id = repeating(interval="monthly", since=since)
    update_loop(loop_id, schedule_enabled=True, schedule_interval="monthly")
    update_loop(loop_id, name="Renamed")
    assert next_run(loop_id) == since + timedelta(days=28)
    # Monthly to weekly on day 10 must not be "3 days late" and run at once.
    update_loop(loop_id, schedule_interval="weekly")
    assert next_run(loop_id) > ago(days=-6)


def test_turning_it_off_and_on_again_restarts_the_countdown(db):
    loop_id = repeating(since=ago(days=20))
    update_loop(loop_id, schedule_enabled=False)
    assert next_run(loop_id) is None
    update_loop(loop_id, schedule_enabled=True)
    assert next_run(loop_id) > ago(days=-6)


# --- Restarts and edits (the bug: both used to restart every countdown) ------

def test_api_next_run_survives_restarts_and_edits_to_other_loops(client, monkeypatch):
    a = client.post("/api/loops", json={"name": "A", "category": "x", "curated_apps": ["1"]}).json()["id"]
    b = client.post("/api/loops", json={"name": "B", "category": "y", "curated_apps": ["1"]}).json()["id"]
    c = client.post("/api/loops", json={"name": "C", "category": "z"}).json()["id"]
    on = client.patch(f"/api/loops/{a}", json={"schedule_enabled": True, "schedule_interval": "weekly"})
    before = on.json()["next_run_at"]
    assert datetime.fromisoformat(before) > ago(days=-6)

    def served():
        assert client.get(f"/api/loops/{a}").json()["next_run_at"] == before
        by_id = {loop["id"]: loop["next_run_at"] for loop in client.get("/api/loops").json()}
        assert by_id[a] == before
        return by_id

    assert served()[b] is None
    for _ in range(2):  # a restart: startup's migration, then a brand new in-memory scheduler
        init_loops_db(storage_module.DB_PATH)
        monkeypatch.setattr(scheduler, "_scheduler", BackgroundScheduler())
        scheduler.start()
        scheduler.get_scheduler().shutdown()
        served()
    client.patch(f"/api/loops/{b}", json={"schedule_enabled": True, "schedule_interval": "monthly"})
    client.post(f"/api/scheduler?loop_id={b}", json={"enabled": False, "interval": "weekly"})
    client.patch(f"/api/loops/{a}", json={"name": "A renamed"})
    client.delete(f"/api/loops/{c}")
    served()


def test_start_checks_every_minute_and_watches_heartbeats(monkeypatch, db):
    monkeypatch.setattr(scheduler, "_scheduler", BackgroundScheduler())
    scheduler.start()
    scheduler.start()
    jobs = scheduler.get_scheduler().get_jobs()
    scheduler.get_scheduler().shutdown()
    assert {j.id: j.trigger.interval for j in jobs} == {
        "check_due_loops": timedelta(minutes=1), "interrupt_stale": timedelta(seconds=10)}


# --- Starting runs ------------------------------------------------------------

def test_a_loop_that_is_off_never_runs(db, popen):
    """Permission guarantee: however late it would be, off means off."""
    loop_id = repeating(since=ago(days=400))
    update_loop(loop_id, schedule_enabled=False)
    create_loop({"name": "Never on", "category": "x"})
    assert scheduler.check_due_loops() is None
    assert popen == []


def test_nothing_starts_before_it_is_due(db, popen):
    repeating(since=ago(days=6, hours=23))
    assert scheduler.check_due_loops() is None
    assert popen == []


def test_a_due_loop_starts_once(db, popen):
    loop_id = repeating(since=ago(days=7, minutes=1))
    assert scheduler.check_due_loops() == loop_id
    current = storage_module.get_current_run()
    assert popen[0][1:] == ["-m", "backend.agent", "--run-id", current["run_id"]]
    # Even a worker that never writes anything has a committed reservation.
    assert scheduler.check_due_loops() is None
    assert len(popen) == 1
    assert next_run(loop_id) > ago(days=-6)


def test_many_missed_dates_become_one_run(db, popen):
    repeating(since=ago(days=70))
    for _ in range(5):
        scheduler.check_due_loops()
    assert len(popen) == 1


def test_missed_loops_run_one_at_a_time_most_late_first(db, popen):
    less_late = repeating("Less late", since=ago(days=8))
    most_late = repeating("Most late", since=ago(days=30))

    assert scheduler.check_due_loops() == most_late
    run_id = storage_module.get_current_run()["run_id"]
    assert scheduler.check_due_loops() is None      # r1 is still going
    finish_run(run_id, "done")
    assert scheduler.check_due_loops() == less_late
    assert len(popen) == 2


def test_a_run_stuck_as_running_does_not_block_forever(db, popen):
    other = create_loop({"name": "Killed mid-run", "category": "x"})
    create_run("r1", ago(hours=3).isoformat(), loop_id=other)
    loop_id = repeating(since=ago(days=8))
    assert scheduler.check_due_loops() == loop_id


def test_no_run_if_the_loop_changed_since_it_was_read(db):
    loop_id = repeating(since=ago(days=8))
    seen = get_loop(loop_id)["schedule_from"]
    now = ago().isoformat()
    assert storage_module.claim_scheduled_run(loop_id, seen, now) is True
    assert storage_module.claim_scheduled_run(loop_id, seen, now) is False   # already claimed
    update_loop(loop_id, schedule_enabled=False)
    assert storage_module.claim_scheduled_run(loop_id, now, now) is False    # turned off


# --- Upgrading an older database ------------------------------------------------

def test_upgrading_starts_no_run_and_counts_from_now(db, popen):
    on, off = repeating(), create_loop({"name": "Off", "category": "x"})
    create_run("r1", ago(days=90).isoformat(), loop_id=on)
    finish_run("r1", "done")
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE loops DROP COLUMN schedule_from")
    init_loops_db(db)
    assert next_run(on) > ago(days=-6)
    assert next_run(off) is None
    assert scheduler.check_due_loops() is None
    assert popen == []
