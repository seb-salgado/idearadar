import json
import pytest
from tests.clicks import Clicks
from pathlib import Path
import backend.storage as storage_module
from backend.storage import (
    init_db, migrate_v2, init_findings_db, init_runs_db,
    create_run, append_run_log, finish_run, save_run_app_result,
    init_loops_db, migrate_loop_id_columns, create_loop, get_loop,
)

SAMPLE_IDEA = {
    "source_id": "test1",
    "platform": "hackernews",
    "source_type": "post",
    "parent_title": None,
    "title": "I wish this existed",
    "body": "Full post body text here",
    "url": "https://news.ycombinator.com/item?id=test1",
    "channel": None,
    "upvotes": 10,
    "post_created_at": "2026-01-01T00:00:00+00:00",
    "scraped_at": "2026-05-05T03:00:00+00:00",
    "category": "dev tool",
    "signal_strength": "high",
    "summary": "Users want a test automation tool",
}


@pytest.fixture(autouse=True)
def setup_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    migrate_v2(db_path)
    init_findings_db(db_path)
    init_runs_db(db_path)
    init_loops_db(db_path)
    migrate_loop_id_columns(db_path)
    monkeypatch.setattr(storage_module, "DB_PATH", db_path)


@pytest.fixture
def client():
    from backend.api import app
    return Clicks(app)


def test_list_ideas_returns_empty_list(client):
    response = client.get("/api/ideas")
    assert response.status_code == 200
    assert response.json() == []


def test_list_ideas_returns_saved_ideas(client):
    storage_module.save_idea(SAMPLE_IDEA)
    response = client.get("/api/ideas")
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["source_id"] == "test1"


def test_filter_by_signal_strength(client):
    storage_module.save_idea(SAMPLE_IDEA)
    response = client.get("/api/ideas?signal_strength=high")
    assert len(response.json()) == 1
    response = client.get("/api/ideas?signal_strength=low")
    assert len(response.json()) == 0


def test_filter_by_source_type(client):
    storage_module.save_idea(SAMPLE_IDEA)
    response = client.get("/api/ideas?source_type=post")
    assert len(response.json()) == 1
    response = client.get("/api/ideas?source_type=comment")
    assert len(response.json()) == 0


def test_get_idea_by_id(client):
    storage_module.save_idea(SAMPLE_IDEA)
    ideas = client.get("/api/ideas").json()
    idea_id = ideas[0]["id"]
    response = client.get(f"/api/ideas/{idea_id}")
    assert response.status_code == 200
    assert response.json()["source_id"] == "test1"


def test_get_idea_by_id_returns_404_for_missing(client):
    response = client.get("/api/ideas/999")
    assert response.status_code == 404


def test_toggle_bookmark(client):
    storage_module.save_idea(SAMPLE_IDEA)
    ideas = client.get("/api/ideas").json()
    idea_id = ideas[0]["id"]
    response = client.patch(f"/api/ideas/{idea_id}/bookmark", json={"bookmarked": True})
    assert response.status_code == 200
    assert response.json()["bookmarked"] is True

def test_toggle_bookmark_returns_404_for_missing(client):
    response = client.patch("/api/ideas/999/bookmark", json={"bookmarked": True})
    assert response.status_code == 404

def test_save_notes(client):
    storage_module.save_idea(SAMPLE_IDEA)
    ideas = client.get("/api/ideas").json()
    idea_id = ideas[0]["id"]
    response = client.patch(f"/api/ideas/{idea_id}/notes", json={"notes": "interesting idea"})
    assert response.status_code == 200
    assert response.json()["notes"] == "interesting idea"

def test_save_notes_returns_404_for_missing(client):
    response = client.patch("/api/ideas/999/notes", json={"notes": "test"})
    assert response.status_code == 404

def test_list_themes_returns_empty(client):
    response = client.get("/api/themes")
    assert response.status_code == 200
    assert response.json() == []

def test_list_ideas_filters_by_platform(client):
    storage_module.save_idea(SAMPLE_IDEA)  # platform = "hackernews"
    response = client.get("/api/ideas?platform=hackernews")
    assert len(response.json()) == 1
    response = client.get("/api/ideas?platform=appstore")
    assert len(response.json()) == 0


def test_filter_by_theme(client):
    appstore_idea = {
        "source_id": "appstore_123_456",
        "platform": "appstore",
        "source_type": "review",
        "parent_title": None,
        "title": "No offline mode",
        "body": "Useless without wifi",
        "url": "https://apps.apple.com/us/app/id123",
        "channel": "Notion",
        "upvotes": None,
        "post_created_at": "2024-03-15T10:00:00-07:00",
        "scraped_at": "2026-05-10T09:00:00+00:00",
        "category": "productivity",
        "signal_strength": "high",
        "summary": "Users want offline access",
        "star_rating": 2,
        "theme": "offline access",
        "app_rating_count": 50000,
        "developer_reply_text": None,
        "developer_replied_at": None,
        "bookmarked": 0,
        "notes": None,
    }
    storage_module.save_idea(appstore_idea)
    response = client.get("/api/ideas?theme=offline+access")
    assert len(response.json()) == 1
    response = client.get("/api/ideas?theme=dark+mode")
    assert len(response.json()) == 0


def _make_loop(**state_over):
    """Create a babies loop in the test DB (the only loop, so the default)."""
    agent_state = {
        "last_run": "2026-01-01T00:00:00+00:00",
        "low_signal_drop_threshold": 2,
        "observations": "test observations",
        "excluded_apps": [],
        "consecutive_low_signal": {"1077177456": {"name": "Glow Baby", "count": 1}},
        "apps_to_try_next": [{"id": "1555651469", "name": "Baby Connect"}],
    }
    agent_state.update(state_over)
    loop_id = create_loop({
        "name": "Baby trackers",
        "category": "babies",
        "curated_apps": ["1077177456", "1169136078"],
        "app_names": {},
        "agent_state": agent_state,
    }, db_path=storage_module.DB_PATH)
    return loop_id


@pytest.fixture
def loop():
    return _make_loop()


def _loop_state(loop_id):
    return get_loop(loop_id, db_path=storage_module.DB_PATH)


def test_get_agent_state_returns_weak_signal_apps(client, loop):
    response = client.get("/api/agent-state")
    assert response.status_code == 200
    data = response.json()
    assert data["active_domain"] == "babies"
    assert len(data["weak_signal_apps"]) == 1
    assert data["weak_signal_apps"][0] == {
        "id": "1077177456",
        "name": "Glow Baby",
        "count": 1,
    }


def test_add_app_returns_updated_state(client, loop):
    response = client.post("/api/apps/add", json={"id": "1555651469", "name": "Baby Connect"})
    assert response.status_code == 200
    data = response.json()
    ids_in_try_next = [a["id"] for a in data["apps_to_try_next"]]
    assert "1555651469" not in ids_in_try_next


def test_add_app_writes_id_to_curated_list(client, loop):
    client.post("/api/apps/add", json={"id": "1555651469", "name": "Baby Connect"})
    assert "1555651469" in _loop_state(loop)["curated_apps"]


def test_add_app_removes_from_apps_to_try_next(client, loop):
    client.post("/api/apps/add", json={"id": "1555651469", "name": "Baby Connect"})
    ids = [a["id"] for a in _loop_state(loop)["agent_state"]["apps_to_try_next"]]
    assert "1555651469" not in ids


def test_remove_app_removes_from_curated_list(client, loop):
    client.post("/api/apps/remove", json={"id": "1077177456"})
    assert "1077177456" not in _loop_state(loop)["curated_apps"]


def test_remove_app_adds_to_excluded(client, loop):
    client.post("/api/apps/remove", json={"id": "1077177456"})
    assert "1077177456" in _loop_state(loop)["agent_state"]["excluded_apps"]


def test_remove_app_clears_low_signal_entry(client, loop):
    client.post("/api/apps/remove", json={"id": "1077177456"})
    low_signal = _loop_state(loop)["agent_state"].get("consecutive_low_signal", {})
    assert "1077177456" not in low_signal


def test_remove_app_returns_updated_state(client, loop):
    response = client.post("/api/apps/remove", json={"id": "1077177456"})
    assert response.status_code == 200
    assert response.json()["weak_signal_apps"] == []


def test_apps_status_one_quiet_run_is_not_tagged(client, loop):
    """One run with no findings is a normal answer, so no tag yet."""
    glow = next(a for a in client.get("/api/apps/status").json() if a["app_id"] == "1077177456")
    assert glow["weak_signal"] is False


def test_apps_status_weak_signal_app_has_active_status(client):
    """An app with 2+ runs in a row with no findings stays active and gets the tag."""
    _make_loop(consecutive_low_signal={"1077177456": {"name": "Glow Baby", "count": 2}})
    response = client.get("/api/apps/status")
    assert response.status_code == 200
    glow = next((a for a in response.json() if a["app_id"] == "1077177456"), None)
    assert glow is not None
    assert glow["status"] == "active"
    assert glow["weak_signal"] is True


def test_apps_status_normal_active_app_has_no_weak_signal(client, loop):
    """An app in curated list with no low signal entry should have weak_signal=False."""
    response = client.get("/api/apps/status")
    huckleberry = next((a for a in response.json() if a["app_id"] == "1169136078"), None)
    assert huckleberry is not None
    assert huckleberry["status"] == "active"
    assert huckleberry["weak_signal"] is False


def test_apps_status_queued_app_has_weak_signal_false(client, loop):
    """Queued apps should have weak_signal=False."""
    response = client.get("/api/apps/status")
    baby_connect = next((a for a in response.json() if a["app_id"] == "1555651469"), None)
    assert baby_connect is not None
    assert baby_connect["status"] == "queued"
    assert baby_connect["weak_signal"] is False


def test_get_agent_state_excludes_zero_count_from_weak(client):
    _make_loop(consecutive_low_signal={"1077177456": {"name": "Glow Baby", "count": 0}})
    response = client.get("/api/agent-state")
    assert response.json()["weak_signal_apps"] == []


def test_get_runs_returns_empty_list(client):
    response = client.get("/api/runs")
    assert response.status_code == 200
    assert response.json() == []


def test_get_runs_returns_completed_runs(client):
    create_run("r1", "2026-05-30T10:00:00+00:00", db_path=storage_module.DB_PATH)
    finish_run("r1", "done", reviews_scraped=50, reviews_passed=20, findings_count=5, db_path=storage_module.DB_PATH)
    response = client.get("/api/runs")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["run_id"] == "r1"
    assert data[0]["status"] == "done"
    assert data[0]["reviews_scraped"] == 50
    assert "log" not in data[0]


def test_get_current_run_returns_null_when_no_active_run(client):
    response = client.get("/api/runs/current")
    assert response.status_code == 200
    assert response.json() is None


def test_get_current_run_returns_log_lines_for_active_run(client):
    create_run("r2", "2026-05-30T10:00:00+00:00", db_path=storage_module.DB_PATH)
    append_run_log("r2", "Starting scrape...", db_path=storage_module.DB_PATH)
    append_run_log("r2", "42 reviews fetched", db_path=storage_module.DB_PATH)
    response = client.get("/api/runs/current")
    assert response.status_code == 200
    data = response.json()
    assert data["run_id"] == "r2"
    assert data["status"] == "running"
    assert data["log_lines"] == ["Starting scrape...", "42 reviews fetched"]


def test_get_current_run_returns_null_after_run_finishes(client):
    create_run("r3", "2026-05-30T10:00:00+00:00", db_path=storage_module.DB_PATH)
    finish_run("r3", "done", db_path=storage_module.DB_PATH)
    response = client.get("/api/runs/current")
    assert response.status_code == 200
    assert response.json() is None


def test_get_run_detail_returns_404_for_unknown_run(client):
    response = client.get("/api/runs/nonexistent-run-id")
    assert response.status_code == 404


def test_get_run_returns_the_shared_shape(client):
    create_run("r4", "2026-05-30T10:00:00+00:00", db_path=storage_module.DB_PATH)
    append_run_log("r4", "Analyzing Surfline...", db_path=storage_module.DB_PATH)
    save_run_app_result({
        "run_id": "r4",
        "app_id": "1042770271",
        "app_name": "Surfline",
        "reviews_scraped": 30,
        "reviews_passed": 12,
        "findings_count": 3,
        "status": "ok",
        "error_message": None,
        "scraped_at": "2026-05-30T10:05:00+00:00",
    }, db_path=storage_module.DB_PATH)
    finish_run("r4", "done", reviews_scraped=30, reviews_passed=12, findings_count=3, db_path=storage_module.DB_PATH)
    response = client.get("/api/runs/r4")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "r4"
    assert data["state"] == "finished"
    # Written by a script that records no steps, so it reads like an old run.
    assert data["legacy"] and data["steps"] is None and data["result"] is None
    assert [(a["name"], a["state"]) for a in data["apps"]] == [("Surfline", "not_recorded")]


def test_get_runs_current_is_not_treated_as_run_id(client):
    """Verify route ordering: /current is handled before /{run_id}."""
    response = client.get("/api/runs/current")
    # No active run → 200 null. A run_id lookup would 404 instead.
    assert response.status_code == 200
    assert response.json() is None


def test_dismiss_app_removes_from_apps_to_try_next(client, loop):
    response = client.post("/api/apps/dismiss", json={"id": "1555651469"})
    assert response.status_code == 200
    ids = [a["id"] for a in _loop_state(loop)["agent_state"]["apps_to_try_next"]]
    assert "1555651469" not in ids


def test_dismiss_app_does_not_add_to_excluded(client, loop):
    client.post("/api/apps/dismiss", json={"id": "1555651469"})
    assert "1555651469" not in _loop_state(loop)["agent_state"].get("excluded_apps", [])


def test_dismiss_app_returns_200(client, loop):
    response = client.post("/api/apps/dismiss", json={"id": "1555651469"})
    assert response.status_code == 200


def _make_excluded_loop(low_signal=None):
    loop_id = create_loop({
        "name": "Baby trackers",
        "category": "babies",
        "curated_apps": ["1169136078"],
        "app_names": {},
        "agent_state": {
            "excluded_apps": ["9999999999"],
            "consecutive_low_signal": low_signal or {},
            "apps_to_try_next": [],
        },
    }, db_path=storage_module.DB_PATH)
    return loop_id


def test_restore_app_removes_from_excluded(client):
    loop_id = _make_excluded_loop()
    response = client.post("/api/apps/restore", json={"id": "9999999999"})
    assert response.status_code == 200
    assert "9999999999" not in _loop_state(loop_id)["agent_state"]["excluded_apps"]


def test_restore_app_adds_to_curated_list(client):
    loop_id = _make_excluded_loop()
    client.post("/api/apps/restore", json={"id": "9999999999"})
    assert "9999999999" in _loop_state(loop_id)["curated_apps"]


def test_restore_app_clears_consecutive_low_signal(client):
    loop_id = _make_excluded_loop(low_signal={"9999999999": {"name": "Test App", "count": 2}})
    client.post("/api/apps/restore", json={"id": "9999999999"})
    low_signal = _loop_state(loop_id)["agent_state"].get("consecutive_low_signal", {})
    assert "9999999999" not in low_signal


def test_restore_app_returns_updated_agent_state(client):
    _make_excluded_loop(low_signal={"9999999999": {"name": "Test App", "count": 2}})
    response = client.post("/api/apps/restore", json={"id": "9999999999"})
    assert response.status_code == 200
    data = response.json()
    assert "weak_signal_apps" in data
    assert "active_domain" in data
    assert "excluded_apps" in data


# ---------------------------------------------------------------------------
# Loops CRUD endpoints
# ---------------------------------------------------------------------------

def test_list_loops_empty(client):
    assert client.get("/api/loops").json() == []


def test_create_loop_starts_switched_off(client):
    response = client.post("/api/loops", json={"name": "Sleep apps", "category": "baby sleep"})
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Sleep apps"
    assert data["schedule_enabled"] == 0   # permission guarantee
    assert "is_active" not in data


def test_patch_loop_toggles_schedule(client):
    loop = client.post("/api/loops", json={"name": "First", "category": "a", "curated_apps": ["1"]}).json()
    client.patch(f"/api/loops/{loop['id']}", json={"schedule_enabled": True, "schedule_interval": "weekly"})
    assert get_loop(loop["id"], db_path=storage_module.DB_PATH)["schedule_enabled"] == 1


def test_delete_loop(client):
    loop = client.post("/api/loops", json={"name": "First", "category": "a"}).json()
    assert client.delete(f"/api/loops/{loop['id']}").status_code == 204
    assert get_loop(loop["id"], db_path=storage_module.DB_PATH) is None


def test_findings_scoped_by_loop_id_param(client):
    loop_a = client.post("/api/loops", json={"name": "A", "category": "a"}).json()
    loop_b = client.post("/api/loops", json={"name": "B", "category": "b"}).json()
    storage_module.save_finding({
        "run_id": "r1", "app_name": "App", "app_id": "1", "domain": "a",
        "need": "n", "description": "d", "evidence_quotes": "[]", "frequency": 1,
        "scraped_at": "2026-06-12T00:00:00+00:00", "loop_id": loop_a["id"],
    })
    assert len(client.get(f"/api/findings?loop_id={loop_a['id']}").json()) == 1
    assert len(client.get(f"/api/findings?loop_id={loop_b['id']}").json()) == 0


def test_create_loop_keeps_its_setup(client):
    plan = {"name": "Calorie trackers", "category": "calorie tracking",
            "apps": [{"id": "1", "name": "MyFitnessPal", "icon_url": None}], "estimate_usd": 0.28}
    response = client.post("/api/loops", json={
        "name": "Calorie trackers", "category": "calorie tracking",
        "curated_apps": ["1"], "app_names": {"1": "MyFitnessPal"},
        "setup": {"request": "MyFitnessPal and competitors",
                  "messages": [{"role": "user", "content": "MyFitnessPal and competitors"},
                               {"role": "assistant", "content": "Here's the plan.", "plan": plan}],
                  "plan": plan},
    })
    assert response.status_code == 200
    loop = response.json()
    setup = loop["agent_state"]["setup"]
    assert setup["request"] == "MyFitnessPal and competitors"
    assert setup["plan"]["apps"][0]["name"] == "MyFitnessPal"
    assert setup["started_at"] is None
    assert loop["schedule_enabled"] == 0


def test_create_loop_without_start_runs_nothing(client, monkeypatch):
    import backend.api as api_module
    started = []
    monkeypatch.setattr(api_module, "_start_run", started.append)
    response = client.post("/api/loops", json={"name": "Baby sleep apps", "category": "baby sleep"})
    assert response.status_code == 200
    assert started == []
    assert "setup" not in response.json()["agent_state"]


def test_loop_limits_and_name_conflicts(client):
    limits = {"max_age_days": 30, "max_reviews_per_app": 50, "max_stars": 3}
    loop = client.post("/api/loops", json={"name": "Straße", "category": "x", "curated_apps": ["1"],
                                          "limits": limits}).json()
    assert loop["limits"] == limits and loop["full_run_estimate_usd"] == 0.19
    conflict = client.post("/api/loops", json={"name": " STRASSE ", "category": "y"})
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "name_taken"
    url = f"/api/loops/{loop['id']}"
    bad = client.patch(url, json={"limits": dict(limits, max_stars=6)})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_limits"
    assert client.get(url).json()["revision"] == loop["revision"]
    assert client.patch(url, json={"limits": dict(limits, max_reviews_per_app=None)}).json()["full_run_estimate_usd"] == 0.64


def test_renaming_takes_the_names_a_new_loop_can_have(client):
    client.post("/api/loops", json={"name": "Straße", "category": "x"})
    url = f"/api/loops/{client.post('/api/loops', json={'name': 'Sleep', 'category': 'x'}).json()['id']}"
    before = client.get(url).json()
    for name, status, code in (("  ", 422, "invalid_loop"), ("a" * 101, 422, "invalid_loop"), ("\ud800", 422, "invalid_loop"),
                               (" STRASSE ", 409, "name_taken")):
        # As a browser sends it: httpx itself can't write half a character.
        answer = client.patch(url, content=json.dumps({"name": name}), headers={"Content-Type": "application/json"})
        assert (answer.status_code, answer.json()["detail"]["code"]) == (status, code), name
        assert client.get(url).json() == before
    assert storage_module.get_loop_events(before["id"]) == []

    renamed = client.patch(url, json={"name": "  Baby sleep "}).json()
    assert renamed["name"] == "Baby sleep" and renamed["revision"] == before["revision"] + 1
    # Its own name in other letters isn't taken, and the longest one fits.
    assert client.patch(url, json={"name": "BABY sleep"}).json()["name"] == "BABY sleep"
    assert client.patch(url, json={"name": " " + "é" * 100}).status_code == 200
    # The same name again is no news.
    client.patch(url, json={"name": "é" * 100 + " "})
    assert sorted(e["value"] for e in storage_module.get_loop_events(before["id"])) == sorted(["Baby sleep", "BABY sleep", "é" * 100])
    # Something else can change without a name.
    assert client.patch(url, json={"category": "y"}).json()["name"] == "é" * 100


def test_non_object_limits_are_refused_with_the_contract_error(client):
    response = client.post("/api/loops", json={"name": "a", "category": "x", "limits": "all"})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_limits"
    assert client.get("/api/loops").json() == []
