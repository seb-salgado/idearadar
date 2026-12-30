import json

import pytest

from backend.storage import get_chart_data, init_findings_db, save_filter_theme, save_raw_review

LOOP = 3


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    init_findings_db(path)
    return path


def add_review(db, source_id, loop_id=LOOP, passed=True, posted="2026-10-01", stars=1):
    save_raw_review({"source_id": source_id, "channel": "BitePal", "body": f"body {source_id}", "title": "t",
                     "star_rating": stars, "post_created_at": posted, "url": "/id1"},
                    passed, "run1", db_path=db, loop_id=loop_id)


def add_theme(db, verdict, review_ids, app_id="1", app_name="BitePal", loop_id=LOOP,
              scraped_at="2026-10-04T00:00:00+00:00"):
    return save_filter_theme({"run_id": "run1", "loop_id": loop_id, "app_id": app_id, "app_name": app_name,
                              "theme": "theme", "verdict": verdict,
                              "review_source_ids": json.dumps(review_ids), "scraped_at": scraped_at},
                             db_path=db)


def topics_of(app):
    return {topic: [r["source_id"] for r in reviews] for topic, reviews in app["topics"].items()}


def test_each_app_gets_its_own_topics_most_reviews_first(db):
    for i in range(4):
        add_review(db, f"s{i}")
    add_theme(db, "bug", ["s0"], app_id="1", app_name="Small")
    add_theme(db, "keep", ["s1"], app_id="2", app_name="Big")
    add_theme(db, "pricing", ["s2", "s3"], app_id="2", app_name="Big")

    big, small = get_chart_data(LOOP, db_path=db)["apps"]
    assert (big["app_id"], big["app_name"], big["review_count"]) == ("2", "Big", 3)
    assert topics_of(big) == {"keep": ["s1"], "bug": [], "pricing": ["s2", "s3"], "support": [], "other": []}
    assert (small["app_name"], small["review_count"]) == ("Small", 1)


def test_a_review_in_two_themes_is_counted_once_as_the_strongest(db):
    # s1 is both a bug report and a real need: "real needs wins" (2026-10-19).
    add_review(db, "s1")
    add_review(db, "s2")
    add_theme(db, "bug", ["s1", "s2"])
    add_theme(db, "keep", ["s1"])

    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    assert topics_of(app) == {"keep": ["s1"], "bug": ["s2"], "pricing": [], "support": [], "other": []}
    assert app["review_count"] == 2


def test_topics_always_add_up_to_the_apps_reviews(db):
    for i in range(6):
        add_review(db, f"s{i}")
    add_theme(db, "pricing", ["s0", "s1", "s2"])
    add_theme(db, "moderation_or_support", ["s2", "s3"])
    add_theme(db, "too_vague", ["s4"])
    add_theme(db, "already_common", ["s5"])

    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    topics = topics_of(app)
    assert app["review_count"] == sum(len(ids) for ids in topics.values()) == 6
    # The two leftover verdicts read as one Other topic.
    assert topics["other"] == ["s4", "s5"]
    # Pricing outranks support, so the review in both is pricing's.
    assert topics["pricing"] == ["s0", "s1", "s2"] and topics["support"] == ["s3"]


def test_reviews_come_in_full_and_newest_first(db):
    add_review(db, "old", posted="2026-09-01")
    add_review(db, "new", posted="2026-10-01")
    add_theme(db, "keep", ["old", "new"])

    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    assert app["topics"]["keep"] == [
        {"source_id": "new", "star_rating": 1, "title": "t", "body": "body new", "post_created_at": "2026-10-01",
         "country": None},
        {"source_id": "old", "star_rating": 1, "title": "t", "body": "body old", "post_created_at": "2026-09-01",
         "country": None},
    ]


def test_a_review_that_is_no_longer_stored_is_not_counted(db):
    # The click opens the reviews, so a block can't promise one it can't show.
    add_review(db, "s1")
    add_theme(db, "keep", ["s1", "gone"])

    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    assert app["review_count"] == 1 and topics_of(app)["keep"] == ["s1"]


def test_the_stale_prefilter_flag_is_ignored(db):
    # passed_prefilter is written per run under that run's rules, while an
    # analysis re-reads the whole pool, so the flag disagrees with what the AI
    # read (438 vs 442 on the real Calorie loop). The themes are the record.
    add_review(db, "s1", passed=False)
    add_review(db, "unread")
    add_theme(db, "keep", ["s1"])

    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    assert topics_of(app)["keep"] == ["s1"] and app["review_count"] == 1


def test_a_renamed_app_shows_once_under_its_newest_name(db):
    add_review(db, "s1")
    add_review(db, "s2")
    add_theme(db, "bug", ["s1"], app_name="BitePal: Food Calorie Tracker", scraped_at="2026-12-01T00:00:00+00:00")
    add_theme(db, "bug", ["s2"], app_name="Food Calorie Tracker: BitePal", scraped_at="2026-10-04T00:00:00+00:00")

    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    assert app["app_name"] == "BitePal: Food Calorie Tracker" and app["review_count"] == 2


def test_another_loops_themes_are_left_out_but_a_shared_review_is_not(db):
    # A review is stored once, under the loop that fetched it first.
    add_review(db, "s1", loop_id=9)
    add_review(db, "other1", loop_id=9)
    add_theme(db, "keep", ["s1"])
    add_theme(db, "bug", ["other1"], loop_id=9)

    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    assert topics_of(app) == {"keep": ["s1"], "bug": [], "pricing": [], "support": [], "other": []}


def test_a_loop_with_nothing_in_it_has_no_apps(db):
    assert get_chart_data(LOOP, db_path=db) == {"apps": []}


def test_4_and_5_star_reviews_stay_out_of_the_chart(db):
    add_review(db, "low")
    add_review(db, "high", stars=5)
    add_theme(db, "keep", ["low", "high"])
    [app] = get_chart_data(LOOP, db_path=db)["apps"]
    assert app["review_count"] == 1 and topics_of(app)["keep"] == ["low"]
