import json
from unittest.mock import MagicMock

import pytest

from backend import analyzer
from backend.matcher import OUTPUT_SCHEMA, build_matcher_prompt

EMPTY = {"rows": [], "opportunities": []}


def finding(fid, app_id="1", app_name="BitePal", need="people who feel judged about their weight",
            reviews=("s1",), score=2):
    return {"id": fid, "app_id": app_id, "app_name": app_name, "need": need, "description": "d",
            "evidence_quotes": ["the raccoon judged me"], "score": score,
            "signals": {"user": "people who feel judged", "hard_to_fix": {"test": "different_user", "why": "w"},
                        "workaround": None, "pay_or_switch": None, "intensity": '"judging me" [3]',
                        "counter_evidence": None},
            "review_ids": list(reviews)}


def row(key, app_id="1", app_name="BitePal", opp="o1", findings=(1,), reviews=("s1",), manual=False, score=2):
    return {"key": key, "id": int(key[1:]), "app_id": app_id, "app_name": app_name, "name": f"name {key}",
            "description": "d", "score": score, "rationale": "r", "opportunity_key": opp, "manual": manual,
            "last_new_review_at": None, "seen_at": None, "finding_ids": list(findings), "review_ids": list(reviews)}


def opp(key, row_keys, score=2):
    return {"key": key, "id": int(key[1:]), "name": f"person {key}", "description": "d", "score": score,
            "display_score": score, "rationale": "r", "signals": {}, "manual": False, "row_keys": list(row_keys)}


def test_prompt_lists_existing_rows_people_and_new_findings():
    state = {"rows": [row("r5")], "opportunities": [opp("o1", ["r5"])]}
    prompt = build_matcher_prompt("Calorie tracker apps", "calorie tracking", state,
                                  [finding(12, app_id="2", app_name="MyFitnessPal")])
    assert 'r5 · BitePal · "name r5" · score 2 · 1 review · in o1' in prompt
    assert 'o1 · "person o1" · score 2 · rows: r5' in prompt
    assert "f12 · MyFitnessPal · 1 review · score 2" in prompt
    assert "need: people who feel judged about their weight" in prompt


def test_prompt_says_none_yet_when_nothing_is_grouped():
    assert build_matcher_prompt("Loop", "cat", EMPTY, [finding(1)]).count("(none yet)") == 2


def test_prompt_defines_a_person_and_the_cross_app_score():
    prompt = build_matcher_prompt("Loop", "cat", EMPTY, [finding(1)])
    assert 'A "person" here is a need that one new product could serve' in prompt
    assert "even if the reviewers are different kinds of users" in prompt
    assert "or (people only) the same person in two or more apps" in prompt
    assert "A complaint that something costs money is never an opportunity" in prompt


def test_schema_requires_rows_and_people():
    assert OUTPUT_SCHEMA["required"] == ["rows", "people"]
    person = OUTPUT_SCHEMA["properties"]["people"]["items"]
    assert person["properties"]["score"]["enum"] == [0, 1, 2, 3, 4]
    assert "row_keys" in person["required"]


def test_a_row_with_no_person_says_so():
    state = {"rows": [row("r5", opp=None)], "opportunities": []}
    assert "in no person yet" in build_matcher_prompt("Loop", "cat", state, [finding(1)])


def test_quotes_with_a_double_quote_are_escaped():
    f = finding(1)
    f["evidence_quotes"] = ['it said "you failed"']
    assert '"it said \\"you failed\\""' in build_matcher_prompt("Loop", "cat", EMPTY, [f])


def test_missing_signals_read_as_null_not_none():
    prompt = build_matcher_prompt("Loop", "cat", EMPTY, [finding(1)])
    assert "workaround: null" in prompt
    assert "None" not in prompt


def test_prompt_shows_existing_rows_and_people_evidence():
    r = row("r5")
    r["description"] = "someone who can't log meals without feeling judged"
    o = opp("o1", ["r5"])
    o["signals"] = {"hard_to_fix": {"test": "different_user", "why": "w"}, "intensity": "q"}
    prompt = build_matcher_prompt("Loop", "cat", {"rows": [r], "opportunities": [o]}, [finding(1)])
    assert 'description: "someone who can\'t log meals without feeling judged"' in prompt
    assert 'hard_to_fix: "different_user": "w"' in prompt
    assert 'intensity: "q"' in prompt
    assert "pay_or_switch: null" in prompt


def _schema_nodes(node):
    """Every dict inside a JSON schema, however deeply nested."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _schema_nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _schema_nodes(value)


def _check_structured_output_rules(schema):
    for node in _schema_nodes(schema):
        if "properties" in node:
            assert node.get("additionalProperties") is False
            assert sorted(node["required"]) == sorted(node["properties"])
        for unsupported in ("minimum", "maximum", "minLength"):
            assert unsupported not in node


def test_matcher_schema_follows_the_structured_output_rules():
    _check_structured_output_rules(OUTPUT_SCHEMA)


def test_analyzer_schema_follows_the_structured_output_rules():
    _check_structured_output_rules(analyzer.OUTPUT_SCHEMA)


def test_prompt_keeps_old_quotes_and_isolates_zero_rows():
    prompt = build_matcher_prompt("Loop", "cat", EMPTY, [finding(1)])
    assert "copy a quote from the findings or the existing people" in prompt
    assert "A row scored 0 is evidence for no one: give it a person of its own." in prompt


from backend.matcher import match_findings, validate_match


def make_client(result, stop_reason="end_turn"):
    client = MagicMock()
    msg = MagicMock()
    block = MagicMock(type="text")
    block.text = result if isinstance(result, str) else json.dumps(result)
    msg.content = [block]
    msg.stop_reason = stop_reason
    client.messages.create.return_value = msg
    return client


def person(row_keys, key="new", score=3, name="people who feel judged about their weight"):
    return {"opportunity_key": key, "row_keys": row_keys, "name": name, "description": "d",
            "hard_to_fix": {"test": "different_user", "why": "w"}, "workaround": None, "pay_or_switch": None,
            "intensity": "q", "counter_evidence": None, "score": score, "rationale": "r"}


def new_row(key, finding_ids, score=2, name="people who feel judged about their weight"):
    return {"key": key, "finding_ids": finding_ids, "name": name, "description": "d", "score": score,
            "rationale": "r"}


def test_match_findings_returns_the_checked_plan():
    plan = {"rows": [new_row("new-1", [1])], "people": [person(["new-1"])]}
    assert match_findings(make_client(plan), "Loop", "cat", EMPTY, [finding(1)]) == plan


def test_match_findings_asks_for_structured_output():
    client = make_client({"rows": [new_row("new-1", [1])], "people": []})
    match_findings(client, "Loop", "cat", EMPTY, [finding(1)])
    fmt = client.messages.create.call_args.kwargs["extra_body"]["output_config"]["format"]
    assert fmt == {"type": "json_schema", "schema": OUTPUT_SCHEMA}


def test_match_findings_raises_when_cut_off():
    with pytest.raises(ValueError, match="max_tokens"):
        match_findings(make_client("{", stop_reason="max_tokens"), "Loop", "cat", EMPTY, [finding(1)])


def test_every_new_finding_must_be_placed():
    with pytest.raises(ValueError, match="not placed"):
        validate_match({"rows": [new_row("new-1", [1])], "people": []}, EMPTY, [finding(1), finding(2)])


def test_a_finding_cannot_be_in_two_rows():
    plan = {"rows": [new_row("new-1", [1]), new_row("new-2", [1])], "people": []}
    with pytest.raises(ValueError, match="more than one row"):
        validate_match(plan, EMPTY, [finding(1)])


def test_a_row_never_mixes_apps():
    plan = {"rows": [new_row("new-1", [1, 2])], "people": []}
    with pytest.raises(ValueError, match="mixes apps"):
        validate_match(plan, EMPTY, [finding(1, app_id="1"), finding(2, app_id="2")])


def test_an_existing_row_only_takes_findings_from_its_app():
    state = {"rows": [row("r5", app_id="1")], "opportunities": [opp("o1", ["r5"])]}
    with pytest.raises(ValueError, match="mixes apps"):
        validate_match({"rows": [new_row("r5", [2])], "people": []}, state, [finding(2, app_id="2")])


def test_unknown_keys_are_rejected():
    with pytest.raises(ValueError, match="row key"):
        validate_match({"rows": [new_row("r9", [1])], "people": []}, EMPTY, [finding(1)])
    with pytest.raises(ValueError, match="unknown row"):
        validate_match({"rows": [new_row("new-1", [1])], "people": [person(["r9"])]}, EMPTY, [finding(1)])
    with pytest.raises(ValueError, match="person key"):
        validate_match({"rows": [new_row("new-1", [1])], "people": [person(["new-1"], key="o9")]},
                       EMPTY, [finding(1)])


def test_a_row_cannot_be_in_two_people():
    plan = {"rows": [new_row("new-1", [1])], "people": [person(["new-1"]), person(["new-1"])]}
    with pytest.raises(ValueError, match="more than one person"):
        validate_match(plan, EMPTY, [finding(1)])


def test_a_partial_plan_on_saved_state_is_accepted():
    # The prompt lists only people that change; a saved person the plan leaves out is fine.
    state = {"rows": [row("r5"), row("r6", app_id="2", app_name="MFP", findings=(2,))],
             "opportunities": [opp("o1", ["r5", "r6"])]}
    plan = {"rows": [new_row("r5", [7]), new_row("new-1", [8])], "people": [person(["r5", "new-1"])]}
    validate_match(plan, state, [finding(7), finding(8, app_id="3", app_name="Cal AI")])


def test_match_findings_checks_the_plan():
    with pytest.raises(ValueError, match="not placed"):
        match_findings(make_client({"rows": [], "people": []}), "Loop", "cat", EMPTY, [finding(1)])


from backend.matcher import apply_match


def test_new_findings_start_rows_and_people():
    f1 = finding(1, reviews=("s1", "s2"))
    f2 = finding(2, app_id="2", app_name="MyFitnessPal", reviews=("s3",))
    plan = {"rows": [new_row("new-1", [1], score=3), new_row("new-2", [2])],
            "people": [person(["new-1", "new-2"], score=4)]}
    state, removed = apply_match(EMPTY, [f1, f2], plan, now="t1")
    assert [r["key"] for r in state["rows"]] == ["r1", "r2"]
    assert state["rows"][0]["review_ids"] == ["s1", "s2"]
    assert state["rows"][0]["last_new_review_at"] == "t1"
    [o] = state["opportunities"]
    assert o["key"] == "o1" and o["id"] is None and o["row_keys"] == ["r1", "r2"]
    assert o["display_score"] == 5  # a 4 seen in two apps
    assert {r["opportunity_key"] for r in state["rows"]} == {"o1"}
    assert removed == []


def test_a_new_run_adds_reviews_to_the_existing_row():
    state = {"rows": [row("r5", reviews=("s1",))], "opportunities": [opp("o1", ["r5"])]}
    plan = {"rows": [new_row("r5", [7], score=3, name="renamed")], "people": [person(["r5"], key="o1", score=3)]}
    new_state, _ = apply_match(state, [finding(7, reviews=("s1", "s9"))], plan, now="t2")
    [r] = new_state["rows"]
    assert r["finding_ids"] == [1, 7] and r["review_ids"] == ["s1", "s9"]
    assert r["name"] == "renamed" and r["score"] == 3 and r["last_new_review_at"] == "t2"
    assert new_state["opportunities"][0]["id"] == 1
    assert state["rows"][0]["finding_ids"] == [1]  # the input state is not modified


def test_a_3_needs_two_reviews():
    plan = {"rows": [new_row("new-1", [1], score=4)], "people": [person(["new-1"], score=4)]}
    state, _ = apply_match(EMPTY, [finding(1, reviews=("s1",))], plan, now="t")
    assert state["rows"][0]["score"] == 2
    assert state["opportunities"][0]["score"] == 2 and state["opportunities"][0]["display_score"] == 2


def test_a_4_in_one_app_shows_as_4():
    plan = {"rows": [new_row("new-1", [1], score=4)], "people": [person(["new-1"], score=4)]}
    state, _ = apply_match(EMPTY, [finding(1, reviews=("s1", "s2"))], plan, now="t")
    assert state["opportunities"][0]["display_score"] == 4


def test_rows_left_out_keep_their_person_or_get_their_own():
    state = {"rows": [row("r5"), row("r6", app_id="2", app_name="MFP", opp=None, findings=(2,))],
             "opportunities": [opp("o1", ["r5"])]}
    plan = {"rows": [new_row("new-1", [3])], "people": [person(["new-1"])]}
    new_state, removed = apply_match(state, [finding(3, app_id="3", app_name="Cal AI")], plan, now="t")
    homes = {r["key"]: r["opportunity_key"] for r in new_state["rows"]}
    assert homes["r5"] == "o1"
    assert homes["r6"] not in (None, "o1", homes["r7"])
    assert removed == []


def test_the_users_manual_placement_wins():
    state = {"rows": [row("r5", manual=True), row("r6", app_id="2", app_name="MFP", opp="o2", findings=(2,))],
             "opportunities": [opp("o1", ["r5"]), opp("o2", ["r6"])]}
    plan = {"rows": [], "people": [person(["r5", "r6"], key="o2")]}
    new_state, removed = apply_match(state, [], plan, now="t")
    assert {r["key"]: r["opportunity_key"] for r in new_state["rows"]} == {"r5": "o1", "r6": "o2"}
    assert removed == []


def test_people_left_empty_are_removed():
    state = {"rows": [row("r5"), row("r6", app_id="2", app_name="MFP", opp="o2", findings=(2,))],
             "opportunities": [opp("o1", ["r5"]), opp("o2", ["r6"])]}
    plan = {"rows": [], "people": [person(["r5", "r6"], key="o1")]}
    new_state, removed = apply_match(state, [], plan, now="t")
    assert [o["key"] for o in new_state["opportunities"]] == ["o1"]
    assert removed == [2]


def test_a_zero_row_gets_a_person_of_its_own():
    f1 = finding(1, reviews=("s1", "s2"))
    f2 = finding(2, app_id="2", app_name="MyFitnessPal", reviews=("s3",))
    plan = {"rows": [new_row("new-1", [1], score=3), new_row("new-2", [2], score=0)],
            "people": [person(["new-1", "new-2"], score=4)]}
    state, _ = apply_match(EMPTY, [f1, f2], plan, now="t")
    homes = {r["key"]: r["opportunity_key"] for r in state["rows"]}
    assert homes["r1"] != homes["r2"]
    real = next(o for o in state["opportunities"] if o["row_keys"] == ["r1"])
    assert real["display_score"] == 4  # one app once the hidden row is out, so not 5
    hidden = next(o for o in state["opportunities"] if o["row_keys"] == ["r2"])
    assert hidden["score"] == 0 and hidden["display_score"] == 0


def test_a_zero_row_user_placed_stays_put():
    state = {"rows": [row("r5"), row("r6", app_id="2", app_name="MFP", opp="o1", findings=(2,), manual=True, score=0)],
             "opportunities": [opp("o1", ["r5", "r6"])]}
    new_state, _ = apply_match(state, [], {"rows": [], "people": []}, now="t")
    assert {r["key"]: r["opportunity_key"] for r in new_state["rows"]} == {"r5": "o1", "r6": "o1"}


def test_a_row_dropped_from_a_listed_person_stays_with_it():
    # Guards against Claude forgetting an old row; to move a row it lists it under another person.
    state = {"rows": [row("r5"), row("r6", app_id="2", app_name="MFP", findings=(2,))],
             "opportunities": [opp("o1", ["r5", "r6"])]}
    new_state, removed = apply_match(state, [], {"rows": [], "people": [person(["r5"], key="o1")]}, now="t")
    assert {r["key"]: r["opportunity_key"] for r in new_state["rows"]} == {"r5": "o1", "r6": "o1"}
    assert removed == []


def test_a_person_whose_rows_are_all_zero_is_hidden():
    plan = {"rows": [new_row("new-1", [1], score=0)], "people": [person(["new-1"], score=2)]}
    state, _ = apply_match(EMPTY, [finding(1)], plan, now="t")
    assert state["opportunities"][0]["score"] == 0 and state["opportunities"][0]["display_score"] == 0


def test_a_manual_zero_row_does_not_lift_the_display_score():
    state = {"rows": [row("r5", reviews=("s1", "s2"), score=4),
                      row("r6", app_id="2", app_name="MFP", findings=(2,), manual=True, score=0)],
             "opportunities": [opp("o1", ["r5", "r6"], score=4)]}
    new_state, _ = apply_match(state, [], {"rows": [], "people": [person(["r5"], key="o1", score=4)]}, now="t")
    [o] = new_state["opportunities"]
    assert o["row_keys"] == ["r5", "r6"] and o["display_score"] == 4


def test_prompt_says_where_a_lost_row_goes():
    assert "A row a person loses must be in another listed person" in build_matcher_prompt("L", "c", EMPTY, [finding(1)])


def test_any_unsaved_person_key_means_a_new_person():
    # Claude labels new people "new-A", "new-B"... as well as "new"; only "o<n>" keys mean saved people.
    plan = {"rows": [new_row("new-1", [1]), new_row("new-2", [2])],
            "people": [person(["new-1"], key="new-A"), person(["new-2"], key="new-B")]}
    findings = [finding(1), finding(2, app_id="2", app_name="MFP")]
    validate_match(plan, EMPTY, findings)
    state, _ = apply_match(EMPTY, findings, plan, now="t")
    assert sorted(o["key"] for o in state["opportunities"]) == ["o1", "o2"]


def test_a_row_placed_twice_stays_in_the_bigger_group():
    # Claude sometimes lists a row as a person of its own and again inside the group it merged it into.
    plan = {"rows": [new_row("new-1", [1]), new_row("new-2", [2])],
            "people": [person(["new-1"], key="new-A"), person(["new-2", "new-1"], key="new-B")]}
    client = make_client(plan)
    result = match_findings(client, "Loop", "cat", EMPTY, [finding(1), finding(2, app_id="2", app_name="MFP")])
    assert [p["row_keys"] for p in result["people"]] == [["new-2", "new-1"]]


def test_people_citing_rows_that_dont_exist_lose_them():
    plan = {"rows": [new_row("new-1", [1])], "people": [person(["new-1", "new-9"], key="new-A")]}
    result = match_findings(make_client(plan), "Loop", "cat", EMPTY, [finding(1)])
    assert result["people"][0]["row_keys"] == ["new-1"]


def test_prompt_keys_new_rows_by_their_first_finding():
    # "new-1" read like finding f1 and Claude mixed them up; "new-f12" can't be.
    assert 'keyed "new-f" plus the id of its first finding' in build_matcher_prompt("L", "c", EMPTY, [finding(1)])


def test_prompt_guards_against_bundling_unrelated_fixes():
    prompt = build_matcher_prompt("L", "c", EMPTY, [finding(1)])
    assert "a product that would just bundle several unrelated fixes does not count" in prompt
    assert "Name the user only when it is essential to understand the need" in prompt
    assert "put the full audience in the description" in prompt


def test_prompt_names_rows_per_app_and_shared_people_in_their_own_words():
    # Rows shared one cross-app wording, and the shared name then copied it (2026-10-11).
    prompt = build_matcher_prompt("L", "c", EMPTY, [finding(1)])
    assert "so each app's row reads as its own version of the need" in prompt
    assert "never repeat a row's name word for word" in prompt


def test_matcher_model_is_set_separately(monkeypatch):
    monkeypatch.setattr("backend.matcher.MATCHER_MODEL", "claude-opus-5-5")
    monkeypatch.setattr("backend.matcher.MATCHER_EFFORT", "high")
    client = make_client({"rows": [new_row("new-1", [1])], "people": []})
    match_findings(client, "Loop", "cat", EMPTY, [finding(1)])
    kwargs = client.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-opus-5-5" and "temperature" not in kwargs
    assert kwargs["extra_body"]["output_config"]["effort"] == "high"
    assert kwargs["max_tokens"] >= 24000  # newer models think, and thinking counts against max_tokens


def test_matcher_keeps_temperature_0_on_sonnet_4_6(monkeypatch):
    monkeypatch.setattr("backend.matcher.MATCHER_MODEL", "claude-sonnet-4-6")
    monkeypatch.setattr("backend.matcher.MATCHER_EFFORT", None)
    client = make_client({"rows": [new_row("new-1", [1])], "people": []})
    match_findings(client, "Loop", "cat", EMPTY, [finding(1)])
    kwargs = client.messages.create.call_args.kwargs
    assert kwargs["temperature"] == 0 and "effort" not in kwargs["extra_body"]["output_config"]


def test_matching_defaults_to_opus(monkeypatch):
    # Matching is a judgment task; Opus passed 4 of 6 checks where Sonnet passed 1.
    import importlib
    import backend.matcher as matcher
    monkeypatch.delenv("MATCHER_MODEL", raising=False)
    assert importlib.reload(matcher).MATCHER_MODEL == "claude-opus-5-5"
