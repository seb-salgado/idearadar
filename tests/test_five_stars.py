"""Loops that read 4–5★ reviews too. 1–3★ is still the default, and stays as it was."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend import appstore_scraper as scraper
from backend.analyzer import build_analyzer_prompt, run_meta_analysis
from backend.appstore_scraper import choose_reviews, scrape_app
from backend.chat import _limits_text

NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)
BODY = ("I want to plan my week around the kids and see everyone at once, but there is no way to share "
        "one calendar with my partner today")


def row(n, stars, days):
    return {"source_id": str(n), "star_rating": stars, "title": "t", "body": BODY,
            "post_created_at": (NOW - timedelta(days=days)).isoformat()}


def ids(rows, cap, stars=(1, 5)):
    return [r["source_id"] for r in choose_reviews(rows, set(), NOW, 180, cap, stars)[0]]


def test_praise_only_takes_the_places_left():
    rows = [row(1, 5, 1), row(2, 5, 2), row(3, 2, 3), row(4, 4, 4), row(5, 1, 5)]
    assert ids(rows, 2) == ["3", "5"]
    # Still newest first, which is how a run knows what period it read.
    assert ids(rows, 3) == ["1", "3", "5"]
    assert ids(rows, None) == ["1", "2", "3", "4", "5"]
    assert ids(rows, 5, (1, 3)) == ["3", "5"]
    assert ids(rows, 2, (4, 5)) == ["1", "2"]


def feed(monkeypatch, stars_by_page):
    asked = []

    def page(app_id, number, **_):
        asked.append(number)
        stars = stars_by_page[number - 1] if number <= len(stars_by_page) else []
        return [{"id": {"label": f"{number}-{i}"}, "title": {"label": "t"}, "content": {"label": BODY},
                 "im:rating": {"label": str(s)},
                 "updated": {"label": (NOW - timedelta(days=number, minutes=i)).isoformat()}} for i, s in enumerate(stars)]

    monkeypatch.setattr(scraper, "fetch_reviews_page", page)
    return asked


@pytest.mark.parametrize("stars,pages,expected", [
    ((1, 5), [1, 2, 3], {1, 5}),  # Praise fills the limit at once, but 1–3★ may follow.
    ((4, 5), [1], {5}),
    ((1, 3), [1, 2, 3], {1}),
])
def test_paging_goes_on_while_praise_holds_a_place(monkeypatch, stars, pages, expected):
    asked = feed(monkeypatch, [[5] * 50, [5] * 50, [1] * 10])
    rows = scrape_app("1", "A", 0, "x", 50, seen=set(), started_at=NOW, max_age_days=180, stars=stars)
    assert asked == pages and {r["star_rating"] for r in rows} == expected
    chosen, _, _ = choose_reviews(rows, set(), NOW, 180, 50, stars)
    assert sum(r["star_rating"] == 1 for r in chosen) == (0 if stars == (4, 5) else 10)


def test_paging_stops_once_low_ratings_fill_the_limit(monkeypatch):
    asked = feed(monkeypatch, [[5] * 40 + [1] * 10, [1] * 50, [1] * 50])
    scrape_app("1", "A", 0, "x", 20, seen=set(), started_at=NOW, max_age_days=180, stars=(1, 5))
    assert asked == [1, 2]


def test_the_analyzer_is_told_the_ratings_only_when_they_go_past_3():
    reviews = [{"body": "b", "star_rating": 1}]
    plain = build_analyzer_prompt("A", "x", reviews)
    assert build_analyzer_prompt("A", "x", reviews, stars=(1, 2)) == plain
    assert "Praise" not in plain
    five = build_analyzer_prompt("A", "x", reviews, stars=(1, 5))
    assert "(1-5 stars," in five and "Praise is not a problem" in five
    assert "(5 stars," in build_analyzer_prompt("A", "x", reviews, stars=(5, 5))


def test_the_notes_say_which_ratings_were_read():
    sent = []

    def create(**kwargs):
        sent.append(kwargs["messages"][0]["content"])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="a: 1")])

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    apps = [{"app_name": "A", "app_id": "1", "reviews_new": 0, "findings": 0, "status": "no_reviews_fetched"}]
    for stars in ((1, 3), (1, 5)):
        run_meta_analysis(client, "active_domain: x", [], apps, stars)
    assert "no 1–3★ reviews" in sent[0] and "only 4–5★ reviews" in sent[0]
    assert "no 1–5★ reviews" in sent[1] and "1–3★" not in sent[1]


def test_the_chat_reads_the_range_of_a_loop():
    limits = {"max_stars": 5, "max_age_days": 180, "max_reviews_per_app": 100}
    assert _limits_text(limits).startswith("1–5★ reviews, last 180 days")
    assert _limits_text({**limits, "min_stars": 4}).startswith("only 4–5★ reviews")
    assert _limits_text({**limits, "max_stars": 3}).startswith("last 180 days")
