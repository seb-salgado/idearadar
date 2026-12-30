import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.appstore_scraper import prefilter_review
from backend.storage import get_connection, init_findings_db, init_loops_db, init_runs_db
from evals.import_labels import load_export, validate_prefilter_labels
from evals.prefilter_report import recommend, summarize, wilson
from evals.prefilter_set import classify, freeze_prefilter_set, rejection_reasons, sample

NOW = datetime(2026, 9, 21, tzinfo=timezone.utc)
LONG = " ".join(["word"] * 25)


def _days_ago(n, now=NOW):
    return (now - timedelta(days=n)).isoformat()


# ── rejection reasons ────────────────────────────────────────────────────────

@pytest.mark.parametrize("body,age", [
    (LONG, 5),                       # passes
    ("too short", 5),                # short
    (LONG, 400),                     # old
    (LONG + " too many ads", 5),     # noise
    ("buggy " + LONG, 400),          # old + noise
    (" ".join(["w"] * 20), 5),       # exactly 20 words passes
    (" ".join(["w"] * 19), 5),       # 19 words fails
    (LONG + " adventure", 5),        # "ad" inside a word is not a match
])
def test_reasons_agree_with_production_prefilter(body, age):
    now = datetime.now(tz=timezone.utc)
    review = {"body": body, "post_created_at": _days_ago(age, now)}
    reasons, _ = rejection_reasons(review, now, max_age_days=180)
    assert (not reasons) == prefilter_review(review, max_age_days=180)


def test_reports_every_rule_that_fires_and_the_matched_words():
    reasons, words = rejection_reasons({"body": "Ads and crashes", "post_created_at": _days_ago(400)}, NOW, 180)
    assert reasons == ["too_old", "too_short", "noise_word"]
    assert words == ["ads", "crashes"]


def test_age_is_measured_from_scrape_time_not_today():
    review = {"source_id": "s1", "app_name": "A", "body": LONG, "run_id": NOW.isoformat(),
              "post_created_at": _days_ago(100)}
    [r] = classify([review], max_age_days=180)
    assert r["stratum"] == "passed" and r["age_days"] == 100


# ── sampling ─────────────────────────────────────────────────────────────────

def _row(i, app, body, age=5):
    return {"source_id": f"s{i}", "app_name": app, "body": body, "title": "t", "star_rating": 2,
            "run_id": NOW.isoformat(), "post_created_at": _days_ago(age), "loop_name": "L"}


def _pool():
    rows, i = [], 0
    for app in ("A", "B", "C", "D", "E"):
        for word in ("ads", "bug", "crash", "glitch"):
            for _ in range(3):
                rows.append(_row(i, app, f"{LONG} {word}")); i += 1
        for _ in range(6):
            rows.append(_row(i, app, "short one")); i += 1
            rows.append(_row(i, app, LONG, age=400)); i += 1
            rows.append(_row(i, app, LONG)); i += 1
        rows.append(_row(i, app, "short ads", age=400)); i += 1  # multiple reasons
    return classify(rows, 180)


SIZES = {"noise_word": 8, "too_short": 6, "too_old": 6, "passed": 4}


def test_sample_sizes_caps_and_no_multi_reason_reviews():
    picked = sample(_pool(), sizes=SIZES, caps={"noise_word": 2, "too_short": 2, "too_old": 2, "passed": 1})
    counts = {s: sum(r["stratum"] == s for r in picked) for s in SIZES}
    assert counts == SIZES
    assert all(r["stratum"] != "multiple" for r in picked)
    for s in SIZES:
        per_app = {}
        for r in picked:
            if r["stratum"] == s:
                per_app[r["app"]] = per_app.get(r["app"], 0) + 1
        assert max(per_app.values()) <= (1 if s == "passed" else 2)


def test_noise_sample_covers_every_family():
    picked = sample(_pool(), sizes=SIZES)
    fams = [f for r in picked if r["stratum"] == "noise_word" for f in r["noise_families"]]
    assert {fams.count(f) for f in ("ads", "bug", "crash", "glitch")} == {2}


def test_sample_is_deterministic_and_seed_dependent():
    ids = lambda seed: [r["id"] for r in sample(_pool(), sizes=SIZES, seed=seed)]
    assert ids(1) == ids(1)
    assert ids(1) != ids(2)


def test_freeze_writes_dataset_and_never_overwrites(tmp_path):
    db = tmp_path / "t.db"
    init_findings_db(db); init_runs_db(db); init_loops_db(db)
    with get_connection(db) as conn:
        conn.execute("INSERT INTO loops (id, name, category, created_at) VALUES (1, 'L', 'c', 'x')")
        for i, body in enumerate([LONG, "short", LONG + " ads"]):
            conn.execute("INSERT INTO raw_reviews (source_id, app_name, body, title, star_rating, post_created_at, "
                         "run_id, passed_prefilter, loop_id) VALUES (?, 'A', ?, 't', 2, ?, ?, 0, 1)",
                         (f"s{i}", body, _days_ago(3), NOW.isoformat()))
    m = freeze_prefilter_set(db, tmp_path / "pv", 180, sizes={"noise_word": 4, "too_short": 1, "too_old": 1, "passed": 1})
    assert m["population"] == {"total": 3, "noise_word": 1, "passed": 1, "too_short": 1}
    reviews = json.loads((tmp_path / "pv" / "reviews.json").read_text())["reviews"]
    assert {r["stratum"] for r in reviews} == {"noise_word", "too_short", "passed"}
    assert reviews[0]["loop"] == "L"
    with pytest.raises(FileExistsError):
        freeze_prefilter_set(db, tmp_path / "pv", 180)


# ── report math ──────────────────────────────────────────────────────────────

def _rev(i, stratum, families=(), words=(), wc=25, age=10):
    return {"id": f"r{i}", "stratum": stratum, "noise_families": list(families), "noise_words": list(words),
            "word_count": wc, "age_days": age}


def test_wilson_interval():
    assert wilson(0, 0) is None
    lo, hi = wilson(5, 10)
    assert lo < 50 < hi and round(lo) == 24 and round(hi) == 76
    assert wilson(0, 10)[0] == 0.0


def test_rates_control_and_population_weighting():
    reviews = ([_rev(i, "noise_word", ["ads"], ["ads"]) for i in range(4)]
               + [_rev(10 + i, "too_short", wc=5) for i in range(2)]
               + [_rev(20 + i, "passed") for i in range(4)])
    user = {"r0": "yes", "r1": "no", "r2": "no", "r3": "no", "r10": "yes", "r11": "yes",
           "r20": "yes", "r21": "yes", "r22": "no", "r23": "no"}
    user = {k: {"label": v} for k, v in user.items()}
    out = summarize(reviews, {"noise_word": 300, "too_short": 100}, user)
    assert out["rules"]["noise_word"]["pct"] == 25.0
    assert out["rules"]["too_short"]["pct"] == 100.0
    assert out["rules"]["too_old"]["pct"] is None
    assert out["control_base_rate"]["pct"] == 50.0
    assert out["wrongly_dropped"]["sample"]["pct"] == 50.0           # 3 of 6
    assert out["wrongly_dropped"]["population_weighted_pct"] == 43.8  # (300·25 + 100·100) / 400
    assert out["rules"]["noise_word"]["est_real_needs_lost"] == 75
    assert out["rules"]["noise_word"]["by_word"]["ads"]["yes"] == 1
    assert out["rules"]["too_short"]["by_length"]["under 10 words"]["n"] == 2


def test_unlabelled_reviews_are_listed_not_counted():
    reviews = [_rev(0, "too_old"), _rev(1, "too_old")]
    out = summarize(reviews, {}, {"r0": {"label": "no"}})
    assert out["unlabelled"] == ["r1"]
    assert out["rules"]["too_old"]["n"] == 1


def _r(n, yes):
    return {"n": n, "yes": yes, "pct": round(100 * yes / n, 1)}


def test_recommend_drop_keep_borderline_and_too_few():
    assert recommend(_r(20, 8), 50.0, {})["verdict"] == "drop"           # 40% ≥ 25%
    assert recommend(_r(20, 1), 50.0, {})["verdict"] == "keep"           # 5% < 12.5%
    assert recommend(_r(20, 4), 50.0, {})["verdict"] == "keep (borderline)"  # 20%
    assert recommend(_r(5, 5), 50.0, {})["verdict"] == "not enough labels"
    assert recommend(_r(20, 5), None, {})["verdict"] == "not enough labels"


def test_recommend_narrow_when_subgroups_split():
    subs = {"ads": _r(10, 6), "crash": _r(10, 0), "bug": _r(3, 3)}  # bug too small to count
    rec = recommend(_r(23, 9), 50.0, subs)
    assert rec["verdict"] == "narrow"
    assert rec["stop_filtering"] == ["ads"] and rec["keep_filtering"] == ["crash"]


def test_claude_agreement_splits_blind_and_peeked():
    reviews = [_rev(i, "too_old") for i in range(4)]
    user = {"r0": {"label": "yes"}, "r1": {"label": "no"},
           "r2": {"label": "yes", "saw_claude": True}, "r3": {"label": "no", "saw_claude": True}}
    claude = {"r0": {"label": "yes"}, "r1": {"label": "yes"}, "r2": {"label": "yes"}, "r3": {"label": "no"}}
    a = summarize(reviews, {}, user, claude)["claude_agreement"]
    assert a["blind"] == {"n": 2, "agree_pct": 50.0, "claude_yes_user_no": 1, "claude_no_user_yes": 0}
    assert a["peeked"]["agree_pct"] == 100.0


# ── label import ─────────────────────────────────────────────────────────────

def test_import_reads_one_file_per_doc(tmp_path):
    (tmp_path / "pf_1.json").write_text(json.dumps({"label": "yes", "note": "", "saw_claude": False}))
    (tmp_path / "pf_2.json").write_text(json.dumps({"label": "no"}))
    docs = load_export(tmp_path)
    assert docs["pf_1"]["label"] == "yes" and set(docs) == {"pf_1", "pf_2"}
    validate_prefilter_labels(docs)
    (tmp_path / "pf_3.json").write_text(json.dumps({"label": "maybe"}))
    with pytest.raises(ValueError):
        validate_prefilter_labels(load_export(tmp_path))


def test_page_data_hides_why_a_review_was_rejected():
    from evals.prefilter_claude import page_data
    r = {**_rev(0, "noise_word", ["ads"], ["ads"]), "app": "A", "loop": "L", "stars": 1, "title": "t", "body": "b",
         "post_created_at": "2026-01-01", "reasons": ["noise_word"]}
    [shown] = page_data([r], {"r0": {"label": "yes", "reason": "x"}}, "v")["reviews"]
    assert set(shown) == {"id", "app", "loop", "stars", "title", "body", "claude"}
