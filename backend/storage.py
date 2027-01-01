import json
from contextlib import contextmanager, nullcontext
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from backend.loop_setup import LoopError, validate_limits

DB_PATH = Path("ideas.db")


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _add_columns(conn, table, columns):
    existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for name, kind in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    return existing


def startup_db(db_path=None):
    for step in (init_db, migrate_db, migrate_v2, init_findings_db, migrate_findings_v2,
                 init_runs_db, init_loops_db, migrate_loop_id_columns):
        step(db_path or DB_PATH)


def init_db(db_path: Path = DB_PATH):
    with get_connection(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ideas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT UNIQUE NOT NULL,
                platform TEXT NOT NULL,
                source_type TEXT NOT NULL,
                parent_title TEXT,
                title TEXT,
                body TEXT NOT NULL,
                url TEXT NOT NULL,
                channel TEXT,
                upvotes INTEGER DEFAULT 0,
                post_created_at TEXT NOT NULL,
                scraped_at TEXT NOT NULL,
                category TEXT,
                signal_strength TEXT,
                summary TEXT
            )
        """)


def migrate_db(db_path: Path = DB_PATH):
    """Migrate an existing Reddit-schema database to the platform-agnostic schema."""
    with get_connection(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(ideas)").fetchall()]
        if "reddit_id" not in cols:
            return
        conn.execute("""
            CREATE TABLE ideas_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT UNIQUE NOT NULL,
                platform TEXT NOT NULL,
                source_type TEXT NOT NULL,
                parent_title TEXT,
                title TEXT,
                body TEXT NOT NULL,
                url TEXT NOT NULL,
                channel TEXT,
                upvotes INTEGER DEFAULT 0,
                post_created_at TEXT NOT NULL,
                scraped_at TEXT NOT NULL,
                category TEXT,
                signal_strength TEXT,
                summary TEXT
            )
        """)
        conn.execute("""
            INSERT INTO ideas_new (
                id, source_id, platform, source_type, parent_title, title,
                body, url, channel, upvotes, post_created_at, scraped_at,
                category, signal_strength, summary
            )
            SELECT
                id, reddit_id, 'hackernews', source_type, parent_title, title,
                body, url,
                CASE WHEN subreddit = 'hackernews' THEN NULL ELSE subreddit END,
                upvotes, post_created_at, scraped_at,
                category, signal_strength, summary
            FROM ideas
        """)
        conn.execute("DROP TABLE ideas")
        conn.execute("ALTER TABLE ideas_new RENAME TO ideas")


def migrate_v2(db_path: Path = DB_PATH):
    """Add App Store review columns to the ideas table (v2 schema)."""
    new_cols = {
        "star_rating": "INTEGER",
        "theme": "TEXT",
        "app_rating_count": "INTEGER",
        "developer_reply_text": "TEXT",
        "developer_replied_at": "TEXT",
        "bookmarked": "INTEGER DEFAULT 0",
        "notes": "TEXT",
    }
    with get_connection(db_path) as conn:
        existing = [r[1] for r in conn.execute("PRAGMA table_info(ideas)").fetchall()]
        for col, col_type in new_cols.items():
            if col not in existing:
                # col and col_type come from the hardcoded new_cols dict above — safe to interpolate
                conn.execute(f"ALTER TABLE ideas ADD COLUMN {col} {col_type}")


def init_findings_db(db_path: Path = DB_PATH):
    with get_connection(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                app_id TEXT NOT NULL,
                domain TEXT NOT NULL,
                need TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence_quotes TEXT NOT NULL,
                frequency INTEGER NOT NULL,
                scraped_at TEXT NOT NULL,
                loop_id INTEGER,
                review_indices TEXT,
                opportunity_score INTEGER,
                opportunity_rationale TEXT,
                opportunity_signals TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS raw_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT UNIQUE NOT NULL,
                app_name TEXT,
                app_id TEXT,
                body TEXT,
                title TEXT,
                star_rating INTEGER,
                post_created_at TEXT,
                run_id TEXT,
                passed_prefilter INTEGER DEFAULT 0,
                country TEXT,
                english_title TEXT,
                english_body TEXT,
                loop_id INTEGER,
                awaiting_analysis INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS review_reads (
                loop_id INTEGER NOT NULL,
                source_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                PRIMARY KEY (loop_id, source_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS reads_by_run ON review_reads(run_id, position)")
        conn.execute("CREATE INDEX IF NOT EXISTS reads_by_source ON review_reads(source_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS raw_reviews_by_app ON raw_reviews(app_id, source_id)")
        # Which reviews each finding cites: one row per (finding, review). The
        # analyzer cites reviews by their [n] position in its batch; agent.py
        # turns those into raw_reviews.source_id before saving.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS finding_reviews (
                finding_id INTEGER NOT NULL,
                review_source_id TEXT NOT NULL,
                PRIMARY KEY (finding_id, review_source_id)
            )
        """)
        # Every theme the analyzer's first step (its "triage", the AI filter)
        # sorted, kept or rejected; the verdict (one of analyzer.TRIAGE_VERDICTS)
        # is the reason. Saved for the Insights tab.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS filter_themes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                loop_id INTEGER,
                app_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                theme TEXT NOT NULL,
                verdict TEXT NOT NULL,
                review_source_ids TEXT NOT NULL,
                scraped_at TEXT NOT NULL
            )
        """)
        # What runs found before a re-read replaced their findings, so the
        # Activity tab can still show each run's own. A table of its own, so
        # grouping, search, charts and the tables never pick them up. The id is
        # the finding's old one (findings never reuses an id); review_source_ids
        # is a JSON list.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS past_findings (
                finding_id INTEGER PRIMARY KEY,
                loop_id INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                app_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                need TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence_quotes TEXT NOT NULL,
                opportunity_score INTEGER,
                opportunity_rationale TEXT,
                opportunity_signals TEXT,
                review_source_ids TEXT NOT NULL,
                scraped_at TEXT NOT NULL
            )
        """)
    init_ratings_db(db_path)
    init_grouping_db(db_path)
    init_opportunity_ratings_db(db_path)


def migrate_findings_v2(db_path: Path = DB_PATH):
    """Add review_indices and the opportunity columns to an existing findings
    table, and awaiting_analysis to an existing raw_reviews table."""
    new_cols = {
        # JSON list of the [n] review numbers the analyzer cited, so the
        # opportunity judge can be shown exactly those reviews later.
        "review_indices": "TEXT",
        # Phase 8: the opportunity score (0-4, backend/prompts/opportunity_rubric.md)
        # and the signals behind it as JSON.
        "opportunity_score": "INTEGER",
        "opportunity_rationale": "TEXT",
        "opportunity_signals": "TEXT",
    }
    with get_connection(db_path) as conn:
        existing = [r[1] for r in conn.execute("PRAGMA table_info(findings)").fetchall()]
        for col, col_type in new_cols.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE findings ADD COLUMN {col} {col_type}")
        # Kept for older databases. Only review_reads establishes a read now.
        existing = [r[1] for r in conn.execute("PRAGMA table_info(raw_reviews)").fetchall()]
        if existing and "awaiting_analysis" not in existing:
            conn.execute("ALTER TABLE raw_reviews ADD COLUMN awaiting_analysis INTEGER DEFAULT 0")
        # The App Store it was written in. Null for the ones saved before 2026-12-29, all from the US.
        # english_title and english_body: only on reviews written in another language (backend/translator.py).
        for col in ("country", "english_title", "english_body"):
            if existing and col not in existing:
                conn.execute(f"ALTER TABLE raw_reviews ADD COLUMN {col} TEXT")


def init_runs_db(db_path: Path = DB_PATH):
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT UNIQUE NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                reviews_scraped INTEGER DEFAULT 0,
                reviews_passed INTEGER DEFAULT 0,
                findings_count INTEGER DEFAULT 0,
                error_message TEXT,
                log TEXT,
                loop_id INTEGER,
                notes TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS run_app_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                app_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                reviews_scraped INTEGER DEFAULT 0,
                reviews_passed INTEGER DEFAULT 0,
                findings_count INTEGER DEFAULT 0,
                status TEXT NOT NULL,
                error_message TEXT,
                scraped_at TEXT NOT NULL,
                loop_id INTEGER,
                icon_url TEXT
            )
        """)
        run_cols = _add_columns(conn, "runs", {
            "notes": "TEXT", "fetched_by_app": "TEXT", "finished_at": "TEXT",
            "loop_id": "INTEGER", "loop_name": "TEXT", "trigger": "TEXT", "scope": "TEXT",
            "state": "TEXT", "step": "TEXT", "steps": "TEXT", "limits": "TEXT",
            "chat_id": "INTEGER", "card_id": "TEXT", "retry_of": "TEXT",
            "worker_started_at": "TEXT", "grouped_ids": "TEXT", "run_category": "TEXT", "heartbeat_at": "TEXT",
            "worker_pid": "INTEGER", "worker_began": "TEXT", "heartbeat_awake": "REAL", "stop_requested_at": "TEXT", "claude_was_called": "INTEGER",
            "result": "TEXT", "error": "TEXT", "legacy": "INTEGER NOT NULL DEFAULT 0",
        })
        _add_columns(conn, "run_app_results", {
            "icon_url": "TEXT", "legacy_duplicate": "INTEGER NOT NULL DEFAULT 0",
            "loop_id": "INTEGER", "position": "INTEGER", "state": "TEXT", "reviews": "INTEGER",
            "partial": "INTEGER DEFAULT 0", "oldest_review_at": "TEXT", "newest_review_at": "TEXT",
            "can_retry": "INTEGER DEFAULT 0",
            # How far back Apple's feed went (any stars), and why fetching ended.
            "feed_oldest_at": "TEXT", "feed_end": "TEXT",
        })
        if "notes" not in run_cols:
            _backfill_run_notes(conn)
        if "legacy" not in run_cols:
            _backfill_runs(conn)
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_live_run ON runs((1)) "
                     "WHERE state IN ('starting','running','stopping')")
        conn.execute("CREATE INDEX IF NOT EXISTS runs_by_loop ON runs(loop_id, started_at)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS runs_by_chat ON runs(chat_id, card_id) "
                     "WHERE chat_id IS NOT NULL AND card_id IS NOT NULL")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS run_app_position ON run_app_results(run_id, position)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS run_app_id ON run_app_results(run_id, app_id) "
                     "WHERE legacy_duplicate=0")


def _backfill_runs(conn):
    # A worker from before the upgrade cannot still own the live slot.
    conn.execute("""UPDATE runs SET legacy=1, state=CASE status
                    WHEN 'done' THEN 'finished' WHEN 'error' THEN 'failed'
                    WHEN 'running' THEN 'interrupted' END""")
    conn.execute("""UPDATE run_app_results SET state=CASE
                    WHEN status='ok' AND findings_count>0 THEN 'read'
                    WHEN status='ok' THEN 'nothing_found'
                    WHEN status='error' THEN 'read_failed'
                    WHEN status='no_new_reviews' THEN status ELSE 'not_recorded' END,
                    reviews=CASE WHEN status='ok' THEN reviews_passed
                                 WHEN status='error' THEN reviews_scraped ELSE 0 END,
                    can_retry=(status='error')""")
    # Use only evidence tied to the run itself. The current loop can have
    # completely different apps. Keep any repeated old outcomes on disk.
    recorded = defaultdict(dict)
    for table in ("raw_reviews", "findings", "past_findings", "filter_themes"):
        if conn.execute(f"PRAGMA table_info({table})").fetchone():
            for run_id, app_id, name in conn.execute(
                    f"SELECT DISTINCT run_id,app_id,app_name FROM {table} WHERE app_id != ''"):
                recorded[run_id][app_id] = name or app_id
    for run in conn.execute("SELECT run_id, loop_id, started_at, fetched_by_app FROM runs"):
        run_id = run["run_id"]
        known = set()
        for row in conn.execute("SELECT id,app_id FROM run_app_results WHERE run_id=? ORDER BY id", (run_id,)):
            if row["app_id"] in known:
                conn.execute("UPDATE run_app_results SET legacy_duplicate=1 WHERE id=?", (row["id"],))
                continue
            conn.execute("UPDATE run_app_results SET position=? WHERE id=?", (len(known), row["id"]))
            known.add(row["app_id"])
        names = {a: a for a in json.loads(run["fetched_by_app"] or "{}")}
        names.update(recorded[run_id])
        for app_id, name in names.items():
            if app_id not in known:
                conn.execute("""INSERT INTO run_app_results
                    (run_id, loop_id, app_id, app_name, position, scraped_at, status, state,
                     reviews_scraped, reviews_passed, findings_count, reviews)
                    VALUES (?,?,?,?,?,?,'not_recorded','not_recorded',0,0,0,0)""",
                    (run_id, run["loop_id"], app_id, name, len(known), run["started_at"]))
                known.add(app_id)


def _backfill_reads(conn):
    # A passed review owned by a successful app, or direct evidence from a
    # finding/theme (including stored re-reads with no matching raw run id).
    conn.execute("""
        WITH evidence(loop_id,source_id,run_id,app_id,priority) AS (
            SELECT r.loop_id,r.source_id,r.run_id,r.app_id,0 FROM raw_reviews r
            JOIN run_app_results a ON a.run_id=r.run_id AND a.app_id=r.app_id AND a.loop_id=r.loop_id
            WHERE a.status='ok' AND a.reviews_passed>0 AND a.legacy_duplicate=0
              AND r.passed_prefilter=1 AND r.awaiting_analysis=0
            UNION ALL
            SELECT f.loop_id,c.review_source_id,f.run_id,f.app_id,1 FROM findings f
            JOIN finding_reviews c ON c.finding_id=f.id
            UNION ALL
            SELECT f.loop_id,j.value,f.run_id,f.app_id,1 FROM past_findings f,json_each(f.review_source_ids) j
            UNION ALL
            SELECT t.loop_id,j.value,t.run_id,t.app_id,1 FROM filter_themes t,json_each(t.review_source_ids) j
        ), ranked AS (
            SELECT e.*,r.id,ROW_NUMBER() OVER (
                PARTITION BY e.loop_id,e.source_id ORDER BY priority,e.run_id
            ) AS choice FROM evidence e JOIN raw_reviews r USING(source_id)
            WHERE e.loop_id IS NOT NULL AND e.run_id IS NOT NULL AND e.app_id=r.app_id
              AND NOT EXISTS (SELECT 1 FROM run_app_results a WHERE a.run_id=e.run_id
                              AND a.app_id=e.app_id AND a.status='error' AND a.legacy_duplicate=0)
        )
        INSERT OR IGNORE INTO review_reads(loop_id,source_id,run_id,position)
        SELECT loop_id,source_id,run_id,ROW_NUMBER() OVER (
            PARTITION BY loop_id,run_id,app_id ORDER BY id
        ) FROM ranked WHERE choice=1
    """)


def _backfill_run_notes(conn: sqlite3.Connection) -> None:
    """Until 2026-12 the agent's notes were kept only on the loop, the newest
    ones replacing the rest. Give them to the run that wrote them: the one that
    was going at last_run, when they were saved."""
    if "agent_state" not in {r[1] for r in conn.execute("PRAGMA table_info(loops)")}:
        return
    for loop_id, raw in conn.execute("SELECT id, agent_state FROM loops").fetchall():
        state = json.loads(raw) if raw else {}
        if state.get("observations") and state.get("last_run"):
            conn.execute("UPDATE runs SET notes = ? WHERE loop_id = ? AND started_at <= ? AND finished_at >= ?",
                         (state["observations"], loop_id, state["last_run"], state["last_run"]))


def save_run_fetched(run_id: str, counts: dict[str, int], db_path: Optional[Path] = None) -> None:
    """Keep how many reviews the App Store returned for each app (by app id),
    new or not. Runs before 2026-12-20 only logged the total."""
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        conn.execute("UPDATE runs SET fetched_by_app = ? WHERE run_id = ?", (json.dumps(counts), run_id))


def save_run_notes(run_id: str, notes: Optional[str], db_path: Optional[Path] = None) -> None:
    """Keep the notes the agent wrote at the end of this run."""
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        conn.execute("UPDATE runs SET notes = ? WHERE run_id = ?", (notes, run_id))


# ---------------------------------------------------------------------------
# Loops: each loop is one persistent research area (a "domain"), stored as a
# row. JSON-text columns hold the per-loop blobs (curated app id list, app-name
# map, and the agent's learning state) — SQLite has no list/dict type, so we
# serialize the whole blob with json.dumps and parse it back with json.loads.
# ---------------------------------------------------------------------------

LOOP_JSON_FIELDS = ("curated_apps", "app_names", "app_icons", "agent_state")
LOOP_UPDATE_FIELDS = {
    "name", "category", "schedule_enabled", "schedule_interval",
    *LOOP_JSON_FIELDS, "limits", "unread", "delete_requested_at",
}
LOOP_BOOL_FIELDS = ("schedule_enabled",)

# A loop lists at most this many apps, so a run's cost stays flat and its
# competitor set stays stable (decided 2026-10-02). Counts curated_apps only;
# removed and suggested apps don't count.
MAX_APPS_PER_LOOP = 8


def name_key(name):
    return name.strip().casefold()


def unique_loop_names(rows):
    """Oldest first. Reserve even names that occur later, e.g. an existing Foo 2."""
    reserved = {name_key(r["name"]) for r in rows}
    used = set()
    for row in rows:
        name = row["name"]
        if name_key(name) in used:
            number = 2
            while name_key(f"{name.strip()} {number}") in reserved:
                number += 1
            name = f"{name.strip()} {number}"
            reserved.add(name_key(name))
        used.add(name_key(name))
        yield row["id"], name


def init_loops_db(db_path: Path = DB_PATH):
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS loops (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT,
                schedule_enabled INTEGER DEFAULT 0,
                schedule_interval TEXT,
                curated_apps TEXT DEFAULT '[]',
                app_names TEXT DEFAULT '{}',
                agent_state TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                schedule_from TEXT
            )
        """)
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='deleted_loops'").fetchone():
            conn.execute("CREATE TABLE deleted_loops (id INTEGER PRIMARY KEY)")
            # Ids never come back, so one that was given out and is gone was deleted.
            conn.execute("""
                WITH RECURSIVE given(id) AS (
                    SELECT 1 UNION ALL SELECT id+1 FROM given
                    WHERE id < (SELECT seq FROM sqlite_sequence WHERE name='loops')
                )
                INSERT INTO deleted_loops SELECT id FROM given
                WHERE id <= (SELECT seq FROM sqlite_sequence WHERE name='loops')
                  AND id NOT IN (SELECT id FROM loops)
            """)
        columns = _add_columns(conn, "loops", {
            "limits": "TEXT", "app_icons": "TEXT", "revision": "INTEGER NOT NULL DEFAULT 1", "name_key": "TEXT",
            "delete_requested_at": "TEXT", "unread": "INTEGER NOT NULL DEFAULT 0",
        })
        if "name_key" not in columns:
            rows = conn.execute("SELECT id,name FROM loops ORDER BY created_at,id").fetchall()
            for loop_id, name in unique_loop_names(rows):
                conn.execute("UPDATE loops SET name=?, name_key=? WHERE id=?", (name, name_key(name), loop_id))
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS loop_names ON loops(name_key)")
        # When the countdown to the next scheduled run started (backend/scheduler.py).
        # Loops already repeating start counting now, so upgrading starts no run.
        if "schedule_from" not in columns:
            conn.execute("ALTER TABLE loops ADD COLUMN schedule_from TEXT")
            conn.execute("UPDATE loops SET schedule_from = ? WHERE schedule_enabled = 1",
                         (datetime.now(tz=timezone.utc).isoformat(),))
        # What the user changed about a loop's apps, for the Activity tab. `before`
        # is where the app was (loop_apps.place_of, as JSON), for Undo.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS loop_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loop_id INTEGER NOT NULL,
                what TEXT NOT NULL,
                app_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                at TEXT NOT NULL,
                before TEXT NOT NULL,
                chat_id INTEGER
            )
        """)
        # The chat a change was approved in, if any (2026-12-22).
        if "chat_id" not in [r[1] for r in conn.execute("PRAGMA table_info(loop_changes)").fetchall()]:
            conn.execute("ALTER TABLE loop_changes ADD COLUMN chat_id INTEGER")
        # What the user did to a loop besides its apps: schedule, name, category, and
        # what they started in a chat (created, run).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS loop_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loop_id INTEGER NOT NULL,
                what TEXT NOT NULL,
                value TEXT,
                at TEXT NOT NULL,
                chat_id INTEGER
            )
        """)
        # Chats belong to no loop. AUTOINCREMENT, so a deleted chat's id never
        # comes back and an old link can't open another chat.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                turns TEXT NOT NULL
            )
        """)
        _add_columns(conn, "chats", {"unread": "INTEGER NOT NULL DEFAULT 0"})


def create_chat(title: str, turns: list[dict], db_path: Optional[Path] = None) -> int:
    with connection(db_path) as conn:
        return conn.execute("INSERT INTO chats (title, updated_at, turns) VALUES (?, ?, ?)",
                            (title, datetime.now(tz=timezone.utc).isoformat(), json.dumps(turns))).lastrowid


def get_chats(db_path: Optional[Path] = None) -> list[dict]:
    """Every chat with its turns, the one last written in first."""
    with connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM chats ORDER BY updated_at DESC, id DESC").fetchall()
    return [{**dict(r), "unread": bool(r["unread"]), "turns": json.loads(r["turns"])} for r in rows]


def get_chat(chat_id: int, db_path: Optional[Path] = None) -> Optional[dict]:
    with connection(db_path) as conn:
        row = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
    return {**dict(row), "unread": bool(row["unread"]), "turns": json.loads(row["turns"])} if row else None


def save_chat(chat: dict, written: bool = False, db_path: Optional[Path] = None) -> None:
    """Save a chat's title and turns. `written`: the user wrote in it just now, which
    moves it to the top of the list."""
    updated_at = datetime.now(tz=timezone.utc).isoformat() if written else chat["updated_at"]
    with connection(db_path) as conn:
        conn.execute("UPDATE chats SET title = ?, updated_at = ?, turns = ? WHERE id = ?",
                     (chat["title"], updated_at, json.dumps(chat["turns"]), chat["id"]))


def delete_chat(chat_id: int, db_path: Optional[Path] = None) -> None:
    """Delete a chat. The loops it made or changed stay, and so does what they
    say about it."""
    with get_connection(db_path or DB_PATH) as conn:
        if "chat_id" in {r[1] for r in conn.execute("PRAGMA table_info(runs)")}:
            conn.execute("UPDATE runs SET chat_id=NULL, card_id=NULL WHERE chat_id=?", (chat_id,))
        conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))


def add_loop_event(loop_id: int, what: str, value: Optional[str] = None, chat_id: Optional[int] = None,
                   db_path: Optional[Path] = None) -> None:
    """Remember something the user did: what is schedule, name, category, run or created."""
    with connection(db_path) as conn:
        conn.execute("INSERT INTO loop_events (loop_id, what, value, at, chat_id) VALUES (?, ?, ?, ?, ?)",
                     (loop_id, what, value, datetime.now(tz=timezone.utc).isoformat(), chat_id))


def get_loop_events(loop_id: int, db_path: Optional[Path] = None) -> list[dict]:
    with get_connection(db_path or DB_PATH) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, what, value, at, chat_id FROM loop_events WHERE loop_id = ? ORDER BY id DESC", (loop_id,))]


def add_loop_change(loop_id: int, what: str, app_id: str, app_name: str, before: dict,
                    db_path: Optional[Path] = None, chat_id: Optional[int] = None) -> int:
    """Remember a change the user made: what is added, restored, removed or declined."""
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        return conn.execute(
            "INSERT INTO loop_changes (loop_id, what, app_id, app_name, at, before, chat_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (loop_id, what, app_id, app_name, datetime.now(tz=timezone.utc).isoformat(), json.dumps(before), chat_id),
        ).lastrowid


def get_loop_changes(loop_id: int, db_path: Optional[Path] = None) -> list[dict]:
    """The loop's changes, newest first."""
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM loop_changes WHERE loop_id = ? ORDER BY id DESC", (loop_id,)).fetchall()
    return [{**dict(r), "before": json.loads(r["before"])} for r in rows]


def delete_loop_change(change_id: int, db_path: Optional[Path] = None) -> None:
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        conn.execute("DELETE FROM loop_changes WHERE id = ?", (change_id,))


def migrate_loop_id_columns(db_path: Path = DB_PATH):
    """Finish the per-loop migration once both findings and runs are initialized."""
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for table in ("findings", "raw_reviews", "runs", "run_app_results"):
            existing = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
            if existing and "loop_id" not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN loop_id INTEGER")

        # All parts of the old schema are available now. Create the read
        # index in the same transaction so the evidence scan runs only once.
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {"review_reads", "run_app_results"} <= tables and "reads_by_loop_run" not in {
                r[1] for r in conn.execute("PRAGMA index_list(review_reads)")}:
            _backfill_reads(conn)
            conn.execute("CREATE INDEX reads_by_loop_run ON review_reads(loop_id, run_id)")


def _row_to_loop(row: sqlite3.Row) -> dict:
    loop = dict(row)
    loop.pop("is_active", None)  # retired, keep the original column on disk
    loop["limits"] = json.loads(loop["limits"]) if loop["limits"] else None
    loop["unread"] = bool(loop["unread"])
    for field in LOOP_JSON_FIELDS:
        raw = loop.get(field)
        loop[field] = json.loads(raw) if raw else ([] if field == "curated_apps" else {})
    return loop


@contextmanager
def transaction(db_path=None):
    """Serialize a read/modify/write. Pass the connection to helpers to join it."""
    if isinstance(db_path, sqlite3.Connection):
        yield db_path
        return
    try:
        with get_connection(db_path or DB_PATH) as conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
    except sqlite3.IntegrityError as exc:
        if "loops.name_key" in str(exc):
            raise LoopError("name_taken") from exc
        raise


def _limits_json(limits, saved=None):
    if limits is None:
        return None
    validate_limits(limits, saved=saved)
    return json.dumps(limits)


def create_loop(loop: dict, db_path: Optional[Path] = None, *, saved_limits=None) -> int:
    if db_path is None:
        db_path = DB_PATH
    created_at = loop.get("created_at") or datetime.now(tz=timezone.utc).isoformat()
    with transaction(db_path) as conn:
        cursor = conn.execute("""
            INSERT INTO loops (
                name, category, schedule_enabled, schedule_interval,
                curated_apps, app_names, app_icons, agent_state, created_at, schedule_from, name_key, limits
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            loop["name"],
            loop.get("category"),
            1 if loop.get("schedule_enabled") else 0,
            loop.get("schedule_interval"),
            json.dumps(loop.get("curated_apps", [])),
            json.dumps(loop.get("app_names", {})),
            json.dumps(loop.get("app_icons", {})),
            json.dumps(loop.get("agent_state", {})),
            created_at,
            datetime.now(tz=timezone.utc).isoformat() if loop.get("schedule_enabled") else None,
            name_key(loop["name"]), _limits_json(loop.get("limits"), saved_limits),
        ))
        return cursor.lastrowid


def get_loop(loop_id: int, db_path: Optional[Path] = None) -> Optional[dict]:
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        row = conn.execute("SELECT * FROM loops WHERE id = ?", (loop_id,)).fetchone()
    return _row_to_loop(row) if row else None


def get_loops(db_path: Optional[Path] = None) -> list[dict]:
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM loops ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return [_row_to_loop(r) for r in rows]


def update_loop(loop_id: int, db_path: Optional[Path] = None, *, saved_limits=None, **fields) -> None:
    """Change some of a loop's fields. Turning its schedule on, or picking another
    interval, restarts the countdown to its next run; saving the same schedule
    again doesn't."""
    if db_path is None:
        db_path = DB_PATH
    if not fields:
        return
    with transaction(db_path) as conn:
        row = conn.execute("SELECT * FROM loops WHERE id=?", (loop_id,)).fetchone()
        if row is None:
            return
        old = _row_to_loop(row)
        sets, params = [], []
        for key, value in fields.items():
            if key not in LOOP_UPDATE_FIELDS:
                raise ValueError(f"Unknown loop field: {key}")
            if key == "name":
                sets.append("name_key = ?")
                params.append(name_key(value))
            if key == "limits":
                value = _limits_json(value, saved_limits or old["limits"])
            elif key in LOOP_JSON_FIELDS:
                value = json.dumps(value)
            elif key in LOOP_BOOL_FIELDS:
                value = 1 if value else 0
            sets.append(f"{key} = ?")
            params.append(value)
        config = fields.keys() - {"agent_state", "unread", "delete_requested_at"}
        changed = any(fields[k] != old[k] for k in config)
        state = fields.get("agent_state", old["agent_state"])
        if changed or any(state.get(k, []) != old["agent_state"].get(k, [])
                          for k in ("excluded_apps", "declined_apps")):
            sets.append("revision = revision + 1")
        if "schedule_enabled" in fields or "schedule_interval" in fields:
            new = {**old, **fields}
            if new["schedule_enabled"] and (
                not old["schedule_enabled"]
                or (new["schedule_interval"] or "weekly") != (old["schedule_interval"] or "weekly")
            ):
                sets.append("schedule_from = ?")
                params.append(datetime.now(tz=timezone.utc).isoformat())
        conn.execute(f"UPDATE loops SET {', '.join(sets)} WHERE id = ?", [*params, loop_id])


def claim_scheduled_run(loop_id: int, schedule_from: Optional[str], now: str,
                        db_path: Optional[Path] = None) -> bool:
    """Restart a due loop's countdown at `now`, just before its run starts.
    `schedule_from` is the value the caller read. False if it has changed since
    or the schedule was turned off, so the caller must not start the run."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "UPDATE loops SET schedule_from = ? "
            "WHERE id = ? AND schedule_enabled = 1 AND schedule_from IS ?",
            (now, loop_id, schedule_from),
        )
        return cursor.rowcount == 1


def delete_loop(loop_id: int, db_path: Optional[Path] = None) -> None:
    """Delete a loop and everything it produced: rows, opportunities, findings,
    reviews, runs. The user's ratings are ground truth for the evals, so they stay,
    and so do rated findings (get_rated_findings joins them) and the reviews
    they cite. A review another loop's finding cites stays too (source_id is
    unique, so two loops watching one app share it)."""
    if db_path is None:
        db_path = DB_PATH
    unrated = ("SELECT id FROM findings WHERE loop_id = ? "
               "AND id NOT IN (SELECT finding_id FROM finding_ratings)")
    with transaction(db_path) as conn:
        reset_grouping(loop_id, conn)
        conn.execute(f"DELETE FROM finding_reviews WHERE finding_id IN ({unrated})", (loop_id,))
        conn.execute(f"DELETE FROM findings WHERE id IN ({unrated})", (loop_id,))
        conn.execute("DELETE FROM past_findings WHERE loop_id = ?", (loop_id,))
        conn.execute("DELETE FROM review_reads WHERE loop_id = ?", (loop_id,))
        for table in ("filter_themes", "run_app_results", "runs", "loop_changes", "loop_events"):
            conn.execute(f"DELETE FROM {table} WHERE loop_id = ?", (loop_id,))
        conn.execute("INSERT OR IGNORE INTO deleted_loops SELECT id FROM loops WHERE id=?", (loop_id,))
        conn.execute("DELETE FROM loops WHERE id = ?", (loop_id,))
        conn.execute("""
            DELETE FROM raw_reviews WHERE loop_id IS NOT NULL AND loop_id NOT IN (SELECT id FROM loops)
            AND source_id NOT IN (SELECT source_id FROM review_reads)
            AND source_id NOT IN (SELECT review_source_id FROM finding_reviews)
            AND source_id NOT IN (SELECT value FROM past_findings,json_each(review_source_ids) WHERE value IS NOT NULL)
            AND source_id NOT IN (SELECT value FROM filter_themes,json_each(review_source_ids) WHERE value IS NOT NULL)
        """)


def get_first_loop(db_path: Optional[Path] = None) -> Optional[dict]:
    """The oldest loop: the default when a caller names none."""
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        row = conn.execute("SELECT * FROM loops ORDER BY id LIMIT 1").fetchone()
    return _row_to_loop(row) if row else None


def create_run(run_id: str, started_at: str, db_path: Optional[Path] = None,
               loop_id: Optional[int] = None, limits: Optional[dict] = None,
               loop_name: Optional[str] = None) -> None:
    with get_connection(db_path or DB_PATH) as conn:
        conn.execute(
            "INSERT INTO runs (run_id, started_at, status, loop_id, limits, loop_name) "
            "VALUES (?, ?, 'running', ?, ?, ?)",
            (run_id, started_at, loop_id, json.dumps(limits) if limits else None, loop_name),
        )


def append_run_log(run_id: str, line: str, db_path: Optional[Path] = None) -> None:
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        conn.execute(
            "UPDATE runs SET log = COALESCE(log, '') || ? WHERE run_id = ?",
            (line + "\n", run_id),
        )


def finish_run(
    run_id: str,
    status: str,
    reviews_scraped: int = 0,
    reviews_passed: int = 0,
    findings_count: int = 0,
    finished_at: Optional[str] = None,
    error_message: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> None:
    if db_path is None:
        db_path = DB_PATH
    if finished_at is None:
        finished_at = datetime.now(tz=timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """UPDATE runs
               SET status = ?, state = ?, finished_at = ?, reviews_scraped = ?,
                   reviews_passed = ?, findings_count = ?, error_message = ?
               WHERE run_id = ?""",
            (status, "finished" if status == "done" else "failed", finished_at, reviews_scraped, reviews_passed,
             findings_count, error_message, run_id),
        )


def connection(db_path=None):
    if isinstance(db_path, sqlite3.Connection):
        return nullcontext(db_path)
    return get_connection(db_path or DB_PATH)


@contextmanager
def snapshot(db_path=None):
    """Several reads of one moment. Never takes the write lock."""
    with connection(db_path) as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        yield conn


def analysis_transaction(db_path=None, conn=None):
    """Join the caller's transaction, or commit a standalone write."""
    return nullcontext(conn) if conn is not None else get_connection(db_path or DB_PATH)


def save_run_app_result(result: dict, db_path: Optional[Path] = None, *, conn=None) -> None:
    with analysis_transaction(db_path, conn) as conn:
        conn.execute("""
            INSERT INTO run_app_results (
                run_id, app_id, app_name, reviews_scraped, reviews_passed,
                findings_count, status, error_message, scraped_at, loop_id, icon_url,
                position, state, reviews, partial, oldest_review_at, newest_review_at, can_retry,
                feed_oldest_at, feed_end
            ) VALUES (
                :run_id, :app_id, :app_name, :reviews_scraped, :reviews_passed,
                :findings_count, :status, :error_message, :scraped_at, :loop_id, :icon_url,
                :position, :state, :reviews, :partial, :oldest_review_at, :newest_review_at, :can_retry OR :partial,
                :feed_oldest_at, :feed_end
            ) ON CONFLICT(run_id, app_id) WHERE legacy_duplicate=0 DO UPDATE SET
                app_name=excluded.app_name, icon_url=COALESCE(excluded.icon_url,icon_url),
                reviews_scraped=excluded.reviews_scraped, reviews_passed=excluded.reviews_passed,
                findings_count=excluded.findings_count, status=excluded.status,
                error_message=excluded.error_message, state=excluded.state, reviews=excluded.reviews,
                oldest_review_at=excluded.oldest_review_at, newest_review_at=excluded.newest_review_at,
                partial=partial OR excluded.partial, can_retry=excluded.can_retry OR partial OR excluded.partial,
                feed_oldest_at=COALESCE(excluded.feed_oldest_at,feed_oldest_at),
                feed_end=COALESCE(excluded.feed_end,feed_end)
        """, {"loop_id": None, "icon_url": None, "position": None, "state": None,
              "reviews": result["reviews_scraped"], "partial": False, "oldest_review_at": None,
              "newest_review_at": None, "can_retry": False, "feed_oldest_at": None, "feed_end": None, **result})


def _as_shown(run: dict) -> dict:
    """A run whose worker died before runs had states still says "running" in its row."""
    if run["status"] == "running" and run.get("state") == "interrupted":
        run.update(status="error", error_message=run["error_message"] or "The run was cut short.")
    return run


def get_runs(limit: int = 20, db_path: Optional[Path] = None,
             loop_id: Optional[int] = None) -> list[dict]:
    if db_path is None:
        db_path = DB_PATH
    query = """SELECT id, run_id, started_at, finished_at, status, reviews_scraped,
                      reviews_passed, findings_count, error_message, state
               FROM runs WHERE 1=1"""
    params: list = []
    if loop_id is not None:
        query += " AND loop_id = ?"
        params.append(loop_id)
    query += " ORDER BY started_at DESC LIMIT ?"
    params.append(limit)
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    shown = [_as_shown(dict(r)) for r in rows]
    return [{k: v for k, v in run.items() if k != "state"} for run in shown]


def get_last_run_starts(db_path: Optional[Path] = None) -> dict[int, str]:
    """When each loop's latest run started, however it was started or ended."""
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        rows = conn.execute("SELECT loop_id, MAX(started_at) FROM runs "
                            "WHERE loop_id IS NOT NULL AND (scope IS NULL OR scope='full') GROUP BY loop_id").fetchall()
    return {loop_id: started_at for loop_id, started_at in rows}


def get_latest_runs(db_path: Optional[Path] = None) -> dict[int, dict]:
    """Each loop's newest run, as {"id", "state"}."""
    with connection(db_path) as conn:
        rows = conn.execute("SELECT loop_id,run_id,state FROM runs WHERE state IS NOT NULL "
                            "ORDER BY started_at,id").fetchall()
    return {r["loop_id"]: {"id": r["run_id"], "state": r["state"]} for r in rows}


def get_current_run(db_path: Optional[Path] = None,
                    loop_id: Optional[int] = None) -> Optional[dict]:
    if db_path is None:
        db_path = DB_PATH
    query = "SELECT * FROM runs WHERE status = 'running' AND legacy=0"
    params: list = []
    if loop_id is not None:
        query += " AND loop_id = ?"
        params.append(loop_id)
    query += " ORDER BY started_at DESC LIMIT 1"
    with connection(db_path) as conn:
        row = conn.execute(query, params).fetchone()
    if row is None:
        return None
    run = dict(row)
    run["log_lines"] = [line for line in (run.pop("log") or "").split("\n") if line]
    return run


def get_run_since(loop_id: int, since: str, db_path: Optional[Path] = None) -> Optional[dict]:
    """The loop's first run that started at `since` or later: the one started then."""
    with get_connection(db_path or DB_PATH) as conn:
        row = conn.execute("SELECT * FROM runs WHERE loop_id = ? AND started_at >= ? ORDER BY started_at LIMIT 1",
                           (loop_id, since)).fetchone()
    return _as_shown(dict(row)) if row else None


def get_run_detail(run_id: str, db_path: Optional[Path] = None) -> Optional[dict]:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        run = dict(row)
        run["log_lines"] = [line for line in (run.pop("log") or "").split("\n") if line]
        app_rows = conn.execute(
            "SELECT * FROM run_app_results WHERE run_id = ? AND legacy_duplicate=0 ORDER BY position,id", (run_id,)
        ).fetchall()
        run["app_results"] = [dict(r) for r in app_rows]
    return run


def save_finding(finding: dict, db_path: Optional[Path] = None, *, conn=None) -> int:
    with analysis_transaction(db_path, conn) as conn:
        cursor = conn.execute("""
            INSERT INTO findings (
                run_id, app_name, app_id, domain, need, description,
                evidence_quotes, frequency, scraped_at, loop_id,
                review_indices, opportunity_score, opportunity_rationale, opportunity_signals
            ) VALUES (
                :run_id, :app_name, :app_id, :domain, :need, :description,
                :evidence_quotes, :frequency, :scraped_at, :loop_id,
                :review_indices, :opportunity_score, :opportunity_rationale, :opportunity_signals
            )
        """, {
            "loop_id": None,
            "review_indices": None,
            "opportunity_score": None,
            "opportunity_rationale": None,
            "opportunity_signals": None,
            **finding,
        })
        return cursor.lastrowid


def save_finding_reviews(finding_id: int, source_ids: list[str],
                         db_path: Optional[Path] = None, *, conn=None) -> None:
    """Link a finding to the raw_reviews (by source_id) it cites. Re-saving a link is a no-op."""
    with analysis_transaction(db_path, conn) as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO finding_reviews (finding_id, review_source_id) VALUES (?, ?)",
            [(finding_id, source_id) for source_id in source_ids],
        )


def save_filter_theme(theme: dict, db_path: Optional[Path] = None, *, conn=None) -> int:
    """Save one theme the AI filter sorted. review_source_ids is a JSON list."""
    with analysis_transaction(db_path, conn) as conn:
        cursor = conn.execute("""
            INSERT INTO filter_themes (
                run_id, loop_id, app_id, app_name, theme, verdict,
                review_source_ids, scraped_at
            ) VALUES (
                :run_id, :loop_id, :app_id, :app_name, :theme, :verdict,
                :review_source_ids, :scraped_at
            )
        """, {"loop_id": None, **theme})
        return cursor.lastrowid


def save_raw_review(review: dict, passed_prefilter: bool, run_id: str,
                    db_path: Optional[Path] = None,
                    loop_id: Optional[int] = None,
                    awaiting_analysis: bool = False, *, conn=None) -> None:
    """Store shared raw content once. Only review_reads tracks successful reads."""
    url = review.get("url", "")
    match = re.match(r"appstore_(\d+)_", review["source_id"]) or re.search(r'/id(\d+)', url)
    app_id = match.group(1) if match else ""
    with analysis_transaction(db_path, conn) as conn:
        conn.execute("""
            INSERT INTO raw_reviews (
                source_id, app_name, app_id, body, title, star_rating,
                post_created_at, run_id, passed_prefilter, loop_id, awaiting_analysis, country,
                english_title, english_body
            ) VALUES (
                :source_id, :app_name, :app_id, :body, :title, :star_rating,
                :post_created_at, :run_id, :passed_prefilter, :loop_id, :awaiting_analysis, :country,
                :english_title, :english_body
            ) ON CONFLICT(source_id) DO NOTHING
        """, {
            "source_id": review.get("source_id", ""),
            "app_name": review.get("channel", ""),
            "app_id": app_id,
            "body": review.get("body", ""),
            "title": review.get("title", ""),
            "star_rating": review.get("star_rating"),
            "post_created_at": review.get("post_created_at", ""),
            "run_id": run_id,
            "passed_prefilter": 1 if passed_prefilter else 0,
            "loop_id": loop_id,
            "awaiting_analysis": 1 if awaiting_analysis else 0,
            "country": review.get("country"),
            "english_title": review.get("english_title"),
            "english_body": review.get("english_body"),
        })


def get_translations(source_ids: list[str], db_path: Optional[Path] = None) -> dict[str, dict]:
    """The English that's already stored, by source_id, for the reviews that have one."""
    with get_connection(db_path or DB_PATH) as conn:
        rows = conn.execute("SELECT source_id, english_title, english_body FROM raw_reviews WHERE english_body IS NOT NULL "
                            "AND source_id IN (SELECT value FROM json_each(?))", (json.dumps(source_ids),)).fetchall()
    return {r["source_id"]: {"english_title": r["english_title"], "english_body": r["english_body"]} for r in rows}


def save_translations(found: dict[str, dict], db_path: Optional[Path] = None, *, conn=None) -> None:
    with analysis_transaction(db_path, conn) as conn:
        conn.executemany("UPDATE raw_reviews SET english_title=:english_title, english_body=:english_body WHERE source_id=:id",
                         [{**english, "id": source_id} for source_id, english in found.items()])


def _shown_review(row) -> dict:
    """A review as the app shows it: in English. One written in another language
    also carries `original`, its own title and body."""
    review = dict(row)
    title, body = review.pop("english_title"), review.pop("english_body")
    if body:
        review["original"] = {"title": review["title"], "body": review["body"]}
        review.update(title=title, body=body)
    return review


def text_as_read(conn) -> str:
    """The title and body columns as Claude read them, also in a database from before translations."""
    if "english_body" not in [r[1] for r in conn.execute("PRAGMA table_info(raw_reviews)")]:
        return "title, body"
    return ("CASE WHEN english_body IS NULL THEN title ELSE english_title END AS title, "
            "COALESCE(english_body, body) AS body")


def get_reviews_naming(app_ids: list[str], names: list[str], db_path: Optional[Path] = None) -> list[dict]:
    """The stored reviews of `app_ids` that name another app, newest first, each
    with the app it was written for. Not only the ones Claude read: a review the
    prefilter dropped can name one too. Whole words in any case, with or without the
    spaces: "Proton Mail" also finds "Protonmail", but not "Proton VPN". `named`
    is the name as the review's body has it, None when only the title does."""
    patterns = [r"\s*".join(map(re.escape, name.split())) for name in names if name.strip()]
    if not patterns:
        return []
    named = re.compile(rf"(?<!\w)(?:{'|'.join(patterns)})(?!\w)", re.IGNORECASE)
    with get_connection(db_path or DB_PATH) as conn:
        rows = conn.execute(
            "SELECT source_id, app_id, app_name, star_rating, title, body, post_created_at, country, english_title, english_body "
            "FROM raw_reviews WHERE app_id IN (SELECT value FROM json_each(?)) "
            "ORDER BY post_created_at DESC, source_id", (json.dumps(app_ids),)).fetchall()
    found = []
    for review in map(_shown_review, rows):
        in_body = named.search(review["body"] or "")
        if in_body or named.search(review["title"] or ""):
            found.append({**review, "named": in_body and in_body.group()})
    return found


def mark_reviews_analyzed(source_ids: list[str], run_id: str, loop_id: int,
                          db_path: Optional[Path] = None, *, conn=None) -> None:
    """One-based positions within this app, across all of its batches."""
    with analysis_transaction(db_path, conn) as conn:
        conn.executemany("INSERT INTO review_reads(loop_id,source_id,run_id,position) VALUES (?,?,?,?)",
                         [(loop_id, source_id, run_id, i) for i, source_id in enumerate(source_ids, 1)])
        conn.executemany("UPDATE raw_reviews SET awaiting_analysis=0 WHERE source_id=?",
                         [(s,) for s in source_ids])


def _parse_signals(raw: Optional[str]) -> Optional[dict]:
    """findings.opportunity_signals is stored as JSON text. Null, or text that
    isn't a JSON object, comes back as None."""
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _parse_quotes(raw: Optional[str]) -> list:
    """findings.evidence_quotes is stored as JSON text. Null, empty, text that
    isn't JSON, or JSON that isn't a list comes back as []; a lone string is
    wrapped in a list."""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if isinstance(value, str):
        return [value] if value else []
    return value if isinstance(value, list) else []


def get_findings(
    db_path: Optional[Path] = None,
    app_name: Optional[str] = None,
    domain: Optional[str] = None,
    search: Optional[str] = None,
    loop_id: Optional[int] = None,
) -> list[dict]:
    """Findings, most-cited first, then newest. Each one carries its rating, its
    parsed opportunity_signals, and source_reviews: the raw_reviews it cites,
    newest first (empty for findings saved before finding_reviews existed)."""
    if db_path is None:
        db_path = DB_PATH
    where = " WHERE 1=1"
    params: list = []
    if loop_id is not None:
        where += " AND f.loop_id = ?"
        params.append(loop_id)
    if app_name:
        where += " AND f.app_name = ?"
        params.append(app_name)
    if domain:
        where += " AND f.domain = ?"
        params.append(domain)
    if search:
        where += " AND (f.need LIKE ? OR f.description LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    with get_connection(db_path) as conn:
        # Attach each app's icon (Apple's artwork) alongside its findings. An
        # app's icon is global, so the subquery is unscoped; MAX(icon_url) picks
        # any stored URL for the app_id (same pattern as get_apps_db_info).
        findings = [_nest_rating(dict(row)) for row in conn.execute(
            "SELECT f.*, icons.icon_url, " + _RATING_COLUMNS + " FROM findings f "
            "LEFT JOIN (SELECT app_id, MAX(icon_url) AS icon_url "
            "FROM run_app_results GROUP BY app_id) icons ON icons.app_id = f.app_id "
            "LEFT JOIN finding_ratings r ON r.finding_id = f.id"
            + where + " ORDER BY f.frequency DESC, f.scraped_at DESC",
            params,
        ).fetchall()]
        # One query for every finding's reviews, filtered the same way as the
        # findings themselves (a subquery, so no per-finding round trips and no
        # limit on how many ids fit in an IN list).
        review_rows = conn.execute(
            "SELECT fr.finding_id, r.source_id, r.star_rating, r.title, r.body, r.post_created_at, r.country, r.english_title, r.english_body "
            "FROM finding_reviews fr JOIN raw_reviews r ON r.source_id = fr.review_source_id "
            "WHERE fr.finding_id IN (SELECT f.id FROM findings f" + where + ") "
            "ORDER BY r.post_created_at DESC",
            params,
        ).fetchall()
    reviews_by_finding: dict[int, list[dict]] = {}
    for row in review_rows:
        review = _shown_review(row)
        reviews_by_finding.setdefault(review.pop("finding_id"), []).append(review)
    for finding in findings:
        finding["source_reviews"] = reviews_by_finding.get(finding["id"], [])
        finding["opportunity_signals"] = _parse_signals(finding.get("opportunity_signals"))
    return findings


# ---------------------------------------------------------------------------
# The Activity tab (assembled in backend/activity.py).
# ---------------------------------------------------------------------------

def archive_findings(loop_id: int, db_path: Optional[Path] = None) -> int:
    """Move a loop's findings to past_findings, with the reviews they cite.
    For a re-read, which starts over: its new findings replace these, but the
    runs that made them keep showing them. How many were moved. Call
    reset_grouping first: no row may still hold them."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        moved = conn.execute("""
            INSERT INTO past_findings
            SELECT f.id, f.loop_id, f.run_id, f.app_id, f.app_name, f.need, f.description, f.evidence_quotes,
                   f.opportunity_score, f.opportunity_rationale, f.opportunity_signals,
                   (SELECT json_group_array(review_source_id) FROM finding_reviews WHERE finding_id = f.id),
                   f.scraped_at
            FROM findings f WHERE f.loop_id = ?""", (loop_id,)).rowcount
        conn.execute("DELETE FROM finding_reviews WHERE finding_id IN "
                     "(SELECT id FROM findings WHERE loop_id = ?)", (loop_id,))
        conn.execute("DELETE FROM findings WHERE loop_id = ?", (loop_id,))
    return moved


def get_run_history(loop_id: int, db_path: Optional[Path] = None) -> list[dict]:
    """All the loop's runs, newest first, each with its log, its notes and its
    apps (run_app_results)."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        runs = [_as_shown(dict(r)) for r in conn.execute(
            "SELECT * FROM runs WHERE loop_id = ? ORDER BY started_at DESC", (loop_id,))]
        apps_of = defaultdict(list)
        for r in conn.execute("SELECT * FROM run_app_results WHERE legacy_duplicate=0 AND run_id IN "
                              "(SELECT run_id FROM runs WHERE loop_id = ?) ORDER BY position,id", (loop_id,)):
            apps_of[r["run_id"]].append(dict(r))
    return [{**run, "apps": apps_of[run["run_id"]]} for run in runs]


def get_findings_by_run(loop_id: int, db_path: Optional[Path] = None) -> dict[str, list[dict]]:
    """What each run found, by run_id. A run whose findings are stored has an
    entry even when none of them is shown (scored 0).

    What a run saved per app is listed as the Findings table's finding that
    holds it: {"finding_id", "name", "description", "score", "apps"}, once per run, with the
    apps this run found it in. One the table doesn't hold (not grouped yet, or
    replaced by a re-read) has finding_id None and carries everything its panel
    needs in "detail", shaped like one of the table's; its id there is minus
    the saved finding's, so it is never mistaken for the table's."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        people = {p["id"]: p for p in _people_view(conn, loop_id)}
        person_of = dict(conn.execute(
            "SELECT apf.finding_id, ap.opportunity_id FROM app_people_findings apf "
            "JOIN app_people ap ON ap.id = apf.app_person_id JOIN findings f ON f.id = apf.finding_id "
            "WHERE f.loop_id = ?", (loop_id,)).fetchall())
        columns = ("run_id, app_id, app_name, need, description, evidence_quotes, opportunity_score, "
                   "opportunity_rationale, opportunity_signals, scraped_at")
        stored = [dict(r) for r in conn.execute(
            f"SELECT finding_id, {columns}, review_source_ids FROM past_findings WHERE loop_id = ? "
            f"UNION ALL SELECT id, {columns}, (SELECT json_group_array(review_source_id) FROM finding_reviews "
            "WHERE finding_id = findings.id) FROM findings WHERE loop_id = ? ORDER BY 1", (loop_id, loop_id))]
        reviews = {}
        alone = [f for f in stored if f["finding_id"] not in person_of]
        for source_id in {s for f in alone for s in json.loads(f["review_source_ids"])}:
            r = conn.execute("SELECT source_id, star_rating, title, body, post_created_at, country, english_title, english_body FROM raw_reviews "
                             "WHERE source_id = ?", (source_id,)).fetchone()
            if r:
                reviews[source_id] = _shown_review(r)
        icons = dict(conn.execute("SELECT app_id, MAX(icon_url) FROM run_app_results GROUP BY app_id").fetchall())

    found: dict[str, list[dict]] = {}
    listed: dict[tuple, dict] = {}
    for f in stored:
        of_run = found.setdefault(f["run_id"], [])
        if f["finding_id"] in person_of:
            person = people.get(person_of[f["finding_id"]])
            # An app the finding isn't shown in is one whose row is scored 0.
            app = person and next((a for a in person["apps"] if a["app_id"] == f["app_id"]), None)
            if not app:
                continue
            entry = listed.get((f["run_id"], person["id"]))
            if entry is None:
                entry = listed[f["run_id"], person["id"]] = {
                    "finding_id": person["id"], "name": person["name"], "description": person["description"], "score": person["score"],
                    "apps": [], "detail": None}
                of_run.append(entry)
            if all(a["app_id"] != app["app_id"] for a in entry["apps"]):
                entry["apps"].append({"app_id": app["app_id"], "app_name": app["app_name"]})
                # In the table's order: the app with the most reviews first.
                order = [a["app_id"] for a in person["apps"]]
                entry["apps"].sort(key=lambda a: order.index(a["app_id"]))
            continue
        score = f["opportunity_score"]
        if not _shown(score):
            continue
        cited = sorted((reviews[s] for s in json.loads(f["review_source_ids"]) if s in reviews),
                       key=lambda r: r["post_created_at"] or "", reverse=True)
        app = {"app_id": f["app_id"], "app_name": f["app_name"]}
        of_run.append({"finding_id": None, "name": f["need"], "description": f["description"], "score": score, "apps": [app], "detail": {
            "id": -f["finding_id"], "name": f["need"], "description": f["description"],
            "score": score, "claude_score": score, "rating": None,
            "rationale": f["opportunity_rationale"], "signals": _parse_signals(f["opportunity_signals"]),
            "score_signals": _parse_signals(f["opportunity_signals"]),
            "apps": [{**app, "icon_url": icons.get(f["app_id"]), "source_reviews": cited,
                      "evidence_quotes": _parse_quotes(f["evidence_quotes"]), "review_count": len(cited)}],
            "review_count": len(cited), "updated_at": f["scraped_at"], "is_new": False,
        }})
    return found


def reviews_for_analysis(conn, run_id, app_id):
    """Rebuild the app-wide numbered list for evals, even for shared reviews."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='run_app_results'").fetchone():
        return []
    outcome = conn.execute("SELECT reviews_passed FROM run_app_results WHERE run_id=? AND app_id=?",
                           (run_id, app_id)).fetchone()
    if not outcome or not outcome[0]:
        return []
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='review_reads'").fetchone():
        rows = conn.execute(f"""
            SELECT source_id,{text_as_read(conn)},star_rating,post_created_at
            FROM review_reads d JOIN raw_reviews r USING(source_id)
            WHERE d.run_id=? AND r.app_id=? ORDER BY d.position
        """, (run_id, app_id)).fetchall()
        if rows:
            return rows if len(rows) == outcome[0] else []
    # Databases and runs that predate per-loop positions.
    rows = conn.execute(f"""
        SELECT source_id,{text_as_read(conn)},star_rating,post_created_at FROM raw_reviews
        WHERE run_id=? AND app_id=? AND passed_prefilter=1 ORDER BY id
    """, (run_id, app_id)).fetchall()
    return rows if len(rows) == outcome[0] else []


def get_read_review_counts(loop_id: int, db_path: Optional[Path] = None) -> dict[str, int]:
    """How many reviews were committed for this loop, by app_id."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        return dict(conn.execute("SELECT app_id, COUNT(*) FROM review_reads d JOIN raw_reviews USING(source_id) "
                                 "WHERE d.loop_id = ? GROUP BY app_id", (loop_id,)).fetchall())


def get_read_apps(db_path: Optional[Path] = None) -> set[tuple[int, str]]:
    """Every (loop_id, app_id) with a review committed for that loop."""
    with connection(db_path) as conn:
        return set(map(tuple, conn.execute("SELECT DISTINCT d.loop_id,r.app_id FROM review_reads d "
                                           "JOIN raw_reviews r USING(source_id)")))


def get_last_outcomes(db_path: Optional[Path] = None) -> dict[tuple[int, str], dict]:
    """What became of an app in the last ended run that included it, per (loop_id, app_id)."""
    with connection(db_path) as conn:
        rows = conn.execute("""SELECT r.loop_id, a.app_id, COALESCE(a.state,'not_recorded') AS state, r.run_id
            FROM run_app_results a JOIN runs r USING(run_id)
            WHERE a.legacy_duplicate=0 AND r.state NOT IN ('starting','running','stopping')
            ORDER BY r.started_at, r.id""").fetchall()
    return {(r["loop_id"], r["app_id"]): dict(state=r["state"], run_id=r["run_id"]) for r in rows}


def mark_unread_seen(table: str, row_id: int, db_path: Optional[Path] = None) -> None:
    """Clear the unread mark of one of the `loops` or `chats`."""
    with connection(db_path) as conn:
        conn.execute(f"UPDATE {table} SET unread=0 WHERE id=?", (row_id,))


# ---------------------------------------------------------------------------
# Grouping (Step B, backend/matcher.py): rows are one person in one app across
# runs; opportunities are one person across a loop's apps, which is what the
# Findings table lists. Findings stay as each run saved them.
# ---------------------------------------------------------------------------

def init_grouping_db(db_path: Path = DB_PATH):
    """Create the grouping tables. Additive only: never touches existing tables."""
    with get_connection(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS opportunities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loop_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                score INTEGER,
                display_score INTEGER,
                rationale TEXT,
                signals TEXT,
                manual INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_people (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loop_id INTEGER NOT NULL,
                app_id TEXT NOT NULL,
                app_name TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                score INTEGER,
                rationale TEXT,
                opportunity_id INTEGER,
                manual INTEGER NOT NULL DEFAULT 0,
                last_new_review_at TEXT,
                seen_at TEXT
            )
        """)
        # A finding belongs to at most one row (finding_id is UNIQUE).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_people_findings (
                app_person_id INTEGER NOT NULL,
                finding_id INTEGER NOT NULL UNIQUE,
                PRIMARY KEY (app_person_id, finding_id)
            )
        """)


# A loop's findings that aren't in any row yet (one ? for the loop id). The agent
# groups these and the dashboard's "not shown yet" count counts them, so both use
# this one query.
_UNGROUPED_FINDING_IDS = ("SELECT id FROM findings WHERE loop_id = ? "
                          "AND id NOT IN (SELECT finding_id FROM app_people_findings)")


def get_ungrouped_findings(loop_id: int, db_path: Optional[Path] = None) -> list[dict]:
    """A loop's findings that aren't in any row yet, shaped for backend/matcher.py.
    Includes findings from earlier runs whose grouping failed, so they're retried."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        rows = conn.execute(f"SELECT * FROM findings WHERE id IN ({_UNGROUPED_FINDING_IDS}) ORDER BY id",
                            (loop_id,)).fetchall()
        links = conn.execute(f"SELECT finding_id, review_source_id FROM finding_reviews "
                             f"WHERE finding_id IN ({_UNGROUPED_FINDING_IDS})", (loop_id,)).fetchall()
    reviews_of = defaultdict(list)
    for finding_id, source_id in links:
        reviews_of[finding_id].append(source_id)
    return [{"id": r["id"], "app_id": r["app_id"], "app_name": r["app_name"], "need": r["need"],
             "description": r["description"], "evidence_quotes": _parse_quotes(r["evidence_quotes"]),
             "score": r["opportunity_score"], "signals": _parse_signals(r["opportunity_signals"]) or {},
             "review_ids": reviews_of[r["id"]]} for r in rows]


def get_grouping_state(loop_id: int, db_path: Optional[Path] = None) -> dict:
    """A loop's rows and opportunities, shaped for backend/matcher.py (keys "r<id>", "o<id>")."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        opps = [dict(r) for r in conn.execute("SELECT * FROM opportunities WHERE loop_id = ? ORDER BY id",
                                              (loop_id,))]
        people = [dict(r) for r in conn.execute("SELECT * FROM app_people WHERE loop_id = ? ORDER BY id",
                                                (loop_id,))]
        links = conn.execute(
            "SELECT apf.app_person_id, apf.finding_id, fr.review_source_id FROM app_people_findings apf "
            "JOIN app_people ap ON ap.id = apf.app_person_id "
            "JOIN findings f ON f.id = apf.finding_id "
            "LEFT JOIN finding_reviews fr ON fr.finding_id = apf.finding_id "
            "WHERE ap.loop_id = ? ORDER BY apf.finding_id", (loop_id,)).fetchall()
    findings_of, reviews_of = defaultdict(list), defaultdict(list)
    for person_id, finding_id, source_id in links:
        if finding_id not in findings_of[person_id]:
            findings_of[person_id].append(finding_id)
        if source_id and source_id not in reviews_of[person_id]:
            reviews_of[person_id].append(source_id)
    rows = [{"key": f"r{p['id']}", "id": p["id"], "app_id": p["app_id"], "app_name": p["app_name"],
             "name": p["name"], "description": p["description"], "score": p["score"], "rationale": p["rationale"],
             "opportunity_key": f"o{p['opportunity_id']}" if p["opportunity_id"] else None,
             "manual": bool(p["manual"]), "last_new_review_at": p["last_new_review_at"], "seen_at": p["seen_at"],
             "finding_ids": findings_of[p["id"]], "review_ids": reviews_of[p["id"]]} for p in people]
    opportunities = [{"key": f"o{o['id']}", "id": o["id"], "name": o["name"], "description": o["description"],
                      "score": o["score"], "display_score": o["display_score"], "rationale": o["rationale"],
                      "signals": _parse_signals(o["signals"]) or {}, "manual": bool(o["manual"]),
                      "row_keys": [f"r{p['id']}" for p in people if p["opportunity_id"] == o["id"]]}
                     for o in opps]
    return {"rows": rows, "opportunities": opportunities}


def save_grouping_state(loop_id: int, state: dict, removed_opportunity_ids: list[int],
                        db_path: Optional[Path] = None) -> None:
    """Save the state apply_match returned, in one transaction. Items with id None are inserted.

    Raises (and saves nothing) if a saved id isn't in this loop, or if a finding
    is already in a different row."""
    if db_path is None:
        db_path = DB_PATH
    # seen_at is deliberately not written: only the dashboard sets it (when the user
    # opens a row), so a save never undoes it. A finding link is a plain INSERT
    # against a UNIQUE finding_id, so a second writer for the same loop (a save
    # built from a state that has since changed) fails and rolls everything back
    # instead of putting one finding in two rows.
    with connection(db_path) as conn:
        opp_ids = {}
        for o in state["opportunities"]:
            values = (o["name"], o["description"], o["score"], o["display_score"], o.get("rationale"),
                      json.dumps(o.get("signals") or {}), 1 if o.get("manual") else 0)
            if o.get("id") is None:
                cursor = conn.execute(
                    "INSERT INTO opportunities (loop_id, name, description, score, display_score, rationale, "
                    "signals, manual) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (loop_id, *values))
                opp_ids[o["key"]] = cursor.lastrowid
            else:
                cursor = conn.execute(
                    "UPDATE opportunities SET name = ?, description = ?, score = ?, display_score = ?, "
                    "rationale = ?, signals = ?, manual = ? WHERE id = ? AND loop_id = ?",
                    (*values, o["id"], loop_id))
                if cursor.rowcount != 1:
                    raise ValueError(f"Opportunity {o['id']} is not in loop {loop_id}")
                opp_ids[o["key"]] = o["id"]
        for r in state["rows"]:
            values = (r["app_name"], r["name"], r["description"], r.get("score"), r.get("rationale"),
                      opp_ids.get(r.get("opportunity_key")), 1 if r.get("manual") else 0,
                      r.get("last_new_review_at"))
            if r.get("id") is None:
                cursor = conn.execute(
                    "INSERT INTO app_people (loop_id, app_id, app_name, name, description, score, rationale, "
                    "opportunity_id, manual, last_new_review_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (loop_id, r["app_id"], *values))
                person_id = cursor.lastrowid
            else:
                cursor = conn.execute(
                    "UPDATE app_people SET app_name = ?, name = ?, description = ?, score = ?, rationale = ?, "
                    "opportunity_id = ?, manual = ?, last_new_review_at = ? WHERE id = ? AND loop_id = ?",
                    (*values, r["id"], loop_id))
                if cursor.rowcount != 1:
                    raise ValueError(f"Row {r['id']} is not in loop {loop_id}")
                person_id = r["id"]
            have = {fid for (fid,) in conn.execute(
                "SELECT finding_id FROM app_people_findings WHERE app_person_id = ?", (person_id,))}
            conn.executemany("INSERT INTO app_people_findings (app_person_id, finding_id) VALUES (?, ?)",
                             [(person_id, fid) for fid in r["finding_ids"] if fid not in have])
        conn.executemany("DELETE FROM opportunities WHERE id = ? AND loop_id = ?",
                         [(i, loop_id) for i in removed_opportunity_ids])
        # An overlapping save can leave an opportunity no row points at; it shows nothing, so drop it.
        conn.execute("DELETE FROM opportunities WHERE loop_id = ? AND id NOT IN "
                     "(SELECT opportunity_id FROM app_people WHERE opportunity_id IS NOT NULL)", (loop_id,))


def reset_grouping(loop_id: int, db_path: Optional[Path] = None) -> None:
    """Forget a loop's grouping: delete its rows, their finding links and its
    opportunities, in one transaction. Findings are not touched, so they all
    come back as ungrouped. A clean start (re-reading reviews from scratch) must
    call this, or the old rows would be matched against new findings that
    re-count the same reviews."""
    if db_path is None:
        db_path = DB_PATH
    with connection(db_path) as conn:
        conn.execute("DELETE FROM app_people_findings WHERE app_person_id IN "
                     "(SELECT id FROM app_people WHERE loop_id = ?)", (loop_id,))
        conn.execute("DELETE FROM app_people WHERE loop_id = ?", (loop_id,))
        conn.execute("DELETE FROM opportunities WHERE loop_id = ?", (loop_id,))


# ---------------------------------------------------------------------------
# Grouping, as the dashboard reads it (2026-12-21): one finding is one unmet
# need, whichever apps it shows up in. The matcher still keeps one row per app
# (app_people) and the need they share (opportunities): the next run is matched
# against both. The dashboard shows only the need, with its apps in "apps".
# Anything scored 0 is not an opportunity, so it is never shown.
# ---------------------------------------------------------------------------

def _shown(score) -> bool:
    """Scored 0 means "not an opportunity" (a bug, a price, moderation): hidden."""
    return score != 0


def _rows_view(conn: sqlite3.Connection, loop_id: int) -> list[dict]:
    """The loop's rows not scored 0, in id order: one need in one app, with every
    run's reviews (once, newest first), its findings' quotes and its best
    finding's signals. App names are each app's newest, so an app the App Store
    renamed shows under one name."""
    people = [dict(r) for r in conn.execute("SELECT * FROM app_people WHERE loop_id = ? ORDER BY id", (loop_id,))
              if _shown(r["score"])]
    findings = conn.execute(
        "SELECT apf.app_person_id, f.scraped_at, f.evidence_quotes, f.opportunity_score, f.opportunity_signals "
        "FROM app_people_findings apf JOIN app_people ap ON ap.id = apf.app_person_id "
        "JOIN findings f ON f.id = apf.finding_id WHERE ap.loop_id = ? ORDER BY f.id", (loop_id,)).fetchall()
    reviews = conn.execute(
        "SELECT DISTINCT apf.app_person_id, r.source_id, r.star_rating, r.title, r.body, r.post_created_at, r.country, r.english_title, r.english_body "
        "FROM app_people_findings apf JOIN app_people ap ON ap.id = apf.app_person_id "
        "JOIN finding_reviews fr ON fr.finding_id = apf.finding_id "
        "JOIN raw_reviews r ON r.source_id = fr.review_source_id "
        "WHERE ap.loop_id = ? ORDER BY r.post_created_at DESC, r.source_id", (loop_id,)).fetchall()
    # Ordered oldest first, so the newest finding's name is the one left in the dict.
    newest_name = {app_id: name for app_id, name in conn.execute(
        "SELECT app_id, app_name FROM findings WHERE loop_id = ? ORDER BY scraped_at, id", (loop_id,))}
    icons = dict(conn.execute("SELECT app_id, MAX(icon_url) FROM run_app_results GROUP BY app_id").fetchall())

    quotes_of, best_of, updated_of = defaultdict(list), {}, {}
    for f in findings:
        pid = f["app_person_id"]
        for quote in _parse_quotes(f["evidence_quotes"]):
            if quote not in quotes_of[pid]:
                quotes_of[pid].append(quote)
        # Best finding: highest score, newest on ties (findings come in id order).
        rank = (f["opportunity_score"] if f["opportunity_score"] is not None else -1, f["scraped_at"] or "")
        if pid not in best_of or rank >= best_of[pid][0]:
            best_of[pid] = (rank, f["opportunity_signals"])
        if f["scraped_at"] and (pid not in updated_of or f["scraped_at"] > updated_of[pid]):
            updated_of[pid] = f["scraped_at"]
    reviews_of = defaultdict(list)
    for r in reviews:
        review = _shown_review(r)
        reviews_of[review.pop("app_person_id")].append(review)

    return [{
        "id": p["id"], "opportunity_id": p["opportunity_id"], "app_id": p["app_id"],
        "app_name": newest_name.get(p["app_id"], p["app_name"]), "icon_url": icons.get(p["app_id"]),
        "name": p["name"], "description": p["description"], "score": p["score"], "rationale": p["rationale"],
        "signals": _parse_signals(best_of[p["id"]][1]) if p["id"] in best_of else None,
        "evidence_quotes": quotes_of[p["id"]], "source_reviews": reviews_of[p["id"]],
        "updated_at": updated_of.get(p["id"]),
        # Never opened counts as new, like unread mail (UI plan decision 2). Both timestamps are
        # written as datetime.now(timezone.utc).isoformat(), which is why comparing the strings works.
        "is_new": p["last_new_review_at"] is not None and (
            p["seen_at"] is None or p["last_new_review_at"] > p["seen_at"]),
    } for p in people]


def _found_in(rows: list[dict]) -> list[dict]:
    """The apps these rows are in, each once with its own reviews (newest first)
    and quotes: the app with most reviews first, then by name."""
    apps: dict[str, dict] = {}
    for r in rows:
        app = apps.setdefault(r["app_id"], {"app_id": r["app_id"], "app_name": r["app_name"],
                                            "icon_url": r["icon_url"], "source_reviews": [], "evidence_quotes": []})
        have = {review["source_id"] for review in app["source_reviews"]}
        app["source_reviews"] += [review for review in r["source_reviews"] if review["source_id"] not in have]
        app["evidence_quotes"] += [q for q in r["evidence_quotes"] if q not in app["evidence_quotes"]]
    for app in apps.values():
        app["source_reviews"].sort(key=lambda review: review["post_created_at"] or "", reverse=True)
        app["review_count"] = len(app["source_reviews"])
    return sorted(apps.values(), key=lambda a: (-a["review_count"], a["app_name"].lower()))


def _people_view(conn: sqlite3.Connection, loop_id: int, hidden_too: bool = False) -> list[dict]:
    """The loop's shown findings, in id order (an opportunity's id): one unmet
    need each, with the apps it was found in and each app's reviews.

    A need that is one row keeps that row's own words, level and signals. One
    that is several rows takes the opportunity's, which the matcher wrote to
    cover them all. Rows scored 0 count toward neither its apps nor its
    reviews, and a need left with none isn't shown. One the user rated shows the user's
    level as its score (Claude's stays in claude_score), and the user's "not an
    opportunity" hides it like a 0 from Claude. `hidden_too` keeps the ones
    whose own level is 0."""
    rows_of = defaultdict(list)
    for r in _rows_view(conn, loop_id):
        rows_of[r["opportunity_id"]].append(r)
    ratings = {r["opportunity_id"]: _level_rating(r) for r in conn.execute(
        "SELECT * FROM opportunity_ratings WHERE opportunity_id IN "
        "(SELECT id FROM opportunities WHERE loop_id = ?)", (loop_id,))}
    people = []
    for o in conn.execute("SELECT id, name, description, display_score, rationale, signals FROM opportunities "
                          "WHERE loop_id = ? ORDER BY id", (loop_id,)):
        rows = rows_of.get(o["id"])
        if not rows:
            continue
        if len(rows) == 1:
            words = {k: rows[0][k] for k in ("name", "description", "rationale", "signals")}
            claude_score = rows[0]["score"]
        else:
            # A need saved without signals is stored as {}, which is nothing to show.
            words = {"name": o["name"], "description": o["description"], "rationale": o["rationale"],
                     "signals": _parse_signals(o["signals"]) or None}
            claude_score = o["display_score"]
        rating = ratings.get(o["id"])
        score = rating["level"] if rating else claude_score
        if not _shown(score) and not hidden_too:
            continue
        apps = _found_in(rows)
        people.append({
            "id": o["id"], **words, "score": score, "claude_score": claude_score, "rating": rating,
            # What the final score rests on. `signals` can be from an earlier reading of
            # the reviews, before the matcher scored the need again.
            "score_signals": _parse_signals(o["signals"]) or None,
            "apps": apps, "review_count": sum(a["review_count"] for a in apps),
            "updated_at": max((r["updated_at"] for r in rows if r["updated_at"]), default=None),
            "is_new": any(r["is_new"] for r in rows),
        })
    return people


def get_people(loop_id: int, db_path: Optional[Path] = None) -> list[dict]:
    """The Findings table: the loop's unmet needs, each once, across its apps and runs."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        return _people_view(conn, loop_id)


def mark_people_seen(ids: list[int], seen_at: Optional[str], db_path: Optional[Path] = None) -> int:
    """The user opened these findings, which clears their "new reviews since you last
    looked" marker; seen_at None forgets it, so they count as new again. Kept on
    each finding's rows, where the matcher dates new reviews. Only the dashboard
    writes seen_at; save_grouping_state never does. How many findings there were."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        return sum(conn.execute("UPDATE app_people SET seen_at = ? WHERE opportunity_id = ?",
                                (seen_at, i)).rowcount > 0 for i in ids)


# ---------------------------------------------------------------------------
# ⌘K search (chat 2026-10-29): one box over every loop. It reads the same views
# the Findings table does, so it never finds anything the dashboard hides.
# ---------------------------------------------------------------------------

# How far before a match a quote may start. Further back, the snippet starts at
# a word instead of the sentence, so the match still fits on one line.
_SNIPPET_LEAD = 60


def _snippet(body: str, at: int) -> str:
    """`body` from the start of the sentence holding position `at`, or from a word
    shortly before it (with a leading "…") when the sentence starts far back. The
    palette cuts the end off on one line."""
    start = max(body.rfind(mark, 0, at) for mark in (". ", "! ", "? ", "\n"))
    start = 0 if start < 0 else start + 1
    if at - start > _SNIPPET_LEAD:
        word = body.find(" ", at - _SNIPPET_LEAD)
        return "…" + body[word + 1 if 0 <= word < at else at:].strip()
    return body[start:].strip()


# Words an App Store name uses to say what an app does, not what it's called.
# Keep in step with GENERIC_WORDS in frontend/lib/search.ts.
_GENERIC_WORDS = frozenset(
    "& a ai alcohol and app baby calorie calories carb counter daily diary diet drink drinking email encrypted fasting "
    "fitness food for free habit health journal keto log logger loss macro macros meal my newborn "
    "nutrition planner quit recovery scanner sleep sober sobriety the timer tracker weight".split())


def _generic_words(text: str) -> list[bool]:
    return [word.lower().strip(",.!") in _GENERIC_WORDS for word in text.split()]


def short_app_name(name: str) -> str:
    """An App Store name without its tagline, the way the dashboard shows apps:
    "Cal AI - Calorie Tracker" → "Cal AI". The tagline can also come first
    ("Calorie Counter - MyNetDiary" → "MyNetDiary") or follow with no mark
    between them ("Loosid Recovery & Sober App" → "Loosid"). Same rule as the
    dashboard's shortAppName (frontend/lib/search.ts)."""
    parts = [p.strip() for p in re.split(r"\s[-–—|]\s|:\s", name) if p.strip()]
    if not parts:
        return name
    if len(parts) > 1 and all(_generic_words(parts[0])):
        # A tagline first. The brand is a later part with no such word in it.
        return next((p for p in parts[1:] if len(p.split()) <= 2 and not any(_generic_words(p))), parts[0])
    words, generic = parts[0].split(), _generic_words(parts[0])
    if len(parts) == 1 and words[-1].lower() == "app":
        while generic and generic[-1]:
            generic.pop()
        return " ".join(words[:len(generic)]) or parts[0]
    return parts[0]


def _matches(person: dict, q: str) -> bool:
    """Whether the search results page lists a finding for `q`. Same rule as the
    dashboard's matchesAnywhere (frontend/lib/search.ts)."""
    return (q in person["name"].lower() or q in (person["description"] or "").lower()
            or any(q in short_app_name(a["app_name"]).lower()
                   or any(q in (r["body"] or "").lower() for r in a["source_reviews"]) for a in person["apps"]))


def search(query: str, db_path: Optional[Path] = None) -> dict:
    """Everything in every loop whose shown text contains `query` (any case), so
    the palette can bold the match in every result: findings by name,
    review quotes (the reviews those findings cite), apps by their short name,
    and loops. Loops in sidebar order. Each hit
    carries the loop it opens in. `total` is how many findings the search results
    page lists for the same words."""
    if db_path is None:
        db_path = DB_PATH
    q = query.strip().lower()
    result = {"total": 0, "findings": [], "quotes": [], "apps": [], "loops": []}
    if not q:
        return result
    loops = get_loops(db_path)
    seen_reviews = set()
    for loop in loops:
        with get_connection(db_path) as conn:
            people = _people_view(conn, loop["id"])
            icons = dict(conn.execute("SELECT app_id, MAX(icon_url) FROM run_app_results GROUP BY app_id").fetchall())
        if q in loop["name"].lower():
            result["loops"].append({"id": loop["id"], "name": loop["name"]})

        result["total"] += sum(_matches(p, q) for p in people)
        result["findings"] += [{"id": p["id"], "loop_id": loop["id"], "name": p["name"], "score": p["score"]}
                               for p in people if q in p["name"].lower()]

        for p in people:
            for review in (review for app in p["apps"] for review in app["source_reviews"]):
                body = review["body"] or ""
                at = body.lower().find(q)
                if at < 0 or review["source_id"] in seen_reviews:
                    continue
                seen_reviews.add(review["source_id"])
                result["quotes"].append({"source_id": review["source_id"], "loop_id": loop["id"],
                                         "finding_id": p["id"], "text": _snippet(body, at)})

        # The loop's own list of apps, named the way the findings name them when they can.
        names = {**{str(a): str(a) for a in loop["curated_apps"]}, **loop["app_names"],
                 **{a["app_id"]: a["app_name"] for p in people for a in p["apps"]}}
        result["apps"] += [{"app_id": app_id, "app_name": name, "loop_id": loop["id"], "icon_url": icons.get(app_id)}
                           for app_id, name in names.items() if q in short_app_name(name).lower()]
    return result


def get_people_brief(person_ids: list[int], db_path: Optional[Path] = None) -> list[dict]:
    """The ⌘K palette's "Recently opened": each finding's name, potential and loop, in
    the order asked. One that is gone or hidden (scored 0) is left out."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        loop_ids = [r[0] for r in conn.execute(
            f"SELECT DISTINCT loop_id FROM opportunities WHERE id IN ({','.join('?' * len(person_ids))})",
            person_ids)] if person_ids else []
        shown = {r["id"]: (loop_id, r) for loop_id in loop_ids for r in _people_view(conn, loop_id)}
    return [{"id": i, "loop_id": shown[i][0], "name": shown[i][1]["name"], "score": shown[i][1]["score"]}
            for i in person_ids if i in shown]


# Grouping pauses after this many failed runs in a row (backend/agent.py), so a
# batch that always fails stops paying for a matching call every run. The
# dashboard's "Try again next run" (POST /api/grouping/resume) sets it to one
# below this, so it allows exactly one more try; a success resets it to 0.
MAX_GROUPING_FAILURES = 3


def grouping_failures(loop: dict) -> int:
    """How many runs in a row failed to group this loop's findings."""
    return int((loop.get("agent_state") or {}).get("grouping_failures") or 0)


def set_grouping_failures(loop_id: int, failures: int, db_path: Optional[Path] = None) -> None:
    """Store the count in the loop's agent_state, keeping everything else there."""
    loop = get_loop(loop_id, db_path=db_path)
    if loop is not None:
        update_loop(loop_id, db_path=db_path, agent_state={**loop["agent_state"], "grouping_failures": failures})


def get_grouping_status(loop_id: int, db_path: Optional[Path] = None) -> dict:
    """{"ungrouped", "failures", "paused"}: findings not in any row yet are in
    not in the table, so the dashboard says how many there are."""
    if db_path is None:
        db_path = DB_PATH
    loop = get_loop(loop_id, db_path=db_path)
    failures = grouping_failures(loop) if loop else 0
    with get_connection(db_path) as conn:
        (ungrouped,) = conn.execute(f"SELECT COUNT(*) FROM ({_UNGROUPED_FINDING_IDS})", (loop_id,)).fetchone()
    return {"ungrouped": ungrouped, "failures": failures, "paused": failures >= MAX_GROUPING_FAILURES}


# ---------------------------------------------------------------------------
# Finding ratings (Phase 7): the user's 👍/👎 on a finding, collected blind in the
# dashboard as ground truth for the opportunity judge. One row per finding.
# The optional 0–4 score uses backend/prompts/opportunity_rubric.md, where
# 👍 means 3 or 4, so a score must agree with the verdict.
# ---------------------------------------------------------------------------

RATING_VERDICTS = ("up", "down")
_RATING_FIELDS = ("verdict", "score", "note", "created_at", "updated_at")
_RATING_COLUMNS = ", ".join(f"r.{c} AS rating_{c}" for c in _RATING_FIELDS)


def init_ratings_db(db_path: Path = DB_PATH):
    """Create finding_ratings. Additive only: never touches existing tables."""
    with get_connection(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS finding_ratings (
                finding_id INTEGER PRIMARY KEY REFERENCES findings(id) ON DELETE CASCADE,
                verdict TEXT NOT NULL CHECK (verdict IN ('up', 'down')),
                score INTEGER CHECK (score BETWEEN 0 AND 4),
                note TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)


def _nest_rating(row: dict) -> dict:
    """Fold a joined row's rating_* columns into row["rating"] (None when unrated)."""
    rating = {f: row.pop(f"rating_{f}") for f in _RATING_FIELDS}
    row["rating"] = rating if rating["verdict"] else None
    return row


def validate_rating(verdict: str, score: Optional[int]) -> None:
    if verdict not in RATING_VERDICTS:
        raise ValueError(f"verdict must be 'up' or 'down', got {verdict!r}")
    if score is None:
        return
    if not isinstance(score, int) or isinstance(score, bool) or not 0 <= score <= 4:
        raise ValueError(f"score must be an integer 0-4, got {score!r}")
    if (score >= 3) != (verdict == "up"):
        raise ValueError(f"score {score} disagrees with verdict {verdict!r} (up means 3 or 4)")


def set_finding_rating(finding_id: int, verdict: str, score: Optional[int] = None,
                       note: Optional[str] = None, db_path: Optional[Path] = None) -> dict:
    """Create or replace a finding's rating (upsert). Keeps the original created_at."""
    if db_path is None:
        db_path = DB_PATH
    validate_rating(verdict, score)
    note = (note or "").strip() or None
    now = datetime.now(tz=timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute("""
            INSERT INTO finding_ratings (finding_id, verdict, score, note, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(finding_id) DO UPDATE SET
                verdict = excluded.verdict, score = excluded.score,
                note = excluded.note, updated_at = excluded.updated_at
        """, (finding_id, verdict, score, note, now, now))
    return get_finding_rating(finding_id, db_path)


def get_finding_rating(finding_id: int, db_path: Optional[Path] = None) -> Optional[dict]:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT verdict, score, note, created_at, updated_at FROM finding_ratings "
            "WHERE finding_id = ?", (finding_id,)
        ).fetchone()
    return dict(row) if row else None


def clear_finding_rating(finding_id: int, db_path: Optional[Path] = None) -> None:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM finding_ratings WHERE finding_id = ?", (finding_id,))


def finding_exists(finding_id: int, db_path: Optional[Path] = None) -> bool:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        return conn.execute("SELECT 1 FROM findings WHERE id = ?", (finding_id,)).fetchone() is not None


def get_rated_findings(db_path: Optional[Path] = None) -> list[dict]:
    """Every rated finding, rating nested under "rating", in the order they were first rated."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT f.*, " + _RATING_COLUMNS + " FROM findings f "
            "JOIN finding_ratings r ON r.finding_id = f.id "
            "ORDER BY r.created_at, f.id"
        ).fetchall()
    return [_nest_rating(dict(r)) for r in rows]


# ---------------------------------------------------------------------------
# Level ratings (2026-10-27; on the merged finding since 2026-12-21): the user agrees
# or disagrees with a finding's opportunity potential, as ground truth for the
# evals. One per finding of the Findings table (an opportunity).
# `level` is what the user says it is, on the dashboard's scale (1 Very low ... 5 Very
# high, 0 not an opportunity, which hides it like a 0 from Claude). An agree
# stores Claude's level at that moment, so either way the finding shows the user's
# level from then on and a later run's rescore never changes it.
# `claude_score` is Claude's level at rating time: the score the user judged.
# Each rating also keeps the finding as the user saw it (its loop, apps, name,
# description, Claude's rationale and the saved findings behind it), because the
# ground truth must outlive it: a clean start or a merge deletes opportunities
# and must not erase the ratings. No foreign key, for the same reason.
# The older row_ratings table (one per app's row) was never used: nothing reads it.
# ---------------------------------------------------------------------------

LEVEL_VERDICTS = ("agree", "disagree")
_LEVEL_RATING_FIELDS = ("verdict", "level", "claude_score", "note", "created_at", "updated_at")


def init_opportunity_ratings_db(db_path: Path = DB_PATH):
    """Create opportunity_ratings. Additive only: never touches existing tables."""
    with get_connection(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS opportunity_ratings (
                opportunity_id INTEGER PRIMARY KEY,
                verdict TEXT NOT NULL CHECK (verdict IN ('agree', 'disagree')),
                level INTEGER NOT NULL CHECK (level BETWEEN 0 AND 5),
                claude_score INTEGER,
                note TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                loop_id INTEGER NOT NULL,
                apps TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                rationale TEXT,
                finding_ids TEXT NOT NULL
            )
        """)


def validate_level_rating(verdict: str, level: Optional[int], claude_score: Optional[int]) -> int:
    """The level to store. Agree takes Claude's level (a level sent with it must match);
    disagree needs a level 0-5 that isn't Claude's."""
    if verdict not in LEVEL_VERDICTS:
        raise ValueError(f"verdict must be 'agree' or 'disagree', got {verdict!r}")
    if level is not None and (not isinstance(level, int) or isinstance(level, bool) or not 0 <= level <= 5):
        raise ValueError(f"level must be an integer 0-5, got {level!r}")
    if verdict == "agree":
        if claude_score is None:
            raise ValueError("an unscored finding has no level to agree with")
        if level is not None and level != claude_score:
            raise ValueError(f"agree means Claude's level {claude_score}, got {level}")
        return claude_score
    if level is None:
        raise ValueError("disagree needs the level it should be")
    if level == claude_score:
        raise ValueError(f"level {level} is Claude's level: that's agree")
    return level


def _level_rating(row) -> Optional[dict]:
    return {f: row[f] for f in _LEVEL_RATING_FIELDS} if row else None


def set_level_rating(person_id: int, verdict: str, level: Optional[int] = None, note: Optional[str] = None,
                     db_path: Optional[Path] = None) -> Optional[dict]:
    """Create or replace a finding's rating (upsert, keeping the first created_at). None if
    there is no such finding; ValueError if the rating doesn't fit (validate_level_rating)."""
    if db_path is None:
        db_path = DB_PATH
    note = (note or "").strip() or None
    now = datetime.now(tz=timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        found = conn.execute("SELECT loop_id FROM opportunities WHERE id = ?", (person_id,)).fetchone()
        # One rated "not an opportunity" is hidden, and can still be rated again.
        person = found and next((p for p in _people_view(conn, found["loop_id"], hidden_too=True)
                                 if p["id"] == person_id), None)
        if not person:
            return None
        level = validate_level_rating(verdict, level, person["claude_score"])
        finding_ids = [fid for (fid,) in conn.execute(
            "SELECT apf.finding_id FROM app_people_findings apf JOIN app_people ap ON ap.id = apf.app_person_id "
            "WHERE ap.opportunity_id = ? AND ap.score IS NOT 0 ORDER BY apf.finding_id", (person_id,))]
        apps = [{"app_id": a["app_id"], "app_name": a["app_name"]} for a in person["apps"]]
        conn.execute("""
            INSERT INTO opportunity_ratings (opportunity_id, verdict, level, claude_score, note, created_at,
                                             updated_at, loop_id, apps, name, description, rationale, finding_ids)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(opportunity_id) DO UPDATE SET
                verdict = excluded.verdict, level = excluded.level, claude_score = excluded.claude_score,
                note = excluded.note, updated_at = excluded.updated_at, apps = excluded.apps,
                name = excluded.name, description = excluded.description, rationale = excluded.rationale,
                finding_ids = excluded.finding_ids
        """, (person_id, verdict, level, person["claude_score"], note, now, now, found["loop_id"], json.dumps(apps),
              person["name"], person["description"], person["rationale"], json.dumps(finding_ids)))
        return _level_rating(conn.execute("SELECT * FROM opportunity_ratings WHERE opportunity_id = ?",
                                                  (person_id,)).fetchone())


def set_level_rating_note(person_id: int, note: Optional[str], db_path: Optional[Path] = None) -> Optional[dict]:
    """Change only a rating's note. Resending the rating instead would re-read Claude's
    level, so an agree made before a rescore would move to the new level. None if unrated."""
    if db_path is None:
        db_path = DB_PATH
    note = (note or "").strip() or None
    now = datetime.now(tz=timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute("UPDATE opportunity_ratings SET note = ?, updated_at = ? WHERE opportunity_id = ?",
                     (note, now, person_id))
        return _level_rating(conn.execute("SELECT * FROM opportunity_ratings WHERE opportunity_id = ?",
                                                  (person_id,)).fetchone())


def clear_level_rating(person_id: int, db_path: Optional[Path] = None) -> bool:
    """Forget a finding's rating, so it shows Claude's level again. False if there is no such finding."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        if conn.execute("SELECT 1 FROM opportunities WHERE id = ?", (person_id,)).fetchone() is None:
            return False
        conn.execute("DELETE FROM opportunity_ratings WHERE opportunity_id = ?", (person_id,))
        return True


def get_level_ratings(db_path: Optional[Path] = None) -> list[dict]:
    """Every rating, across loops, in the order they were first made, with the finding as
    the user saw it at rating time, whether or not it still exists. "rating" is the rating."""
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        found = conn.execute("SELECT * FROM opportunity_ratings ORDER BY created_at, opportunity_id").fetchall()
    return [{"id": r["opportunity_id"], "loop_id": r["loop_id"], "apps": json.loads(r["apps"]),
             "name": r["name"], "description": r["description"], "rationale": r["rationale"],
             "finding_ids": json.loads(r["finding_ids"]), "rating": _level_rating(r)} for r in found]


def save_idea(idea: dict, db_path: Optional[Path] = None) -> bool:
    """Save an idea. Returns True if saved, False if duplicate."""
    if db_path is None:
        db_path = DB_PATH
    try:
        with get_connection(db_path) as conn:
            conn.execute("""
                INSERT INTO ideas (
                    source_id, platform, source_type, parent_title, title, body,
                    url, channel, upvotes, post_created_at, scraped_at,
                    category, signal_strength, summary,
                    star_rating, theme, app_rating_count,
                    developer_reply_text, developer_replied_at,
                    bookmarked, notes
                ) VALUES (
                    :source_id, :platform, :source_type, :parent_title, :title, :body,
                    :url, :channel, :upvotes, :post_created_at, :scraped_at,
                    :category, :signal_strength, :summary,
                    :star_rating, :theme, :app_rating_count,
                    :developer_reply_text, :developer_replied_at,
                    :bookmarked, :notes
                )
            """, {
                "star_rating": None, "theme": None, "app_rating_count": None,
                "developer_reply_text": None, "developer_replied_at": None,
                "bookmarked": 0, "notes": None,
                **idea,
            })
        return True
    except sqlite3.IntegrityError:
        return False


def get_ideas(
    db_path: Optional[Path] = None,
    signal_strength: Optional[str] = None,
    source_type: Optional[str] = None,
    channel: Optional[str] = None,
    search: Optional[str] = None,
    bookmarked: Optional[bool] = None,
    platform: Optional[str] = None,
    theme: Optional[str] = None,
) -> list[dict]:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        query = "SELECT * FROM ideas WHERE 1=1"
        params: list = []
        if signal_strength:
            query += " AND signal_strength = ?"
            params.append(signal_strength)
        if source_type:
            query += " AND source_type = ?"
            params.append(source_type)
        if channel:
            query += " AND channel = ?"
            params.append(channel)
        if search:
            query += " AND (summary LIKE ? OR body LIKE ?)"
            params.extend([f"%{search}%", f"%{search}%"])
        if bookmarked is not None:
            query += " AND bookmarked = ?"
            params.append(1 if bookmarked else 0)
        if platform:
            query += " AND platform = ?"
            params.append(platform)
        if theme:
            query += " AND theme = ?"
            params.append(theme)
        query += " ORDER BY post_created_at DESC"
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def get_idea_by_id(idea_id: int, db_path: Optional[Path] = None) -> Optional[dict]:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM ideas WHERE id = ?", (idea_id,)
        ).fetchone()
        return dict(row) if row else None


def bookmark_idea(idea_id: int, bookmarked: bool, db_path: Optional[Path] = None) -> None:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE ideas SET bookmarked = ? WHERE id = ?",
            (1 if bookmarked else 0, idea_id)
        )


def update_notes(idea_id: int, notes: str, db_path: Optional[Path] = None) -> None:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        conn.execute("UPDATE ideas SET notes = ? WHERE id = ?", (notes, idea_id))


def get_seen_source_ids(app_id: str, db_path: Optional[Path] = None, *, loop_id: int) -> set[str]:
    with get_connection(db_path or DB_PATH) as conn:
        return {r[0] for r in conn.execute(
            "SELECT source_id FROM review_reads d JOIN raw_reviews r USING(source_id) "
            "WHERE d.loop_id=? AND r.app_id=?", (loop_id, app_id))}


def get_themes(db_path: Optional[Path] = None) -> list[dict]:
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT theme, COUNT(*) as count FROM ideas WHERE theme IS NOT NULL "
            "GROUP BY theme ORDER BY count DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def get_stats(db_path: Optional[Path] = None, loop_id: Optional[int] = None) -> dict:
    """Return headline stats: total reviews scraped + latest run info.

    When loop_id is given, scope to that loop's raw_reviews and runs; otherwise
    fall back to the legacy ideas-table count for backward compatibility.
    """
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        if loop_id is not None:
            total_reviews = conn.execute(
                "SELECT COUNT(*) FROM raw_reviews WHERE loop_id = ?", (loop_id,)
            ).fetchone()[0]
            latest_run = conn.execute(
                "SELECT findings_count, started_at, finished_at FROM runs "
                "WHERE status != 'running' AND loop_id = ? ORDER BY started_at DESC LIMIT 1",
                (loop_id,),
            ).fetchone()
        else:
            total_reviews = conn.execute(
                "SELECT COUNT(*) FROM ideas WHERE platform = 'appstore'"
            ).fetchone()[0]
            latest_run = conn.execute(
                "SELECT findings_count, started_at, finished_at FROM runs "
                "WHERE status != 'running' ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
    return {
        "total_reviews": total_reviews,
        "findings_this_run": (latest_run["findings_count"] if latest_run else 0),
        "last_run_at": (
            (latest_run["finished_at"] or latest_run["started_at"]) if latest_run else None
        ),
    }


def get_apps_db_info(db_path: Optional[Path] = None,
                     loop_id: Optional[int] = None) -> dict:
    """Return per-app last_scraped and findings_this_run keyed by app_id.

    Scoped to one loop when loop_id is given.
    """
    if db_path is None:
        db_path = DB_PATH
    loop_clause = " AND loop_id = ?" if loop_id is not None else ""
    loop_clause_where = " WHERE loop_id = ?" if loop_id is not None else ""
    loop_params = (loop_id,) if loop_id is not None else ()
    with connection(db_path) as conn:
        # Most recent completed run
        latest_run_row = conn.execute(
            "SELECT run_id FROM runs WHERE status != 'running'"
            + loop_clause + " ORDER BY started_at DESC LIMIT 1",
            loop_params,
        ).fetchone()
        latest_run_id = latest_run_row["run_id"] if latest_run_row else None

        # Last scraped per app across all runs
        last_scraped_rows = conn.execute(
            "SELECT app_id, app_name, MAX(scraped_at) as last_scraped, MAX(icon_url) as icon_url "
            "FROM run_app_results" + loop_clause_where + " GROUP BY app_id",
            loop_params,
        ).fetchall()
        result: dict = {
            row["app_id"]: {
                "app_name": row["app_name"],
                "last_scraped": row["last_scraped"],
                "icon_url": row["icon_url"],
                "findings_this_run": 0,
            }
            for row in last_scraped_rows
        }

        # Findings from latest run
        if latest_run_id:
            for row in conn.execute(
                "SELECT app_id, findings_count FROM run_app_results WHERE run_id = ?",
                (latest_run_id,),
            ).fetchall():
                if row["app_id"] in result:
                    result[row["app_id"]]["findings_this_run"] = row["findings_count"]

    return result


# ---------------------------------------------------------------------------
# Insights tab (plan section 8): each app's reviews split by topic. The "Unmet
# needs" chart needs no query of its own: get_people already returns each
# need's reviews per app.
# ---------------------------------------------------------------------------

# The AI filter's verdicts, strongest claim first. One review can sit in
# several themes under different verdicts (77 of Calorie's 442 do), and an
# app's topics have to add up to its reviews, so each review is counted once,
# under the first of its verdicts in this order. "Real needs wins" is the user's
# call (2026-10-19): a review that is both a bug report and a real need is a
# real need, because a need that also happens to break is still a need.
VERDICT_PRIORITY = ["keep", "bug", "pricing", "moderation_or_support",
                    "already_common", "too_vague"]

# Six verdicts, five topics: the two kinds of "not an opportunity, and not a
# complaint about the app either" read as one Other. The dashboard names and
# orders the topics (TOPICS in frontend/lib/charts.ts).
TOPIC_OF_VERDICT = {
    "keep": "keep",
    "bug": "bug",
    "pricing": "pricing",
    "moderation_or_support": "support",
    "already_common": "other",
    "too_vague": "other",
}


def get_chart_data(loop_id: int, db_path: Optional[Path] = None) -> dict:
    """The Insights tab's "Review topics by app": {"apps": [...]}, most reviews first.

    Each app has its 1-3★ reviews that the AI filter read, in full and newest
    first, under the one topic they count for (VERDICT_PRIORITY). The reviews
    are the counts: a block on the chart is as big as the list a click on it
    opens. 4–5★ reviews are left out, also where a loop reads them: the chart
    compares apps on what goes wrong. All five topics are always there, empty or not.

    filter_themes is the record of what reached the AI. `passed_prefilter` on
    raw_reviews is not: it is written per run under that run's rules, while an
    analysis re-reads the whole stored pool (438 vs 442 on Calorie, 2026-10-19).
    """
    if db_path is None:
        db_path = DB_PATH
    with get_connection(db_path) as conn:
        themes = conn.execute(
            "SELECT app_id, app_name, verdict, review_source_ids "
            "FROM filter_themes WHERE loop_id = ? ORDER BY scraped_at, id", (loop_id,)
        ).fetchall()
        # Every review a theme points at, newest first. By id and not by loop:
        # a review is stored once, under the first loop that fetched it.
        reviews = conn.execute(
            "SELECT source_id, star_rating, title, body, post_created_at, country, english_title, english_body FROM raw_reviews "
            "WHERE source_id IN (SELECT j.value FROM filter_themes t, json_each(t.review_source_ids) j "
            "WHERE t.loop_id = ?) AND COALESCE(star_rating, 1) <= 3 ORDER BY post_created_at DESC, source_id", (loop_id,)
        ).fetchall()

    # Oldest theme first, so a renamed app ends up under its newest name.
    name_of: dict[str, str] = {}
    app_of: dict[str, str] = {}
    verdicts_of: dict[str, set[str]] = defaultdict(set)
    for t in themes:
        name_of[t["app_id"]] = t["app_name"]
        for review_id in json.loads(t["review_source_ids"]):
            app_of[review_id] = t["app_id"]
            verdicts_of[review_id].add(t["verdict"])

    apps: dict[str, dict] = {}
    for r in reviews:
        app_id = app_of[r["source_id"]]
        strongest = next(v for v in VERDICT_PRIORITY if v in verdicts_of[r["source_id"]])
        app = apps.setdefault(app_id, {
            "app_id": app_id, "app_name": name_of[app_id], "review_count": 0,
            "topics": {topic: [] for topic in TOPIC_OF_VERDICT.values()},
        })
        app["review_count"] += 1
        app["topics"][TOPIC_OF_VERDICT[strongest]].append(_shown_review(r))
    return {"apps": sorted(apps.values(), key=lambda a: (-a["review_count"], a["app_name"].lower()))}
