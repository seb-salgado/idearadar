import pytest
import json
from unittest.mock import MagicMock
from backend.analyzer import create_client, analyze_app_batch, run_meta_analysis, _extract_domain, MODEL


def make_mock_client(response_text: str):
    client = MagicMock()
    message = MagicMock()
    content_block = MagicMock()
    content_block.type = "text"
    content_block.text = response_text
    message.content = [content_block]
    client.messages.create.return_value = message
    return client


BATCH_RESPONSE = json.dumps({
    "app": "Surfline",
    "unmet_needs": [
        {
            "need": "offline swell chart access",
            "description": "Users want to download charts for breaks with no cell signal",
            "evidence_quotes": ["I surf spots with no signal", "Would pay for offline maps"],
            "review_indices": [1],
        },
        {
            "need": "multi-athlete session tracking",
            "description": "Coaches need to track conditions for multiple surfers simultaneously",
            "evidence_quotes": ["I coach a team", "No way to track my students"],
            "review_indices": [2],
        },
    ],
})

SAMPLE_REVIEWS = [
    {"body": "I surf remote spots with no cell signal and cannot check charts at all ever", "title": "No offline mode", "star_rating": 2},
    {"body": "I coach a surfing team and there is no way to track multiple athletes at once", "title": "Team features missing", "star_rating": 1},
]


def test_analyze_app_batch_returns_app_name():
    client = make_mock_client(BATCH_RESPONSE)
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert result["app"] == "Surfline"


def test_analyze_app_batch_returns_unmet_needs_list():
    client = make_mock_client(BATCH_RESPONSE)
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert isinstance(result["unmet_needs"], list)
    assert len(result["unmet_needs"]) == 2


def test_analyze_app_batch_each_need_has_required_fields():
    client = make_mock_client(BATCH_RESPONSE)
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    for need in result["unmet_needs"]:
        assert "need" in need
        assert "description" in need
        assert "evidence_quotes" in need
        assert "frequency" in need


def test_analyze_app_batch_uses_sonnet_model():
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    call_args = client.messages.create.call_args
    assert "sonnet" in call_args.kwargs["model"]


def test_analyze_app_batch_uses_zero_temperature_on_sonnet_4_6(monkeypatch):
    monkeypatch.setattr("backend.analyzer.MODEL", "claude-sonnet-4-6")
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert client.messages.create.call_args.kwargs["temperature"] == 0


def test_analyze_app_batch_sends_no_temperature_on_newer_models(monkeypatch):
    # Sonnet 5.5 rejects temperature.
    monkeypatch.setattr("backend.analyzer.MODEL", "claude-sonnet-5-5")
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert "temperature" not in client.messages.create.call_args.kwargs


def test_analyze_app_batch_reads_text_after_thinking_block():
    client = make_mock_client(BATCH_RESPONSE)
    message = client.messages.create.return_value
    thinking = MagicMock(type="thinking", spec=["type"])
    message.content = [thinking] + message.content
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert len(result["unmet_needs"]) == 2


def test_analyze_app_batch_sends_effort_only_when_set(monkeypatch):
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert "effort" not in client.messages.create.call_args.kwargs["extra_body"]["output_config"]

    monkeypatch.setattr("backend.analyzer.EFFORT", "low")
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    output_config = client.messages.create.call_args.kwargs["extra_body"]["output_config"]
    assert output_config["effort"] == "low"
    assert output_config["format"]["type"] == "json_schema"


def test_analyze_app_batch_includes_app_name_in_prompt():
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    call_args = client.messages.create.call_args
    prompt = call_args.kwargs["messages"][0]["content"]
    assert "Surfline" in prompt


def test_analyze_app_batch_includes_review_bodies_in_prompt():
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    call_args = client.messages.create.call_args
    prompt = call_args.kwargs["messages"][0]["content"]
    assert "no cell signal" in prompt


def test_analyze_app_batch_returns_empty_needs_on_no_signal():
    empty_response = json.dumps({"app": "DawnPatrol", "unmet_needs": []})
    client = make_mock_client(empty_response)
    result = analyze_app_batch(client, "DawnPatrol", "sports", SAMPLE_REVIEWS)
    assert result["unmet_needs"] == []


# --- frequency is computed from review_indices, not trusted from the model ---

def test_analyze_app_batch_frequency_counts_review_indices():
    client = make_mock_client(BATCH_RESPONSE)
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert result["unmet_needs"][0]["frequency"] == 1
    assert result["unmet_needs"][1]["frequency"] == 1


def test_analyze_app_batch_frequency_ignores_out_of_range_indices():
    response = json.dumps({
        "app": "Surfline",
        "unmet_needs": [{
            "need": "offline swell chart access",
            "description": "d",
            "evidence_quotes": [],
            "review_indices": [1, 2, 99],
        }],
    })
    client = make_mock_client(response)
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert result["unmet_needs"][0]["frequency"] == 2


def test_analyze_app_batch_frequency_defaults_to_one_when_no_indices():
    response = json.dumps({
        "app": "Surfline",
        "unmet_needs": [{
            "need": "offline swell chart access",
            "description": "d",
            "evidence_quotes": [],
        }],
    })
    client = make_mock_client(response)
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert result["unmet_needs"][0]["frequency"] == 1


def test_analyze_app_batch_prompt_requests_review_indices_not_estimate():
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    prompt = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "review_indices" in prompt
    assert "do not estimate" in prompt


META_RESPONSE = """
agent_state:
  last_run: "2026-05-11"
  active_domain: "surfing"
  low_signal_drop_threshold: 2
  consecutive_low_signal:
    dawn_patrol: 1
  observations: "Surfline shows strong demand for offline access."
  apps_to_try_next:
    - "Surfnow"

appstore:
  max_age_days: 90
  max_reviews_per_app: 50
  curated_lists:
    surfing:
      - "1042770271"
"""

SAMPLE_CONFIG_YAML = """
agent_state:
  active_domain: "surfing"
  apps_to_try_next: []
appstore:
  max_age_days: 90
"""

SAMPLE_FINDINGS = [
    {"app_name": "Surfline", "need": "offline swell chart access", "frequency": 12},
]


def test_run_meta_analysis_returns_yaml_string():
    client = make_mock_client(META_RESPONSE)
    result = run_meta_analysis(client, SAMPLE_CONFIG_YAML, SAMPLE_FINDINGS)
    assert isinstance(result, str)
    assert len(result) > 0


def test_run_meta_analysis_uses_sonnet_model():
    client = make_mock_client(META_RESPONSE)
    run_meta_analysis(client, SAMPLE_CONFIG_YAML, SAMPLE_FINDINGS)
    call_args = client.messages.create.call_args
    assert "sonnet" in call_args.kwargs["model"]


def test_run_meta_analysis_includes_findings_in_prompt():
    client = make_mock_client(META_RESPONSE)
    run_meta_analysis(client, SAMPLE_CONFIG_YAML, SAMPLE_FINDINGS)
    call_args = client.messages.create.call_args
    prompt = call_args.kwargs["messages"][0]["content"]
    assert "offline swell chart access" in prompt


def test_run_meta_analysis_includes_current_config_in_prompt():
    client = make_mock_client(META_RESPONSE)
    run_meta_analysis(client, SAMPLE_CONFIG_YAML, SAMPLE_FINDINGS)
    call_args = client.messages.create.call_args
    prompt = call_args.kwargs["messages"][0]["content"]
    assert "active_domain" in prompt


def test_run_meta_analysis_does_not_ask_to_change_the_age_window():
    # The window is fixed in config.yaml for every loop (decided 2026-10-02).
    client = make_mock_client(META_RESPONSE)
    run_meta_analysis(client, SAMPLE_CONFIG_YAML, SAMPLE_FINDINGS)
    prompt = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "Should max_age_days be adjusted" not in prompt


# --- MODEL constant ---

def test_model_constant_contains_sonnet():
    assert "sonnet" in MODEL


# --- _extract_domain() tests ---

def test_extract_domain_reads_double_quoted_value():
    yaml = 'agent_state:\n  active_domain: "babies"\n'
    assert _extract_domain(yaml) == "babies"


def test_extract_domain_reads_unquoted_value():
    yaml = "agent_state:\n  active_domain: surfing\n"
    assert _extract_domain(yaml) == "surfing"


def test_extract_domain_reads_single_quoted_value():
    yaml = "agent_state:\n  active_domain: 'babies'\n"
    assert _extract_domain(yaml) == "babies"


def test_extract_domain_returns_default_when_absent():
    yaml = "agent_state:\n  last_run: null\n"
    assert _extract_domain(yaml) == "surfing"


# --- analyze_app_batch JSON error recovery ---

# A failed analysis must raise, not return zero findings: an empty result would
# look like a deliberate "nothing worth building here" run.

def test_analyze_app_batch_raises_on_malformed_json():
    client = make_mock_client("this is not json {{{")
    with pytest.raises(ValueError, match="BrokenApp"):
        analyze_app_batch(client, "BrokenApp", "health", SAMPLE_REVIEWS)


def test_analyze_app_batch_raises_when_reply_is_cut_off():
    client = make_mock_client(BATCH_RESPONSE)
    client.messages.create.return_value.stop_reason = "max_tokens"
    with pytest.raises(ValueError, match="max_tokens"):
        analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)


def test_analyze_app_batch_leaves_room_for_eight_findings():
    client = make_mock_client(BATCH_RESPONSE)
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert client.messages.create.call_args.kwargs["max_tokens"] >= 16000


# --- Phase 8: opportunity-oriented prompt ---

def opp_need(score, indices, need="offline swell chart access"):
    return {
        "user": "surfers at remote breaks", "need": need, "description": "d",
        "evidence_quotes": ["no cell signal"], "review_indices": indices,
        "hard_to_fix": {"test": "none", "why": "w"},
        "workaround": None, "pay_or_switch": None, "intensity": None, "counter_evidence": None,
        "opportunity_score": score, "opportunity_rationale": "r",
    }


def opp_response(*needs, triage=None):
    return json.dumps({"app": "Surfline",
                       "triage": triage if triage is not None else [{"theme": "t", "review_indices": [1], "verdict": "keep"}],
                       "unmet_needs": list(needs)})


def test_analyzer_prompt_asks_for_opportunity_score_not_business_potential():
    client = make_mock_client(opp_response())
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    prompt = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "opportunity_score" in prompt
    assert "business_potential" not in prompt


def test_analyzer_prompt_uses_max_age_days_not_hardcoded_90():
    client = make_mock_client(opp_response())
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS, max_age_days=150)
    prompt = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "last 150 days" in prompt
    assert "90 days" not in prompt


def test_analyzer_asks_for_structured_output():
    client = make_mock_client(opp_response())
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    fmt = client.messages.create.call_args.kwargs["extra_body"]["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    need_schema = fmt["schema"]["properties"]["unmet_needs"]["items"]
    assert "opportunity_score" in need_schema["required"]
    assert "triage" in fmt["schema"]["required"]


def test_analyzer_caps_one_review_opportunity_at_two():
    client = make_mock_client(opp_response(opp_need(4, [1])))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert result["unmet_needs"][0]["opportunity_score"] == 2


def test_analyzer_sorts_findings_by_opportunity_score():
    client = make_mock_client(opp_response(opp_need(2, [1, 2], "low"), opp_need(3, [1, 2], "high")))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert [n["need"] for n in result["unmet_needs"]] == ["high", "low"]


def test_analyzer_no_findings_keeps_triage_so_it_is_not_an_error():
    triage = [{"theme": "crashes", "review_indices": [1, 2], "verdict": "bug"}]
    client = make_mock_client(opp_response(triage=triage))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert result["unmet_needs"] == []
    assert result["triage"] == triage


def test_analyze_app_batch_raises_on_refusal():
    client = make_mock_client(opp_response())
    client.messages.create.return_value.stop_reason = "refusal"
    with pytest.raises(ValueError, match="refused"):
        analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)


def test_run_meta_analysis_explains_the_no_data_statuses():
    client = make_mock_client(META_RESPONSE)
    app_results = [
        {"app_id": "1", "app_name": "A", "reviews_new": 0, "findings": 0, "status": "no_reviews_fetched"},
        {"app_id": "2", "app_name": "B", "reviews_new": 0, "findings": 0, "status": "no_reviews_passed_prefilter"},
    ]
    run_meta_analysis(client, SAMPLE_CONFIG_YAML, SAMPLE_FINDINGS, app_results)
    prompt = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "'no_reviews_passed_prefilter' = " in prompt
    # The scraper keeps 1–3★ reviews only, so an app with only 4–5★ reviews
    # in the feed also comes back with nothing.
    assert "may not be indexed yet" not in prompt


# --- Person-first findings (spec 2026-10-03) ---

def _prompt():
    client = make_mock_client(opp_response())
    analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    return client.messages.create.call_args.kwargs["messages"][0]["content"]


def test_prompt_names_the_need_and_keeps_audience_separate():
    prompt = _prompt()
    assert "Name the user only when it is essential to understand the need" in prompt
    assert "the separate user field carries the full audience" in prompt
    assert "Never name this app's feature, screen or setting" in prompt


def test_prompt_treats_feelings_as_needs_not_vague():
    assert "is not vague when you can say who they are and what they need" in _prompt()


def test_prompt_always_rejects_paid_complaints():
    prompt = _prompt()
    assert "Exception: keep it only if" not in prompt
    assert "a complaint that something costs money is never an opportunity" in prompt


def test_prompt_keeps_lone_reviews_that_show_a_person():
    prompt = _prompt()
    assert "A single review is enough for a finding when it shows who the person is" in prompt
    assert "Skip a feature request (score 1)" not in prompt
    assert "Return at most 8 findings" in prompt


def test_prompt_checks_hard_to_fix_against_a_few_releases():
    assert ("could this app's team ship it in a few releases without losing money? "
            "If yes, the test is none.") in _prompt()


def test_analyzer_keeps_one_review_findings():
    client = make_mock_client(opp_response(opp_need(1, [1], "a"), opp_need(1, [1, 2], "b")))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert sorted(n["need"] for n in result["unmet_needs"]) == ["a", "b"]


def test_prompt_judges_the_ask_not_the_person_in_triage():
    prompt = _prompt()
    line = ("Who is asking never rescues a bug or pricing theme: if what they want is for the app to work, "
            "be accurate, or cost less, it is a bug or pricing, whoever they are.")
    assert line in prompt
    assert prompt.index(line) < prompt.index('Otherwise the verdict is "keep".')


def test_prompt_says_a_distinct_user_alone_is_not_different_user():
    assert ("Being a distinct kind of user is not enough on its own: "
            "what they need must clash with the app's core design.") in _prompt()


# --- Only kept themes become findings ---

def test_analyzer_drops_findings_from_rejected_themes():
    triage = [{"theme": "kept", "review_indices": [1], "verdict": "keep"},
              {"theme": "crashes", "review_indices": [2], "verdict": "bug"}]
    client = make_mock_client(opp_response(opp_need(2, [1], "kept need"), opp_need(3, [2], "from a bug theme"),
                                           triage=triage))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert [n["need"] for n in result["unmet_needs"]] == ["kept need"]


def test_analyzer_keeps_a_finding_that_shares_one_review_with_a_kept_theme():
    triage = [{"theme": "kept", "review_indices": [1], "verdict": "keep"},
              {"theme": "crashes", "review_indices": [2], "verdict": "bug"}]
    client = make_mock_client(opp_response(opp_need(2, [1, 2], "mixed"), triage=triage))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert [n["need"] for n in result["unmet_needs"]] == ["mixed"]


def test_analyzer_keeps_findings_when_there_is_no_triage():
    client = make_mock_client(BATCH_RESPONSE)
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert len(result["unmet_needs"]) == len(json.loads(BATCH_RESPONSE)["unmet_needs"])


def test_analyzer_drops_every_finding_when_triage_kept_nothing():
    triage = [{"theme": "crashes", "review_indices": [1, 2], "verdict": "bug"}]
    client = make_mock_client(opp_response(opp_need(3, [1, 2], "written anyway"), triage=triage))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert result["unmet_needs"] == []
    assert result["triage"] == triage


def test_analyzer_keeps_findings_when_triage_is_empty():
    client = make_mock_client(opp_response(opp_need(2, [2], "a"), triage=[]))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert [n["need"] for n in result["unmet_needs"]] == ["a"]


def test_analyzer_tolerates_malformed_triage_entries():
    triage = ["keep", None, {"theme": "t", "review_indices": None, "verdict": "keep"},
              {"theme": "u", "review_indices": [1], "verdict": "keep"}]
    client = make_mock_client(opp_response(opp_need(2, [1], "a"), triage=triage))
    result = analyze_app_batch(client, "Surfline", "sports", SAMPLE_REVIEWS)
    assert [n["need"] for n in result["unmet_needs"]] == ["a"]
