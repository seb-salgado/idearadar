import pytest

from backend.loop_setup import (
    MAX_APPS, estimate_first_run_usd, find_apps, review_window, short_app_name,
)

STORE = {
    "MyFitnessPal": {"id": "341232718", "name": "MyFitnessPal: Calorie Counter", "icon_url": "mfp.png"},
    "Cronometer": {"id": "1145935738", "name": "Cronometer: Calorie Counter", "icon_url": "c.png"},
    "Lose It!": {"id": "297368629", "name": "Lose It! – Calorie Counter", "icon_url": "l.png"},
    # A misremembered name: the top result is some other app.
    "Calorie Mama": {"id": "999", "name": "Prime Video", "icon_url": None},
}


def fake_search(name):
    return STORE.get(name)


def test_find_apps_keeps_real_matches_once_under_the_app_store_name():
    apps = find_apps(["MyFitnessPal", "Unknown app", "Calorie Mama", "MyFitnessPal", "Cronometer"], fake_search)
    assert [a["id"] for a in apps] == ["341232718", "1145935738"]
    assert apps[0]["name"] == "MyFitnessPal"


def test_find_apps_drops_a_name_whose_search_fails():
    def broken(name):
        raise RuntimeError("timeout")
    assert find_apps(["MyFitnessPal"], broken) == []


def test_find_apps_stops_at_the_cap():
    store = {f"App {i} tracker": {"id": str(i), "name": f"App {i} tracker", "icon_url": None} for i in range(10)}
    assert len(find_apps(list(store), store.get)) == MAX_APPS


def test_estimate_counts_each_app_and_the_regroup():
    assert estimate_first_run_usd(4) == 0.82


def test_review_window_reads_config(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("appstore:\n  max_age_days: 180\n  max_reviews_per_app: 100\n")
    assert review_window(str(config)) == {"max_stars": 3, "max_age_days": 180, "max_reviews_per_app": 100}


def test_short_app_name_keeps_the_brand():
    assert short_app_name("MyFitnessPal: Calorie Counter") == "MyFitnessPal"
    assert short_app_name("Lose It! – Calorie Counter") == "Lose It!"
    assert short_app_name("Calm | Sleep & Meditation") == "Calm"
    assert short_app_name("Cal AI - Calorie Tracker") == "Cal AI"
    assert short_app_name("Headspace") == "Headspace"
    assert short_app_name("Co-Star Personalized Astrology") == "Co-Star Personalized Astrology"
    assert short_app_name("Noom Weight Loss, Food Tracker") == "Noom Weight Loss"
    assert short_app_name("Noom Weight Loss, Food Tracker", "noom") == "Noom"


def test_the_ratings_to_read_are_a_range_within_1_to_5():
    from backend.loop_setup import LoopError, stars_of, validate_limits

    base = {"max_stars": 3, "max_age_days": 180, "max_reviews_per_app": 100}
    assert stars_of(base) == (1, 3)
    for ok in ({"max_stars": 1}, {"min_stars": 2}, {"min_stars": 3}, {"max_stars": 5}, {"min_stars": 4, "max_stars": 5}):
        validate_limits({**base, **ok})
    for bad in ({"max_stars": 6}, {"min_stars": 0}, {"min_stars": 3, "max_stars": 2}, {"min_stars": True}, {"min_stars": None}):
        with pytest.raises(LoopError):
            validate_limits({**base, **bad})
