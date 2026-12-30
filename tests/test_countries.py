"""App Store countries and the all-time period."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend import appstore_scraper as scraper
from backend.agent import build_run_config
from backend.analyzer import build_analyzer_prompt
from backend.appstore_scraper import choose_reviews, merge_reports, scrape_appstore, usable_content
from backend.countries import COUNTRIES, MAX_COUNTRIES, countries_of, with_countries
from backend.loop_setup import LoopError, price_of, validate_limits
from backend.runs import cut_short_at

BASE = {"max_stars": 3, "max_age_days": 180, "max_reviews_per_app": 100}
NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)
LONG = "word " * 25


def entry(n, days=1, body=LONG):
    return {"id": {"label": str(n)}, "im:rating": {"label": "1"}, "content": {"label": body},
            "title": {"label": "t"}, "updated": {"label": (NOW - timedelta(days=days)).isoformat()}}


def scrape(monkeypatch, feeds, **settings):
    """scrape_appstore over fake feeds: {country: entries of page 1}."""
    asked = []

    def fetch(app_id, page, country="us", **_):
        asked.append((country, page))
        return scraper.Page(feeds[country] if page == 1 else [])
    monkeypatch.setattr(scraper, "fetch_reviews_page", fetch)
    monkeypatch.setattr(scraper, "fetch_app_info", lambda _: {"app_name": "A", "app_rating_count": 0, "icon_url": None})
    report = {"app_name": "A"}
    rows = scrape_appstore({
        "appstore": {"max_age_days": 180, "max_reviews_per_app": 100, "curated_lists": {"x": ["1"]}, **settings},
        "report": report, "check": lambda: None, "selection": {"seen": {"1": set()}, "started_at": NOW}})
    return rows, report, {c for c, _ in asked}


def test_the_frontend_has_the_same_list_and_a_flag_for_each():
    front = Path("frontend")
    code = (front / "lib/countries.ts").read_text()
    assert dict(re.findall(r'\["(\w\w)", "([^"]+)"\]', code)) == COUNTRIES
    assert f"MAX_COUNTRIES = {MAX_COUNTRIES}" in code
    assert {p.stem for p in (front / "public/flags").glob("*.svg")} == set(COUNTRIES)


def test_limits_without_countries_read_the_us():
    assert countries_of(BASE) == countries_of(None) == ["us"]
    assert with_countries(BASE, ["us"]) == BASE
    assert with_countries(BASE, ["it", "us"]) == with_countries(BASE, ["us", "it"]) == {**BASE, "countries": ["us", "it"]}


def test_which_countries_and_periods_can_be_saved():
    validate_limits({**BASE, "countries": ["it", "pt"], "max_age_days": None})
    for bad in ([], ["xx"], ["it", "it"], "it", None, [1], list(COUNTRIES)[:MAX_COUNTRIES + 1]):
        with pytest.raises(LoopError):
            validate_limits({**BASE, "countries": bad})


def test_countries_only_cost_more_without_a_limit():
    three = {**BASE, "countries": ["us", "ca", "gb"]}
    assert price_of(5, three) == price_of(5, BASE)
    assert price_of(1, {**three, "max_reviews_per_app": None}) > price_of(1, {**BASE, "max_reviews_per_app": None})


def test_other_languages_add_what_translating_them_costs():
    assert (price_of(5, BASE), price_of(5, {**BASE, "countries": ["us", "it"]})) == (1.0, 1.1)


def test_a_run_reads_each_country_and_says_where_a_review_is_from(monkeypatch):
    rows, report, asked = scrape(monkeypatch, {"us": [entry(1)], "it": [entry(2)]}, countries=["us", "it"])
    assert asked == {"us", "it"}
    assert {r["source_id"]: r["country"] for r in rows} == {"appstore_1_1": "us", "appstore_1_2": "it"}
    assert report["received"] and report["feed_end"] == "complete"
    assert scrape(monkeypatch, {"us": [entry(1)]})[2] == {"us"}


def test_the_limit_takes_the_newest_over_all_countries(monkeypatch):
    rows, _, _ = scrape(monkeypatch, {"us": [entry(1, 1), entry(2, 9)], "it": [entry(3, 2), entry(4, 8)]},
                        countries=["us", "it"], max_reviews_per_app=2)
    chosen, _, _ = choose_reviews(rows, set(), NOW, 180, 2)
    assert [r["source_id"] for r in chosen] == ["appstore_1_1", "appstore_1_3"]


def test_all_time_reads_old_reviews_but_not_undated_ones(monkeypatch):
    undated = {**entry(3), "updated": {"label": ""}}
    rows, _, _ = scrape(monkeypatch, {"us": [entry(1, 1), entry(2, 3000), undated]}, max_age_days=None)
    assert [r["source_id"] for r in choose_reviews(rows, set(), NOW, None, None)[0]] == ["appstore_1_1", "appstore_1_2"]
    assert len(choose_reviews(rows, set(), NOW, 180, None)[0]) == 1


def test_a_country_that_came_back_empty_is_asked_once_more(monkeypatch):
    waits, asked = [], []
    monkeypatch.setattr(scraper.time, "sleep", waits.append)

    def fetch(app_id, page, country="us", **_):
        asked.append((country, page))
        # The Netherlands is empty until the wait. Portugal really has none.
        has = {"us": [entry(1)], "nl": [entry(2)] if waits else [], "pt": []}[country]
        return scraper.Page(has if page == 1 else [])
    monkeypatch.setattr(scraper, "fetch_reviews_page", fetch)
    monkeypatch.setattr(scraper, "fetch_app_info", lambda _: {"app_name": "A", "app_rating_count": 0, "icon_url": None})
    report = {"app_name": "A"}
    rows = scrape_appstore({
        "appstore": {"max_age_days": 180, "max_reviews_per_app": 100, "curated_lists": {"x": ["1"]},
                     "countries": ["us", "nl", "pt"]},
        "report": report, "check": lambda: None, "selection": {"seen": {"1": set()}, "started_at": NOW}})
    assert sorted(r["country"] for r in rows) == ["nl", "us"]
    assert waits == [scraper.EMPTY_FEED_WAIT]
    assert asked.count(("us", 1)) == 1 and asked.count(("pt", 1)) == 2
    assert report["received"]


def test_reports_say_how_far_back_every_country_goes():
    a = {"received": True, "feed_end": "limit", "feed_oldest_at": "2026-08-01T00:00:00+00:00"}
    b = {"received": True, "feed_end": "limit", "feed_oldest_at": "2024-08-01T00:00:00+00:00"}
    c = {"failed": True, "feed_end": "complete", "feed_oldest_at": "2026-12-01T00:00:00+00:00"}
    merged = merge_reports([a, b, c])
    assert merged == {"received": True, "failed": True, "feed_end": "limit", "feed_oldest_at": a["feed_oldest_at"]}
    assert cut_short_at(merged, NOW.isoformat(), {**BASE, "max_age_days": None}) == a["feed_oldest_at"]


def test_short_and_noisy_reviews_by_language():
    assert usable_content({"body": "とても使いにくいです。" * 5, "country": "jp"})
    assert not usable_content({"body": "使いにくい", "country": "jp"})
    italian = "sono andato ad aprire " + LONG
    assert usable_content({"body": italian, "country": "it"})
    assert not usable_content({"body": italian, "country": "us"})


def test_the_prompt_only_changes_for_other_languages_and_all_time():
    us, it = {"body": "b", "star_rating": 1, "country": "us"}, {"body": "b", "star_rating": 1, "country": "it"}
    plain = build_analyzer_prompt("A", "x", [{"body": "b", "star_rating": 1}], 180)
    assert build_analyzer_prompt("A", "x", [us], 180) == plain
    assert "1 recent reviews (1-3 stars, from the last 180 days):" in plain and "in English" not in plain
    assert "own language" not in build_analyzer_prompt("A", "x", [us, it], 180)  # translated before this
    assert "write everything in English" in build_analyzer_prompt("A", "x", [us, {**it, "untranslated": True}], 180)
    assert "None" not in build_analyzer_prompt("A", "x", [us], None).split("</reviews>")[0]


def test_a_run_config_only_names_countries_when_they_differ():
    loop = {"category": "x", "curated_apps": ["1"], "limits": BASE}
    assert "countries" not in build_run_config(loop, {})["appstore"]
    loop["limits"] = {**BASE, "countries": ["it"]}
    assert build_run_config(loop, {})["appstore"]["countries"] == ["it"]


def test_a_refused_page_is_asked_again_after_longer_waits(monkeypatch):
    waited, answers = [], [429, 429, 429, 200]

    class Client:
        def __init__(self, **_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass

        def get(self, url):
            return scraper.httpx.Response(answers.pop(0), json={"feed": {"entry": [entry(1)]}},
                                          request=scraper.httpx.Request("GET", url))
    monkeypatch.setattr(scraper.httpx, "Client", Client)
    monkeypatch.setattr(scraper.time, "sleep", waited.append)
    page = scraper.fetch_reviews_page("1", 1)
    assert page.status == "ok" and sum(waited) == sum(scraper.RETRY_WAITS)
