import sqlite3
import pytest
from backend.storage import (
    init_loops_db,
    init_findings_db,
    init_runs_db,
    create_loop,
    get_loop,
    get_loops,
    update_loop,
    delete_loop,
    get_first_loop,
    migrate_loop_id_columns,
    get_connection,
)

SAMPLE_LOOP = {
    "name": "Supplement scanners",
    "category": "supplement scanner apps",
    "curated_apps": ["1092799236", "1145935738"],
    "app_names": {"1092799236": "Yuka", "1145935738": "Cronometer"},
    "agent_state": {"observations": "looking good", "apps_to_try_next": []},
}


@pytest.fixture
def db(tmp_path):
    db_path = tmp_path / "test.db"
    init_loops_db(db_path)
    return db_path


def test_init_loops_db_creates_table(db):
    with get_connection(db) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        ]
    assert "loops" in tables


def test_create_and_get_loop_roundtrips_json(db):
    loop_id = create_loop(SAMPLE_LOOP, db)
    loop = get_loop(loop_id, db)
    assert loop["name"] == "Supplement scanners"
    assert loop["category"] == "supplement scanner apps"
    # JSON columns come back as Python objects, not strings
    assert loop["curated_apps"] == ["1092799236", "1145935738"]
    assert loop["app_names"]["1092799236"] == "Yuka"
    assert loop["agent_state"]["observations"] == "looking good"


def test_new_loop_has_scheduling_off_by_default(db):
    """Permission guarantee: a loop never autoruns until the user turns it on."""
    loop_id = create_loop(SAMPLE_LOOP, db)
    loop = get_loop(loop_id, db)
    assert loop["schedule_enabled"] == 0


def test_get_loops_returns_all_newest_first(db):
    first = create_loop({**SAMPLE_LOOP, "name": "First"}, db)
    second = create_loop({**SAMPLE_LOOP, "name": "Second"}, db)
    loops = get_loops(db)
    assert [l["id"] for l in loops] == [second, first]


def test_get_loop_returns_none_when_missing(db):
    assert get_loop(999, db) is None


def test_get_first_loop_is_the_oldest(db):
    a = create_loop({**SAMPLE_LOOP, "name": "A"}, db)
    create_loop({**SAMPLE_LOOP, "name": "B"}, db)
    assert get_first_loop(db)["id"] == a


def test_get_first_loop_returns_none_without_loops(db):
    assert get_first_loop(db) is None


def test_init_drops_the_old_is_active_column(tmp_path):
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("""CREATE TABLE loops (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, category TEXT,
            is_active INTEGER DEFAULT 0, schedule_enabled INTEGER DEFAULT 0,
            schedule_interval TEXT, curated_apps TEXT DEFAULT '[]',
            app_names TEXT DEFAULT '{}', agent_state TEXT DEFAULT '{}',
            created_at TEXT NOT NULL)""")
        conn.execute("INSERT INTO loops (name, is_active, schedule_enabled, created_at) "
                     "VALUES ('Old', 1, 1, '2026-01-01')")
    init_loops_db(db_path)
    loop = get_first_loop(db_path)
    assert "is_active" not in loop
    assert loop["name"] == "Old" and loop["schedule_enabled"] == 1


def test_update_loop_changes_scalar_and_json_fields(db):
    loop_id = create_loop(SAMPLE_LOOP, db)
    update_loop(
        loop_id,
        db,
        name="Renamed",
        schedule_enabled=True,
        agent_state={"observations": "updated", "apps_to_try_next": [{"id": "x"}]},
    )
    loop = get_loop(loop_id, db)
    assert loop["name"] == "Renamed"
    assert loop["schedule_enabled"] == 1
    assert loop["agent_state"]["observations"] == "updated"
    # untouched field preserved
    assert loop["category"] == "supplement scanner apps"


def test_delete_loop_deletes_its_data_but_keeps_ratings_and_shared_reviews(db):
    init_findings_db(db)
    init_runs_db(db)
    gone, other = create_loop(SAMPLE_LOOP, db), create_loop({**SAMPLE_LOOP, "name": "Other"}, db)
    with get_connection(db) as conn:
        def finding(fid, loop_id):
            conn.execute("INSERT INTO findings (id, run_id, app_name, app_id, domain, need, description, "
                         "evidence_quotes, frequency, scraped_at, loop_id) "
                         "VALUES (?, 'r', 'A', '1', 'd', 'n', 'd', '[]', 1, 't', ?)", (fid, loop_id))
        finding(1, gone)   # unrated: deleted
        finding(2, gone)   # rated: kept
        finding(3, other)
        for source_id, loop_id in (("only-gone", gone), ("rated", gone), ("shared", gone), ("o", other)):
            conn.execute("INSERT INTO raw_reviews (source_id, loop_id) VALUES (?, ?)", (source_id, loop_id))
        conn.executemany("INSERT INTO finding_reviews VALUES (?, ?)",
                         [(1, "only-gone"), (2, "rated"), (3, "shared"), (3, "o")])
        conn.execute("INSERT INTO finding_ratings (finding_id, verdict, created_at, updated_at) "
                     "VALUES (2, 'up', 't', 't')")
        for loop_id in (gone, other):
            conn.execute("INSERT INTO app_people (id, loop_id, app_id, app_name, name, description) "
                         "VALUES (?, ?, '1', 'A', 'n', 'd')", (loop_id, loop_id))
            conn.execute("INSERT INTO opportunities (loop_id, name, description) VALUES (?, 'n', 'd')", (loop_id,))
            conn.execute("INSERT INTO runs (run_id, started_at, status, loop_id) VALUES (?, 't', 'done', ?)",
                         (f"run-{loop_id}", loop_id))
            conn.execute("INSERT INTO run_app_results (run_id, app_id, app_name, status, scraped_at, loop_id) "
                         "VALUES (?, '1', 'A', 'ok', 't', ?)", (f"run-{loop_id}", loop_id))
            conn.execute("INSERT INTO filter_themes (run_id, loop_id, app_id, app_name, theme, verdict, "
                         "review_source_ids, scraped_at) VALUES ('r', ?, '1', 'A', 't', 'kept', '[]', 't')",
                         (loop_id,))
        conn.executemany("INSERT INTO app_people_findings VALUES (?, ?)", [(gone, 1), (other, 3)])
        conn.execute("INSERT INTO opportunity_ratings (opportunity_id, verdict, level, created_at, updated_at, "
                     "loop_id, apps, name, description, finding_ids) "
                     "VALUES (?, 'agree', 3, 't', 't', ?, '[]', 'n', 'd', '[1]')", (gone, gone))

    delete_loop(gone, db)

    with get_connection(db) as conn:
        def ids(sql):
            return sorted(r[0] for r in conn.execute(sql).fetchall())
        assert get_loop(gone, db) is None
        assert ids("SELECT id FROM findings") == [2, 3]
        assert ids("SELECT finding_id FROM finding_reviews") == [2, 3, 3]
        assert ids("SELECT source_id FROM raw_reviews") == ["o", "rated", "shared"]
        assert ids("SELECT finding_id FROM finding_ratings") == [2]
        assert ids("SELECT opportunity_id FROM opportunity_ratings") == [gone]
        assert ids("SELECT finding_id FROM app_people_findings") == [3]
        for table in ("app_people", "opportunities", "runs", "run_app_results", "filter_themes"):
            assert ids(f"SELECT loop_id FROM {table}") == [other], table


def test_migrate_loop_id_columns_adds_column_to_each_table(tmp_path):
    db_path = tmp_path / "test.db"
    init_findings_db(db_path)
    init_runs_db(db_path)
    migrate_loop_id_columns(db_path)
    with get_connection(db_path) as conn:
        for table in ("findings", "raw_reviews", "runs", "run_app_results"):
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
            assert "loop_id" in cols, f"loop_id missing from {table}"
