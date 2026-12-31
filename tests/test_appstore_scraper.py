import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
from backend.appstore_scraper import (
    parse_review,
    parse_chart_entry,
    Page,
    fetch_app_info,
    fetch_reviews_page,
    scrape_app,
    scrape_appstore,
    prefilter_review,
    search_app,
    search_app_id,
    search_apps,
    lookup_app_name,
)

SAMPLE_REVIEW_ENTRY = {
    "author": {"name": {"label": "FrustratedUser123"}},
    "updated": {"label": "2024-03-15T10:00:00-07:00"},
    "im:rating": {"label": "2"},
    "im:version": {"label": "3.4"},
    "id": {"label": "9876543210"},
    "title": {"label": "No offline mode"},
    "content": {"label": "I love the app but it's useless without internet."},
}

SAMPLE_CHART_ENTRY = {
    "im:name": {"label": "Notion- Notes, Docs, Tasks"},
    "id": {
        "label": "https://apps.apple.com/us/app/notion/id1232780281",
        "attributes": {"im:id": "1232780281"},
    },
}


def test_parse_review_source_id():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["source_id"] == "appstore_1232780281_9876543210"

def test_parse_review_platform():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["platform"] == "appstore"

def test_parse_review_source_type():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["source_type"] == "review"

def test_parse_review_star_rating():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["star_rating"] == 2

def test_parse_review_body():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert "useless without internet" in result["body"]

def test_parse_review_channel_is_app_name():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["channel"] == "Notion"

def test_parse_review_app_rating_count():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["app_rating_count"] == 50000

def test_parse_review_category():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["category"] == "productivity"

def test_parse_review_developer_reply_is_none():
    result = parse_review(SAMPLE_REVIEW_ENTRY, app_id="1232780281", app_name="Notion", app_rating_count=50000, category="productivity")
    assert result["developer_reply_text"] is None

def test_parse_chart_entry_app_id():
    result = parse_chart_entry(SAMPLE_CHART_ENTRY)
    assert result["app_id"] == "1232780281"

def test_parse_chart_entry_app_name():
    result = parse_chart_entry(SAMPLE_CHART_ENTRY)
    assert result["app_name"] == "Notion- Notes, Docs, Tasks"

SAMPLE_TOP_CHART_RESPONSE = {
    "feed": {
        "entry": [
            {
                "im:name": {"label": "Notion"},
                "id": {"label": "https://apps.apple.com/us/app/notion/id1232780281",
                       "attributes": {"im:id": "1232780281"}},
            },
            {
                "im:name": {"label": "Todoist"},
                "id": {"label": "https://apps.apple.com/us/app/todoist/id572688299",
                       "attributes": {"im:id": "572688299"}},
            },
        ]
    }
}

SAMPLE_LOOKUP_RESPONSE = {
    "resultCount": 1,
    "results": [{"trackName": "Notion", "userRatingCount": 245673}],
}


def make_mock_response(json_data: dict, status_code: int = 200):
    mock = MagicMock()
    mock.status_code = status_code
    mock.json.return_value = json_data
    mock.raise_for_status = MagicMock()
    return mock


def test_fetch_app_info_returns_name_and_count(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response(SAMPLE_LOOKUP_RESPONSE)
    monkeypatch.setattr("httpx.Client.get", mock_get)
    result = fetch_app_info("1232780281")
    assert result["app_name"] == "Notion"
    assert result["app_rating_count"] == 245673

def test_fetch_app_info_handles_empty_results(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response({"resultCount": 0, "results": []})
    monkeypatch.setattr("httpx.Client.get", mock_get)
    result = fetch_app_info("0000000")
    assert result["app_name"] == "Unknown"
    assert result["app_rating_count"] == 0

SAMPLE_REVIEWS_RESPONSE = {
    "feed": {
        "entry": [
            # First entry is app metadata — must be skipped
            {"im:name": {"label": "Notion"}, "id": {"label": "https://..."}},
            # Real reviews start here
            {
                "author": {"name": {"label": "User1"}},
                "updated": {"label": "2024-03-15T10:00:00-07:00"},
                "im:rating": {"label": "2"},
                "id": {"label": "111"},
                "title": {"label": "No offline mode"},
                "content": {"label": "Useless without wifi"},
            },
            {
                "author": {"name": {"label": "User2"}},
                "updated": {"label": "2024-03-14T10:00:00-07:00"},
                "im:rating": {"label": "4"},
                "id": {"label": "222"},
                "title": {"label": "Pretty good"},
                "content": {"label": "Works well most of the time"},
            },
        ]
    }
}

EMPTY_REVIEWS_RESPONSE = {"feed": {"entry": []}}

# Apple's feed as of 2026-10-02: no app-metadata entry, every entry is a
# review, newest first.
REVIEWS_RESPONSE_WITHOUT_METADATA = {
    "feed": {"entry": SAMPLE_REVIEWS_RESPONSE["feed"]["entry"][1:]}
}


def test_fetch_reviews_page_keeps_newest_review_when_feed_has_no_metadata(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response(REVIEWS_RESPONSE_WITHOUT_METADATA)
    monkeypatch.setattr("httpx.Client.get", mock_get)
    entries = fetch_reviews_page("1413514350", page=1)
    assert [e["id"]["label"] for e in entries] == ["111", "222"]

def test_fetch_reviews_page_keeps_a_single_review(monkeypatch):
    # iTunes returns a dict, not a list, when the feed has exactly one entry
    def mock_get(self, url, **kwargs):
        return make_mock_response({"feed": {"entry": REVIEWS_RESPONSE_WITHOUT_METADATA["feed"]["entry"][0]}})
    monkeypatch.setattr("httpx.Client.get", mock_get)
    entries = fetch_reviews_page("1413514350", page=1)
    assert [e["id"]["label"] for e in entries] == ["111"]

def test_fetch_reviews_page_skips_metadata_entry(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response(SAMPLE_REVIEWS_RESPONSE)
    monkeypatch.setattr("httpx.Client.get", mock_get)
    entries = fetch_reviews_page("1232780281", page=1)
    assert len(entries) == 2
    assert all("im:rating" in e for e in entries)

def test_fetch_reviews_page_returns_empty_on_404(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response({}, status_code=404)
    monkeypatch.setattr("httpx.Client.get", mock_get)
    entries = fetch_reviews_page("1232780281", page=99)
    assert entries == []

def test_fetch_reviews_page_returns_empty_on_empty_feed(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response(EMPTY_REVIEWS_RESPONSE)
    monkeypatch.setattr("httpx.Client.get", mock_get)
    monkeypatch.setattr("backend.appstore_scraper.time.sleep", lambda seconds: None)
    entries = fetch_reviews_page("1232780281", page=1)
    assert entries == [] and entries.status == "empty"

def test_an_empty_page_is_asked_again_at_a_new_address(monkeypatch):
    # Apple sent 14 empty pages in 16 tries for a full one (2026-12-31).
    urls, answers = [], [EMPTY_REVIEWS_RESPONSE, EMPTY_REVIEWS_RESPONSE, REVIEWS_RESPONSE_WITHOUT_METADATA]
    def mock_get(self, url, **kwargs):
        urls.append(url)
        return make_mock_response(answers.pop(0))
    monkeypatch.setattr("httpx.Client.get", mock_get)
    monkeypatch.setattr("backend.appstore_scraper.time.sleep", lambda seconds: None)
    assert fetch_reviews_page("1232780281", page=1).status == "ok"
    assert len(set(urls)) == 3

def test_scrape_app_filters_high_stars(monkeypatch):
    call_count = [0]
    def mock_fetch_page(app_id, page):
        call_count[0] += 1
        if call_count[0] == 1:
            return SAMPLE_REVIEWS_RESPONSE["feed"]["entry"][1:]  # both reviews
        return []
    monkeypatch.setattr("backend.appstore_scraper.fetch_reviews_page", mock_fetch_page)
    results = scrape_app("1232780281", "Notion", 50000, "productivity", max_reviews=50, max_stars=3)
    assert len(results) == 1
    assert results[0]["star_rating"] == 2

def test_scrape_app_respects_max_reviews(monkeypatch):
    def mock_fetch_page(app_id, page):
        if page == 1:
            return SAMPLE_REVIEWS_RESPONSE["feed"]["entry"][1:]
        return []
    monkeypatch.setattr("backend.appstore_scraper.fetch_reviews_page", mock_fetch_page)
    results = scrape_app("1232780281", "Notion", 50000, "productivity", max_reviews=1, max_stars=5)
    assert len(results) == 1

def test_scrape_app_deduplicates_reviews(monkeypatch):
    def mock_fetch_page(app_id, page):
        if page <= 2:
            return review_entries(100, 50)  # same full page twice
        return []
    monkeypatch.setattr("backend.appstore_scraper.fetch_reviews_page", mock_fetch_page)
    results = scrape_app("1232780281", "Notion", 50000, "productivity", max_reviews=500, max_stars=5)
    assert len(results) == 50  # deduplicated

def review_entries(first_id: int, n: int) -> list[dict]:
    """n feed entries for 2-star reviews, with ids first_id, first_id + 1, ..."""
    return [{"id": {"label": str(first_id + i)}, "im:rating": {"label": "2"},
             "updated": {"label": "2026-09-30T10:00:00-07:00"},
             "title": {"label": "t"}, "content": {"label": "c"}} for i in range(n)]

def test_scrape_app_reads_past_empty_pages(monkeypatch):
    # Apple's feed has empty pages in the middle: on 2026-10-02 MyNetDiary's
    # page 2 was empty and pages 3-10 full; The Weather Channel's 4 and 5 were empty.
    pages = {1: review_entries(100, 50), 2: [], 3: [], 4: review_entries(400, 50),
             5: review_entries(500, 10)}
    monkeypatch.setattr("backend.appstore_scraper.fetch_reviews_page",
                        lambda app_id, page: pages.get(page, []))
    results = scrape_app("287529757", "MyNetDiary", 0, "x", max_reviews=500)
    assert len(results) == 110

def test_scrape_app_stops_after_a_short_page(monkeypatch):
    # A page with fewer than 50 reviews is the end of the feed.
    requested = []
    def mock_fetch_page(app_id, page):
        requested.append(page)
        return review_entries(page * 100, 50 if page == 1 else 28)
    monkeypatch.setattr("backend.appstore_scraper.fetch_reviews_page", mock_fetch_page)
    scrape_app("1413514350", "Loosid", 0, "x", max_reviews=500)
    assert requested == [1, 2]

FULL, SHORT, NONE, FAILED = 50, 28, 0, None

def scraped(monkeypatch, sizes, cap=500, **options):
    """What a scrape reports about the feed, for pages of these sizes. The rest are full."""
    def page(app_id, n):
        size = sizes.get(n, FULL)
        return Page([], failed=True) if size is None else Page(review_entries(n * 100, size))
    monkeypatch.setattr("backend.appstore_scraper.fetch_reviews_page", page)
    report = {}
    scrape_app("1", "A", 0, "x", cap, report=report, **options)
    return report

@pytest.mark.parametrize("sizes,end", [
    ({}, "limit"),
    ({7: NONE}, "limit"),  # Chess.com, 2026-12-24
    ({3: FAILED}, "limit"),
    ({10: NONE}, "limit"),
    ({5: SHORT}, "complete"),
    ({10: SHORT}, "complete"),
    ({9: NONE, 10: NONE}, "complete"),
    ({n: NONE for n in range(1, 11)}, "complete"),
    ({10: FAILED}, "unknown"),
    ({9: FAILED, 10: NONE}, "unknown"),
    ({3: FAILED, 9: NONE, 10: NONE}, "unknown"),
    ({3: FAILED, 5: SHORT}, "unknown"),
])
def test_scrape_app_reports_why_the_feed_ended(monkeypatch, sizes, end):
    assert scraped(monkeypatch, sizes, None)["feed_end"] == end

def test_scrape_app_reports_when_the_loops_own_limit_ended_it(monkeypatch):
    assert scraped(monkeypatch, {}, 100)["feed_end"] == "cap"
    monkeypatch.setattr("backend.appstore_scraper.usable_content", lambda review: True)
    started = datetime(2026, 10, 1, tzinfo=timezone.utc)
    assert scraped(monkeypatch, {}, 100, started_at=started)["feed_end"] == "cap"

def test_a_full_last_page_says_apple_had_more_even_when_it_meets_the_loops_limit(monkeypatch):
    assert scraped(monkeypatch, {}, 450)["feed_end"] == "cap"
    assert scraped(monkeypatch, {}, 500)["feed_end"] == "limit"

def test_scrape_app_reports_the_oldest_review_of_any_stars(monkeypatch):
    entries = review_entries(1, 4)
    entries[1].update({"im:rating": {"label": "5"}, "updated": {"label": "2026-09-01T10:00:00-07:00"}})
    entries[2]["updated"] = {"label": "2026-09-20T10:00:00-07:00"}
    entries[3]["updated"] = {"label": "not a date"}
    monkeypatch.setattr("backend.appstore_scraper.fetch_reviews_page", lambda app_id, page: entries)
    report = {}
    scrape_app("1", "A", 0, "x", 50, report=report)
    assert report["feed_oldest_at"] == "2026-09-01T17:00:00+00:00"

def test_an_empty_feed_has_no_oldest_review(monkeypatch):
    assert scraped(monkeypatch, {n: NONE for n in range(1, 11)})["feed_oldest_at"] is None

def test_scrape_appstore_returns_empty_without_config(monkeypatch):
    results = scrape_appstore({})
    assert results == []


# --- prefilter_review() tests ---

def _make_review(body: str, days_old: int = 30) -> dict:
    created = datetime.now(tz=timezone.utc) - timedelta(days=days_old)
    return {
        "body": body,
        "post_created_at": created.isoformat(),
        "star_rating": 2,
    }

def test_prefilter_passes_valid_review():
    review = _make_review(
        "I really love surfing with this app and use it every single day at my local break "
        "but I wish I could download the tide charts and swell forecasts for offline use at "
        "remote spots out in the water where there is no cell signal at all so that would "
        "be a huge improvement for everyone",
        days_old=30,
    )
    assert prefilter_review(review) is True

def test_prefilter_rejects_old_review():
    review = _make_review("I wish I could download charts for offline use at my local break far from signal", days_old=100)
    assert prefilter_review(review, max_age_days=90) is False

def test_prefilter_rejects_short_review():
    review = _make_review("App is bad", days_old=10)
    assert prefilter_review(review) is False

def test_prefilter_rejects_bug_review():
    review = _make_review("This app has a terrible bug with the tide chart that makes it totally unusable and I cannot track anything ever since the release", days_old=10)
    assert prefilter_review(review) is False

def test_prefilter_rejects_crash_review():
    review = _make_review("The app keeps crashing every time I open it on my phone since the new version and I cannot do anything at all now it is so annoying", days_old=10)
    assert prefilter_review(review) is False

def test_prefilter_rejects_ad_review():
    review = _make_review("Why are there so many ads in a paid app the ads are everywhere and completely ruin the experience I cannot enjoy anything at all", days_old=10)
    assert prefilter_review(review) is False

def test_prefilter_accepts_20_word_review():
    # Exactly 20 words — should pass
    body = " ".join(["word"] * 20)
    review = _make_review(body, days_old=10)
    assert prefilter_review(review) is True

def test_prefilter_rejects_19_word_review():
    body = " ".join(["word"] * 19)
    review = _make_review(body, days_old=10)
    assert prefilter_review(review) is False

def test_prefilter_handles_missing_date():
    review = {"body": " ".join(["word"] * 60), "post_created_at": "", "star_rating": 2}
    assert prefilter_review(review) is False


# --- lookup_app_name() tests ---

def test_lookup_app_name_returns_the_app_store_name(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response({"resultCount": 1, "results": [
            {"kind": "software", "trackName": "Amazon Prime Video"}]})
    monkeypatch.setattr("httpx.Client.get", mock_get)
    assert lookup_app_name("545519333") == "Amazon Prime Video"

def test_lookup_app_name_returns_none_for_an_unknown_id(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response({"resultCount": 0, "results": []})
    monkeypatch.setattr("httpx.Client.get", mock_get)
    assert lookup_app_name("310633202") is None

def test_lookup_app_name_returns_none_when_the_id_is_not_an_app(monkeypatch):
    # 1469489550 was queued as "Flowx" but is a song
    def mock_get(self, url, **kwargs):
        return make_mock_response({"resultCount": 1, "results": [
            {"wrapperType": "track", "kind": "song", "trackName": "Diggin' on You"}]})
    monkeypatch.setattr("httpx.Client.get", mock_get)
    assert lookup_app_name("1469489550") is None


# --- search_app_id() tests ---

SAMPLE_SEARCH_RESPONSE = {
    "resultCount": 1,
    "results": [{"trackId": 1234567890, "trackName": "Surfnow"}],
}

def test_search_app_id_returns_string_id(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response(SAMPLE_SEARCH_RESPONSE)
    monkeypatch.setattr("httpx.Client.get", mock_get)
    result = search_app_id("Surfnow")
    assert result == "1234567890"

def test_search_app_id_returns_none_on_no_results(monkeypatch):
    def mock_get(self, url, **kwargs):
        return make_mock_response({"resultCount": 0, "results": []})
    monkeypatch.setattr("httpx.Client.get", mock_get)
    result = search_app_id("NonexistentApp99999")
    assert result is None


def test_search_apps_returns_apples_genre(monkeypatch):
    found = {"trackId": 1, "trackName": "Chess.com", "artistName": "Chess.com", "artworkUrl100": "i.png"}
    monkeypatch.setattr("httpx.Client.get", lambda self, url, **kwargs: make_mock_response(
        {"results": [{**found, "primaryGenreName": "Games"}, {**found, "trackId": 2}]}))
    assert search_apps("chess") == [
        {"id": "1", "name": "Chess.com", "maker": "Chess.com", "icon_url": "i.png", "genre": "Games"},
        {"id": "2", "name": "Chess.com", "maker": "Chess.com", "icon_url": "i.png", "genre": None},
    ]
    assert search_app("chess") == {"id": "1", "name": "Chess.com", "icon_url": "i.png"}


# --- scrape_appstore() (new config) tests ---

NEW_SAMPLE_CONFIG = {
    "agent_state": {
        "active_domain": "surfing",
        "apps_to_try_next": ["Surfnow"],
    },
    "appstore": {
        "max_reviews_per_app": 5,
        "curated_lists": {
            "surfing": ["1042770271"],
        },
    },
}


def test_scrape_appstore_only_uses_curated_lists(monkeypatch):
    """Category scraping is removed — only curated list apps are scraped."""
    monkeypatch.setattr("backend.appstore_scraper.fetch_app_info",
                        lambda app_id: {"app_name": "Surfline", "app_rating_count": 12000})
    monkeypatch.setattr("backend.appstore_scraper.scrape_app",
                        lambda app_id, app_name, count, cat, max_reviews, max_stars=3: [
                            {"source_id": f"appstore_{app_id}_1", "platform": "appstore"}
                        ])
    monkeypatch.setattr("backend.appstore_scraper.search_app_id", lambda name: None)
    results = scrape_appstore(NEW_SAMPLE_CONFIG)
    assert len(results) == 1  # only the curated surfing app


def test_scrape_appstore_ignores_apps_to_try_next(monkeypatch):
    """Suggestions are never scraped."""
    monkeypatch.setattr("backend.appstore_scraper.fetch_app_info",
                        lambda app_id: {"app_name": f"App {app_id}", "app_rating_count": 1000})
    monkeypatch.setattr("backend.appstore_scraper.scrape_app",
                        lambda app_id, app_name, count, cat, max_reviews, max_stars=3: [
                            {"source_id": f"appstore_{app_id}_1", "platform": "appstore"}
                        ])
    monkeypatch.setattr("backend.appstore_scraper.search_app_id",
                        lambda name: "9999999999")  # found
    results = scrape_appstore(NEW_SAMPLE_CONFIG)
    assert [r["source_id"] for r in results] == ["appstore_1042770271_1"]


def test_scrape_appstore_skips_unfound_apps_to_try(monkeypatch):
    """If search_app_id returns None, that app is silently skipped."""
    monkeypatch.setattr("backend.appstore_scraper.fetch_app_info",
                        lambda app_id: {"app_name": "Surfline", "app_rating_count": 12000})
    monkeypatch.setattr("backend.appstore_scraper.scrape_app",
                        lambda app_id, app_name, count, cat, max_reviews, max_stars=3: [
                            {"source_id": f"appstore_{app_id}_1", "platform": "appstore"}
                        ])
    monkeypatch.setattr("backend.appstore_scraper.search_app_id", lambda name: None)
    results = scrape_appstore(NEW_SAMPLE_CONFIG)
    assert len(results) == 1  # only curated app, not_found app skipped


def test_choose_reviews_keeps_to_the_ratings_asked_for():
    from backend.appstore_scraper import choose_reviews

    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    body = "I want to plan my week around the kids and see everyone at once, but there is no way to share one calendar with my partner today"
    rows = [{"source_id": str(n), "star_rating": n, "title": "Sharing", "body": body, "post_created_at": now.isoformat()} for n in (1, 2, 3)]
    chosen = lambda stars: sorted(r["star_rating"] for r in choose_reviews(rows, set(), now, 30, 10, stars)[0])
    assert chosen((1, 3)) == [1, 2, 3]
    assert chosen((1, 1)) == [1]
    assert chosen((2, 3)) == [2, 3]
