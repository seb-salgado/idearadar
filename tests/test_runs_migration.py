import sqlite3
import subprocess
import sys

import pytest

from backend import storage as s


@pytest.fixture
def old(tmp_path):
    path = tmp_path / "old.db"
    s.init_findings_db(path)
    with s.get_connection(path) as c:
        c.executescript("""
            CREATE TABLE loops (id INTEGER PRIMARY KEY, name TEXT, created_at TEXT,
                schedule_from TEXT, agent_state TEXT DEFAULT '{}');
            INSERT INTO loops(id,name,created_at) VALUES
                (1,'Straße','a'), (2,' STRASSE ','b'), (3,'strasse 2','c');
            CREATE TABLE runs (id INTEGER PRIMARY KEY, run_id TEXT UNIQUE, loop_id INTEGER,
                started_at TEXT, status TEXT, notes TEXT, fetched_by_app TEXT);
            INSERT INTO runs VALUES (1,'r',1,'a','done',NULL,'{"7":3,"8":2}'),
                (2,'err',1,'b','error',NULL,NULL);
            CREATE TABLE run_app_results (id INTEGER PRIMARY KEY, run_id TEXT, loop_id INTEGER,
                app_id TEXT, app_name TEXT, status TEXT, scraped_at TEXT, reviews_scraped INTEGER,
                reviews_passed INTEGER, findings_count INTEGER);
            INSERT INTO run_app_results VALUES (1,'r',1,'7','A','ok','a',1,1,0),
                (2,'err',1,'7','A','error','b',1,0,0);
            INSERT INTO raw_reviews(source_id,loop_id,app_id,run_id,passed_prefilter,awaiting_analysis)
                VALUES ('ok',1,'7','r',1,0), ('filtered',1,'7','r',0,0),
                ('waiting',1,'7','r',1,1), ('failed',1,'7','err',1,0), ('unknown',1,'7','?',1,0);
            INSERT INTO filter_themes(run_id,loop_id,app_id,app_name,theme,verdict,review_source_ids,scraped_at)
                VALUES ('reread',2,'7','A','t','keep','["ok"]','c');
            INSERT INTO findings(run_id,loop_id,app_id,app_name,domain,need,description,evidence_quotes,
                frequency,scraped_at) VALUES ('reread',2,'7','A','d','n','d','[]',1,'c');
            INSERT INTO finding_reviews VALUES (1,'filtered');
            INSERT INTO finding_ratings(finding_id,verdict,created_at,updated_at) VALUES (1,'up','a','a');
            INSERT INTO opportunities(loop_id,name,description) VALUES (2,'n','d');
        """)
    return path


def test_preserve_legacy_evidence_and_reserve_names(old):
    for _ in range(2):
        s.init_findings_db(old)
        s.init_runs_db(old)
        s.init_loops_db(old)
        s.migrate_loop_id_columns(old)
    assert [s.get_loop(i, old)["name"] for i in [1, 2, 3]] == ["Straße", "STRASSE 3", "strasse 2"]
    with s.get_connection(old) as c:
        run = c.execute("SELECT * FROM runs WHERE run_id='r'").fetchone()
        assert run["legacy"] and run["state"] == "finished"
        assert all(run[k] is None for k in ("trigger", "scope", "steps", "result", "limits", "claude_was_called"))
        assert [tuple(r) for r in c.execute("SELECT app_id,state FROM run_app_results "
                                           "WHERE run_id='r' ORDER BY position")] == [
            ("7", "nothing_found"), ("8", "not_recorded")]
        assert set(map(tuple, c.execute("SELECT loop_id,source_id FROM review_reads"))) == {
            (1, "ok"), (2, "ok"), (2, "filtered")}
        c.execute("UPDATE runs SET state='starting' WHERE run_id='r'")
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE runs SET state='stopping' WHERE run_id='err'")


def test_the_feed_columns_are_added_once_and_left_empty(old):
    def rows():
        with s.get_connection(old) as c:
            return [dict(r) for r in c.execute("SELECT * FROM run_app_results ORDER BY id")]
    s.init_runs_db(old)
    first = rows()
    assert all(r["feed_end"] is None and r["feed_oldest_at"] is None for r in first)
    s.init_runs_db(old)
    assert rows() == first


def test_name_revision_and_limits(tmp_path):
    path = tmp_path / "db"
    s.init_loops_db(path)
    loop = s.create_loop({"name": "Straße"}, path)
    other = s.create_loop({"name": "Other"}, path)
    with pytest.raises(ValueError, match="name_taken"):
        s.create_loop({"name": " STRASSE "}, path)
    with pytest.raises(ValueError, match="name_taken"):
        s.update_loop(other, path, name="strasse")
    initial = s.get_loop(loop, path)
    assert initial["limits"] is None
    s.update_loop(loop, path, agent_state={"observations": "a"})
    assert s.get_loop(loop, path)["revision"] == initial["revision"]
    limits = {"max_age_days": 365, "max_reviews_per_app": None, "max_stars": 3}
    s.update_loop(loop, path, limits=limits)
    s.update_loop(loop, path, limits=limits)
    assert s.get_loop(loop, path)["revision"] == initial["revision"] + 1
    assert s.get_loop(loop, path)["limits"] == limits
    with pytest.raises(ValueError, match="invalid_limits"):
        s.update_loop(loop, path, limits=dict(limits, max_age_days=7))


def test_legacy_partial_saves_and_raw_only_apps(old):
    with s.get_connection(old) as c:
        c.execute("""INSERT INTO filter_themes(run_id,loop_id,app_id,app_name,theme,verdict,review_source_ids,scraped_at)
                     VALUES ('err',1,'7','A','t','keep','["failed"]','c')""")
        c.execute("""INSERT INTO raw_reviews(source_id,loop_id,app_id,app_name,run_id,passed_prefilter)
                     VALUES ('raw',1,'9','Old Name','r',0)""")
    s.init_runs_db(old)
    s.migrate_loop_id_columns(old)
    assert s.get_seen_source_ids("7", old, loop_id=1) == {"ok"}
    with s.get_connection(old) as c:
        assert tuple(c.execute("SELECT app_name,state FROM run_app_results WHERE app_id='9'").fetchone()) == (
            "Old Name", "not_recorded")


def test_legacy_duplicate_results_survive_and_new_duplicates_are_refused(old):
    with s.get_connection(old) as c:
        c.execute("INSERT INTO run_app_results VALUES (3,'r',1,'7','A','error','a',1,0,0)")
    s.init_runs_db(old)
    s.init_runs_db(old)
    with s.get_connection(old) as c:
        assert c.execute("SELECT count(*) FROM run_app_results WHERE run_id='r' AND app_id='7'").fetchone()[0] == 2
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("INSERT INTO run_app_results(run_id,app_id,status) VALUES ('r','7','ok')")


def test_partial_evidence_is_not_a_reread_batch(old):
    with s.get_connection(old) as c:
        c.execute("INSERT INTO run_app_results VALUES (3,'reread',2,'7','A','ok','c',116,116,1)")
    s.init_runs_db(old)
    s.migrate_loop_id_columns(old)
    with s.get_connection(old) as c:
        assert s.reviews_for_analysis(c, "reread", "7") == []
        assert len(s.reviews_for_analysis(c, "r", "7")) == 1


def test_legacy_serializer_uses_only_recorded_data(old):
    from backend import runs
    s.startup_db(old)
    s.update_loop(1, old, name="Today")
    run = runs.get("r", old)
    assert run["legacy"] and run["loop_name"] is None and run["result"] is None
    assert run["limits"] is None and run["steps"] is None and run["previous_run_at"] is None
    known, missing = run["apps"]
    assert known["state"] == "nothing_found" and known["reviews"] == 1
    assert missing["state"] == "not_recorded" and missing["findings"] is None and missing["reviews"] is None


def test_no_analysis_batch_without_an_outcome_table(old):
    with s.get_connection(old) as c:
        c.execute("DROP TABLE run_app_results")
        assert s.reviews_for_analysis(c, "r", "7") == []
