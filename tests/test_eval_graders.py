from evals.graders import quote_accuracy, stability

REVIEWS = [
    {"title": "No offline", "body": "I surf remote spots with no cell signal and can’t check charts."},
    {"title": "Coach", "body": "I coach a team and there is no way to track multiple athletes at once."},
]


def need(quotes, indices, name="n"):
    return {"need": name, "evidence_quotes": quotes, "review_indices": indices}


# --- Eval 1: quote accuracy ---

def test_quote_in_its_cited_review_is_credited():
    out = {"unmet_needs": [need(["no cell signal"], [1])]}
    assert quote_accuracy(REVIEWS, out)["quotes"][0]["result"] == "credited"


def test_matching_ignores_case_whitespace_and_curly_quotes():
    out = {"unmet_needs": [need(["  I SURF remote spots  with no cell signal and can't check"], [1])]}
    assert quote_accuracy(REVIEWS, out)["quotes"][0]["result"] == "credited"


def test_matching_ignores_punctuation_and_spacing_around_it():
    reviews = [{"title": "", "body": 'It says 100 ( what does that mean?) and it’s “poor”.'}]
    out = {"unmet_needs": [need(["It says 100 (what does that mean?) and it's 'poor'"], [1])]}
    assert quote_accuracy(reviews, out)["quotes"][0]["result"] == "credited"


def test_dropping_words_from_the_middle_is_not_verbatim():
    out = {"unmet_needs": [need(["I coach a team and there is no way to track athletes"], [2])]}
    assert quote_accuracy(REVIEWS, out)["quotes"][0]["result"] == "not_found"


def test_ellipsis_joins_fragments_that_all_appear_in_order():
    out = {"unmet_needs": [need(["I coach a team… track multiple athletes"], [2]),
                           need(["track multiple athletes ... I coach a team"], [2])]}
    results = [q["result"] for q in quote_accuracy(REVIEWS, out)["quotes"]]
    assert results == ["credited", "not_found"]


def test_quote_from_a_different_review_is_misattributed():
    out = {"unmet_needs": [need(["no cell signal"], [2])]}
    assert quote_accuracy(REVIEWS, out)["quotes"][0]["result"] == "misattributed"


def test_invented_quote_is_not_found():
    out = {"unmet_needs": [need(["would pay $10 a month for this"], [1])]}
    assert quote_accuracy(REVIEWS, out)["quotes"][0]["result"] == "not_found"


def test_quote_accuracy_summary_rates():
    out = {"unmet_needs": [need(["no cell signal", "made up words"], [1]),
                           need(["no cell signal"], [2])]}
    summary = quote_accuracy(REVIEWS, out)
    assert summary["total"] == 3
    assert summary["credited"] == 1
    assert summary["misattributed"] == 1
    assert summary["not_found"] == 1


# --- Eval 2: stability ---

def test_identical_runs_are_fully_stable():
    run = {"unmet_needs": [need([], [1, 2, 3], "a"), need([], [4, 5], "b")]}
    assert stability([run, run, run])["score"] == 1.0


def test_needs_match_by_cited_reviews_not_by_name():
    a = {"unmet_needs": [need([], [1, 2, 3], "offline charts")]}
    b = {"unmet_needs": [need([], [1, 2, 3, 4], "download swell maps")]}
    assert stability([a, b])["score"] == 1.0


def test_needs_citing_different_reviews_do_not_match():
    a = {"unmet_needs": [need([], [1, 2], "x"), need([], [3, 4], "y")]}
    b = {"unmet_needs": [need([], [1, 2], "x"), need([], [7, 8], "z")]}
    # one of two needs matches on each side
    assert stability([a, b])["score"] == 0.5


def test_one_empty_run_drags_stability_down():
    full = {"unmet_needs": [need([], [1, 2], "x")]}
    empty = {"unmet_needs": []}
    assert stability([full, full, empty])["score"] == round(1 / 3, 3)


def test_all_empty_runs_have_no_stability_score():
    empty = {"unmet_needs": []}
    assert stability([empty, empty])["score"] is None


# --- an analyzer that chose "nothing qualifies" is not an empty failure ---

def _record(result, error=None):
    return {"result": result, "error": error, "stop_reason": "end_turn"}


def test_grade_batch_separates_chosen_none_from_failed_empty():
    from evals.score import grade_batch
    batch = {"split": "dev", "reviews": [{"title": "t", "body": "b"}]}
    triaged = {"triage": [{"theme": "crashes", "review_indices": [1], "verdict": "bug"}], "unmet_needs": []}
    records = [_record(triaged), _record({"unmet_needs": []}), _record({"unmet_needs": []}, error="bad JSON")]
    g = grade_batch(batch, records)
    assert g["no_findings_outputs"] == 1
    assert g["empty_outputs"] == 2
