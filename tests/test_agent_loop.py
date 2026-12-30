from backend.agent import build_run_config, next_agent_state, update_no_findings_streaks, verify_suggested_apps

LOOP = {
    "id": 1,
    "name": "Supplement scanners",
    "category": "supplements",
    "curated_apps": ["1092799236", "1145935738"],
    "app_names": {"1092799236": "Yuka"},
    "agent_state": {
        "observations": "prior notes",
        "apps_to_try_next": [{"id": "x", "name": "X"}],
        "consecutive_low_signal": {"1145935738": {"name": "Cronometer", "count": 1}},
        "low_signal_drop_threshold": 2,
    },
}

GLOBALS = {"max_age_days": 90, "max_reviews_per_app": 50}


def test_build_run_config_puts_curated_apps_under_category():
    cfg = build_run_config(LOOP, GLOBALS)
    assert cfg["appstore"]["curated_lists"]["supplements"] == ["1092799236", "1145935738"]


def test_build_run_config_sets_active_domain_to_category():
    cfg = build_run_config(LOOP, GLOBALS)
    assert cfg["agent_state"]["active_domain"] == "supplements"


def test_build_run_config_carries_app_names_and_agent_state():
    cfg = build_run_config(LOOP, GLOBALS)
    assert cfg["agent_state"]["app_names"]["1092799236"] == "Yuka"
    assert cfg["agent_state"]["observations"] == "prior notes"
    assert cfg["agent_state"]["consecutive_low_signal"]["1145935738"]["count"] == 1


def test_build_run_config_applies_global_scrape_limits():
    cfg = build_run_config(LOOP, GLOBALS)
    assert cfg["appstore"]["max_age_days"] == 90
    assert cfg["appstore"]["max_reviews_per_app"] == 50


def test_build_run_config_leaves_out_the_old_drop_threshold():
    # Apps are no longer dropped, so the meta-analysis prompt shouldn't see a threshold.
    cfg = build_run_config(LOOP, GLOBALS)
    assert "low_signal_drop_threshold" not in cfg["agent_state"]
    assert LOOP["agent_state"]["low_signal_drop_threshold"] == 2  # the loop itself is untouched


def test_build_run_config_leaves_out_the_grouping_failure_count():
    # The count is bookkeeping for the dashboard, not something the meta-analysis should reason about.
    loop = {**LOOP, "agent_state": {**LOOP["agent_state"], "grouping_failures": 2}}
    cfg = build_run_config(loop, GLOBALS)
    assert "grouping_failures" not in cfg["agent_state"]
    assert loop["agent_state"]["grouping_failures"] == 2  # the loop itself is untouched


def test_build_run_config_does_not_mutate_loop_agent_state():
    cfg = build_run_config(LOOP, GLOBALS)
    cfg["agent_state"]["active_domain"] = "tampered"
    # the original loop dict must be untouched
    assert "active_domain" not in LOOP["agent_state"]


# --- update_no_findings_streaks: count quiet runs, never drop -----------------
#
# Decided 2026-10-02: a run with no findings no longer counts against an app.
# The new analyzer often answers "nothing worth building here" on purpose, and
# the cross-app comparison needs a stable set of competitors, so apps stay on a
# loop until the user removes them. The streak is kept only as information for the
# Details tab. "No data" runs (dedup exhaustion, scraper miss, analysis error)
# say nothing about the app, so they neither extend nor reset a streak.

PRIOR_STREAK = {"6504838951": {"name": "SuppCo", "count": 1}}


def _summary(app_id, app_name, findings, status):
    return [{"app_id": app_id, "app_name": app_name,
             "reviews_new": 0, "findings": findings, "status": status}]


def test_analyzed_with_no_findings_extends_the_streak():
    streaks = update_no_findings_streaks(_summary("6504838951", "SuppCo", 0, "ok"), {})
    assert streaks["6504838951"] == {"name": "SuppCo", "count": 1}


def test_streak_keeps_growing_past_the_old_drop_threshold():
    streaks = PRIOR_STREAK
    for _ in range(5):
        streaks = update_no_findings_streaks(_summary("6504838951", "SuppCo", 0, "ok"), streaks)
    assert streaks["6504838951"]["count"] == 6


def test_findings_end_the_streak():
    streaks = update_no_findings_streaks(_summary("6504838951", "SuppCo", 3, "ok"), PRIOR_STREAK)
    assert "6504838951" not in streaks


def test_no_data_runs_leave_the_streak_unchanged():
    for status in ("no_new_reviews", "no_reviews_fetched", "no_reviews_passed_prefilter", "error"):
        streaks = update_no_findings_streaks(_summary("6504838951", "SuppCo", 0, status), PRIOR_STREAK)
        assert streaks["6504838951"]["count"] == 1, status


def test_input_streaks_are_not_mutated():
    prior = {"6504838951": {"name": "SuppCo", "count": 1}}
    update_no_findings_streaks(_summary("6504838951", "SuppCo", 0, "ok"), prior)
    assert prior == {"6504838951": {"name": "SuppCo", "count": 1}}


def test_entry_with_empty_app_id_is_ignored():
    assert update_no_findings_streaks(_summary("", "Mystery", 0, "ok"), {}) == {}


# --- next_agent_state: what a run saves when it ends -------------------------
#
# Built on the loop as it is at the END of the run (re-read from the DB), so a
# Remove or Restore the user clicked while the run was going isn't undone. The run
# only owns observations, apps_to_try_next, the streaks and last_run.

LATEST = {
    "curated_apps": ["1092799236", "1145935738"],
    "agent_state": {
        "observations": "old notes",
        "excluded_apps": ["999"],
        "apps_to_try_next": [],
        "consecutive_low_signal": {"1145935738": {"name": "Cronometer", "count": 1}},
        "low_signal_drop_threshold": 2,
    },
}
RUN = _summary("1145935738", "Cronometer", 0, "ok")


def _next(**over):
    kwargs = {"observations": "new notes", "apps_to_try_next": [], "last_run": "2026-10-02T00:00:00+00:00"}
    kwargs.update(over)
    return next_agent_state(LATEST, RUN, **kwargs)


def test_next_agent_state_keeps_what_user_changed_during_the_run():
    state = _next()
    assert state["excluded_apps"] == ["999"]


def test_next_agent_state_sets_the_keys_the_run_owns():
    state = _next()
    assert state["observations"] == "new notes"
    assert state["last_run"] == "2026-10-02T00:00:00+00:00"
    assert state["consecutive_low_signal"]["1145935738"]["count"] == 2


def test_next_agent_state_drops_the_old_threshold_key():
    assert "low_signal_drop_threshold" not in _next()


def test_next_agent_state_skips_excluded_listed_and_malformed_suggestions():
    state = _next(apps_to_try_next=[
        {"id": "999", "name": "Excluded"},
        {"id": "1092799236", "name": "Already listed"},
        {"name": "No id"},
        {"id": "555", "name": "New"},
        "777",
        {"id": "888"},
        {"id": "not-a-number", "name": "Bad"},
    ])
    assert state["apps_to_try_next"] == [
        {"id": "555", "name": "New"},
        {"id": "777", "name": "777"},
        {"id": "888", "name": "888"},
    ]


def test_next_agent_state_does_not_mutate_the_loop():
    _next()
    assert LATEST["agent_state"]["observations"] == "old notes"
    assert LATEST["agent_state"]["consecutive_low_signal"]["1145935738"]["count"] == 1


def test_next_agent_state_keeps_streaks_only_for_listed_apps():
    # An app the user removed mid-run is still in the run's summary; its streak
    # must not come back.
    state = next_agent_state(LATEST, _summary("9", "Removed mid-run", 0, "ok"),
                             observations="", apps_to_try_next=[], last_run="t")
    assert "9" not in state["consecutive_low_signal"]


def test_next_agent_state_stores_suggestion_ids_as_strings_once():
    state = _next(apps_to_try_next=[{"id": 555, "name": "New"}, {"id": "555", "name": "Dup"}, 777])
    assert state["apps_to_try_next"] == [{"id": "555", "name": "New"}, {"id": "777", "name": "777"}]


def _waiting(*queue):
    return {**LATEST, "agent_state": {**LATEST["agent_state"], "apps_to_try_next": list(queue)}}


def _suggest(loop, *apps):
    return next_agent_state(loop, RUN, observations="", apps_to_try_next=list(apps), last_run="t")["apps_to_try_next"]


def test_next_agent_state_keeps_a_suggestion_until_it_is_answered():
    old = {"id": "555", "name": "Old", "reason": "Why"}
    assert _suggest(_waiting(old)) == [old]
    assert [a["id"] for a in _suggest(_waiting(old), {"id": "777", "name": "New"})] == ["555", "777"]


def test_next_agent_state_takes_a_new_reason_but_keeps_the_checked_name():
    old = {"id": "555", "name": "Checked: Name", "called": "Checked", "reason": "Old"}
    assert _suggest(_waiting(old), {"id": 555, "name": "Guess", "called": "Checkd", "reason": " New "}) == [
        {"id": "555", "name": "Checked: Name", "called": "Checkd", "reason": "New"}]
    assert _suggest(_waiting(old), {"id": 555, "name": "Guess", "called": "Guess"}) == [old]


# --- verify_suggested_apps ---

def test_verify_suggested_apps_keeps_the_reason():
    kept, _ = verify_suggested_apps(
        [{"id": "997079492", "name": "Windy.app", "called": "Windy", "reason": "Why"}], lookup=fake_lookup)
    assert kept == [{"id": "997079492", "name": "Windy.app — Wind, Tides, Radar", "called": "Windy", "reason": "Why"}]


APP_STORE = {
    "997079492": "Windy.app — Wind, Tides, Radar",
    "545519333": "Amazon Prime Video",
}


def fake_lookup(app_id):
    return APP_STORE.get(app_id)


def test_verify_suggested_apps_keeps_a_real_app_under_its_app_store_name():
    kept, dropped = verify_suggested_apps(
        [{"id": "997079492", "name": "Windy.app"}], lookup=fake_lookup)
    assert kept == [{"id": "997079492", "name": "Windy.app — Wind, Tides, Radar"}]
    assert dropped == []


def test_verify_suggested_apps_drops_an_id_with_no_app():
    kept, dropped = verify_suggested_apps(
        [{"id": "310633202", "name": "MyFitnessPal"}], lookup=fake_lookup)
    assert kept == []
    assert len(dropped) == 1 and "MyFitnessPal" in dropped[0]


def test_verify_suggested_apps_drops_an_id_that_is_a_different_app():
    kept, dropped = verify_suggested_apps(
        [{"id": "545519333", "name": "Adobe Premiere Rush"}], lookup=fake_lookup)
    assert kept == []
    assert "Amazon Prime Video" in dropped[0]


def test_verify_suggested_apps_keeps_a_suggestion_named_only_by_its_id():
    # next_agent_state names a suggestion by its id when Claude gave no name
    kept, _ = verify_suggested_apps(
        [{"id": "545519333", "name": "545519333"}], lookup=fake_lookup)
    assert kept == [{"id": "545519333", "name": "Amazon Prime Video"}]


def test_verify_suggested_apps_drops_a_suggestion_it_could_not_check():
    def failing_lookup(app_id):
        raise TimeoutError("App Store did not answer")
    kept, dropped = verify_suggested_apps(
        [{"id": "997079492", "name": "Windy.app"}], lookup=failing_lookup)
    assert kept == []
    assert len(dropped) == 1
