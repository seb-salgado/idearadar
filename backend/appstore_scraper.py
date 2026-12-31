import httpx
import re
import time
from datetime import datetime, timezone, timedelta
from typing import Optional

from backend.countries import DEFAULT, ENGLISH, US

NOISE_WORDS = frozenset({
    "crash", "crashes", "crashed", "crashing",
    "bug", "bugs", "buggy",
    "glitch", "glitches", "glitchy",
    "ad", "ads", "advertisement", "advertisements",
})


UNSPACED = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]")
NO_TIME = datetime.min.replace(tzinfo=timezone.utc)  # A review without a date we can read.


def prefilter_review(review: dict, max_age_days: int = 90, now: Optional[datetime] = None) -> bool:
    """Return True if this review is worth sending to Claude.

    `now` defaults to the current time; evals pass a fixed date so the result never drifts.
    """
    now = now or datetime.now(tz=timezone.utc)
    return review_time(review) >= now - timedelta(days=max_age_days) and usable_content(review)


def review_time(review):
    try:
        created = datetime.fromisoformat(review["post_created_at"].replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return created.astimezone(timezone.utc)
    except (AttributeError, KeyError, ValueError):
        return NO_TIME


def usable_content(review):
    # Length filter (≥20 words). Chinese, Japanese and Thai don't put spaces
    # between words; 40 of their letters say about as much.
    body = review.get("body", "")
    if len(body.split()) < 20 and len(UNSPACED.findall(body)) < 40:
        return False

    # Noise keyword filter
    words = set(re.findall(r'\b[a-z]+\b', body.lower()))
    # "ad" is an ordinary word in Italian, among others.
    if words & (NOISE_WORDS if (review.get("country") or US) in ENGLISH else NOISE_WORDS - {"ad"}):
        return False

    return True


ITUNES_TOP_FREE_URL = "https://itunes.apple.com/us/rss/topfreeapplications/limit={limit}/genre={genre_id}/json"
ITUNES_REVIEWS_URL = "https://itunes.apple.com/{country}/rss/customerreviews/id={app_id}/page={page}/sortby=mostrecent/json"
ITUNES_LOOKUP_URL = "https://itunes.apple.com/lookup"
ITUNES_SEARCH_URL = "https://itunes.apple.com/search"

CURATED_CATEGORY_MAP = {
    "surfing": "sports",
    "babies": "health & fitness",
}


def _parse_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def parse_chart_entry(entry: dict) -> dict:
    return {
        "app_id": entry["id"]["attributes"]["im:id"],
        "app_name": entry["im:name"]["label"],
    }


def parse_review(entry: dict, app_id: str, app_name: str, app_rating_count: int, category: str,
                 country: str = US) -> dict:
    return {
        "source_id": f"appstore_{app_id}_{entry['id']['label']}",
        "platform": "appstore",
        "source_type": "review",
        "parent_title": None,
        "title": entry.get("title", {}).get("label") or "",
        "body": entry.get("content", {}).get("label") or "",
        "url": f"https://apps.apple.com/{country}/app/id{app_id}",
        "country": country,
        "channel": app_name,
        "upvotes": None,
        "post_created_at": entry.get("updated", {}).get("label") or "",
        "star_rating": _parse_int(entry.get("im:rating", {}).get("label")),
        "app_rating_count": app_rating_count,
        "developer_reply_text": None,
        "developer_replied_at": None,
        "category": category,
        "theme": None,
        "signal_strength": None,
        "summary": None,
    }


def fetch_app_info(app_id: str) -> dict:
    with httpx.Client(timeout=10) as client:
        response = client.get(ITUNES_LOOKUP_URL, params={"id": app_id})
        response.raise_for_status()
    results = response.json().get("results", [])
    if not results:
        return {"app_name": "Unknown", "app_rating_count": 0, "icon_url": None}
    return {
        "app_name": results[0].get("trackName", "Unknown"),
        "app_rating_count": results[0].get("userRatingCount", 0),
        "icon_url": results[0].get("artworkUrl100"),
    }


def lookup_app_name(app_id: str) -> Optional[str]:
    """The App Store's name for this id, or None if no app has it.

    An id can also belong to a song, film or book; those are None too.
    """
    with httpx.Client(timeout=10) as client:
        response = client.get(ITUNES_LOOKUP_URL, params={"id": app_id})
        response.raise_for_status()
    for result in response.json().get("results", []):
        if result.get("kind") == "software":
            return result.get("trackName")
    return None


def search_app_id(app_name: str) -> Optional[str]:
    """Search iTunes for an app by name. Returns the top result's ID, or None."""
    with httpx.Client(timeout=10) as client:
        response = client.get(ITUNES_SEARCH_URL, params={
            "term": app_name,
            "entity": "software",
            "limit": 1,
            "country": "us",
        })
        response.raise_for_status()
    results = response.json().get("results", [])
    if not results:
        return None
    track_id = results[0].get("trackId")
    if not track_id:
        return None
    return str(track_id)


# Words too common in app names to show two names mean the same app.
_NAME_FILLER = {"app", "apps", "the", "and", "for", "with", "your"}


def name_words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", name.lower())
            if len(w) >= 3 and not w.isdigit() and w not in _NAME_FILLER}


def search_apps(term: str, limit: int = 8) -> list[dict]:
    """App Store apps matching a name, best first, as {"id", "name", "maker", "icon_url", "genre"}."""
    with httpx.Client(timeout=10) as client:
        response = client.get(ITUNES_SEARCH_URL, params={
            "term": term,
            "entity": "software",
            "limit": limit,
            "country": "us",
        })
        response.raise_for_status()
    return [{
        "id": str(app["trackId"]),
        "name": app.get("trackName", term),
        "maker": app.get("artistName"),
        "icon_url": app.get("artworkUrl100"),
        "genre": app.get("primaryGenreName"),
    } for app in response.json().get("results", []) if app.get("trackId")]


def search_app(app_name: str) -> Optional[dict]:
    """The top App Store match for a name, as {"id", "name", "icon_url"}, or None."""
    found = search_apps(app_name, limit=1)
    return {k: found[0][k] for k in ("id", "name", "icon_url")} if found else None


class Page(list):
    """Keep the iterable returned to old scraper callers."""
    def __init__(self, entries, failed=False):
        super().__init__(entries)
        self.status = "failed" if failed else "ok" if self else "empty"


def wait(seconds, check):
    """Sleep, but stop soon after the user does."""
    while seconds > 0:
        check()
        time.sleep(min(1, seconds))
        seconds -= 1


def fetch_reviews_page(app_id: str, page: int, retries: int = 4, check=lambda: None, country: str = US) -> Page:
    """`check` runs before each try and may raise to stop fetching."""
    url = ITUNES_REVIEWS_URL.format(country=country, app_id=app_id, page=page)
    failed = True
    for attempt in range(retries):
        check()
        try:
            with httpx.Client(timeout=10) as client:
                # A new address each time, or Apple's cache repeats its last answer.
                response = client.get(f"{url}?t={time.time_ns()}")
                if response.status_code == 404:
                    return Page([])
                response.raise_for_status()
            entries = response.json()["feed"].get("entry") or []
            if isinstance(entries, dict):
                entries = [entries]
            reviews = Page(e for e in entries if "im:rating" in e)
            if reviews:
                return reviews
            # Apple sends empty pages at random, so one doesn't mean there are no reviews.
            failed, pause = False, EMPTY_PAGE_WAIT
        except Exception:
            failed, pause = True, RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)]
        if attempt < retries - 1:
            wait(pause, check)
    return Page([], failed=failed)


REVIEWS_PER_PAGE = 50
RETRY_WAITS = (1, 5, 15)  # Seconds. Apple refuses for a while when it's asked too fast.
EMPTY_PAGE_WAIT = 1  # Seconds before asking for an empty page again.
EMPTY_FEED_WAIT = 10  # Seconds before asking again for a feed with nothing at all.
LAST_PAGE = 10  # Apple shares no more than 10 pages (500 reviews) per country


def feed_end(pages, capped):
    """Why fetching ended, from the size of each page (None for a failed one)."""
    last, before = pages[-1], pages[-2] if len(pages) > 1 else None
    # When page 10 is empty, page 9 decides.
    tail = before if last == 0 else last
    if len(pages) == LAST_PAGE and (tail or 0) >= REVIEWS_PER_PAGE:
        return "limit"  # Apple had more, whatever the pages before gave.
    if capped:
        return "cap"
    if None not in pages and (0 < last < REVIEWS_PER_PAGE or last == before == 0):
        return "complete"
    return "unknown"


def choose_reviews(reviews, seen, started_at, max_age_days, cap, stars=(1, 3)):
    """Choose one app's reviews, newest first. Return the reason and count for empty selections.

    When they don't all fit under the cap, 1–3★ ones go first and 4–5★ ones take
    the places left: most feeds are mostly praise, which would push out the rest."""
    # Without a period, any review with a date we can read.
    cutoff = NO_TIME + timedelta(days=1) if max_age_days is None else started_at - timedelta(days=max_age_days)
    unique = {}
    for review in sorted(reviews, key=review_time, reverse=True):
        unique.setdefault(review["source_id"], review)
    recent = [r for r in unique.values() if stars[0] <= r["star_rating"] <= stars[1] and review_time(r) >= cutoff]
    new = [r for r in recent if r["source_id"] not in seen]
    usable = [r for r in new if usable_content(r)]
    selected = sorted(usable, key=lambda r: r["star_rating"] > 3)[:cap]
    selected.sort(key=review_time, reverse=True)
    if selected:
        return selected, None, len(selected)
    if not recent:
        return [], "no_recent_reviews", 0
    if not new:
        return [], "no_new_reviews", 0
    return [], "nothing_usable", len(new)


def scrape_app(app_id: str, app_name: str, app_rating_count: int, category: str,
               max_reviews: Optional[int], max_stars: int = 3, *, seen=None,
               started_at=None, max_age_days=90, stars=(1, 3), report=None, check=None,
               country=US) -> list[dict]:
    """`report` is given what the feed did: "received", "failed", "feed_oldest_at" and "feed_end"."""
    max_stars = max(max_stars, stars[1])
    results = []
    pages, oldest = [], None

    def ended(rows, capped=False):
        if report is not None:
            report.update(feed_end=feed_end(pages, capped), feed_oldest_at=oldest and oldest.isoformat())
        return rows

    seen_ids: set[str] = set()
    options = {**({"check": check} if check else {}), **({"country": country} if country != US else {})}
    for page in range(1, LAST_PAGE + 1):
        entries = fetch_reviews_page(app_id, page, **options)
        failed = getattr(entries, "status", None) == "failed"
        pages.append(None if failed else len(entries))
        if report is not None and failed:
            report["failed"] = True
        for entry in entries:
            review_id = entry.get("id", {}).get("label", "")
            if not review_id or review_id in seen_ids:
                continue
            seen_ids.add(review_id)
            parsed = parse_review(entry, app_id, app_name, app_rating_count, category, country)
            if report is not None:
                report["received"] = True
            at = review_time(parsed)
            if at > NO_TIME and (oldest is None or at < oldest):
                oldest = at
            if 1 <= parsed["star_rating"] <= max_stars:
                results.append(parsed)
        if max_reviews is not None and len(results) >= max_reviews:
            if started_at is None:
                return ended(results[:max_reviews], capped=True)
            selected, _, _ = choose_reviews(results, seen or set(), started_at, max_age_days, max_reviews, stars)
            # A 4–5★ review only holds its place until an older 1–3★ one turns up.
            settled = stars[0] > 3 or all(r["star_rating"] <= 3 for r in selected)
            if len(selected) == max_reviews and settled:
                # Keep the raw reviews through the last eligible one for storage.
                results.sort(key=review_time, reverse=True)
                return ended(results[:results.index(selected[-1]) + 1], capped=True)
        # An empty page isn't the end: Apple's feed has empty pages in the
        # middle (seen 2026-10-02 on 13 of 29 apps). The last page is short.
        if 0 < len(entries) < REVIEWS_PER_PAGE:
            break
    return ended(results)


def merge_reports(reports: list[dict]) -> dict:
    """What an app's feeds did, over its countries. Where Apple had more than it
    shares, the one that ends soonest says how far back all of them go."""
    if len(reports) == 1:
        return reports[0]
    out = {k: True for k in ("received", "failed") if any(r.get(k) for r in reports)}
    ends = [r.get("feed_end", "unknown") for r in reports]
    out["feed_end"] = next(end for end in ("limit", "unknown", "cap", "complete") if end in ends)
    cut = out["feed_end"] == "limit"
    dates = [r["feed_oldest_at"] for r in reports if r.get("feed_oldest_at") and (not cut or r["feed_end"] == "limit")]
    out["feed_oldest_at"] = (max if cut else min)(dates, key=datetime.fromisoformat) if dates else None
    return out


def scrape_appstore(config: dict) -> list[dict]:
    appstore_cfg = config.get("appstore", {})
    if not appstore_cfg:
        return []
    max_reviews = appstore_cfg.get("max_reviews_per_app", 50)
    selection = config.get("selection")
    results = []

    # Curated lists only — no more category scraping
    for list_name, app_ids in appstore_cfg.get("curated_lists", {}).items():
        cat = CURATED_CATEGORY_MAP.get(list_name, list_name)
        for app_id in app_ids:
            report = config.get("report", {})
            try:
                info = fetch_app_info(str(app_id))
            except Exception:
                info = {}
            name = info.get("app_name")
            if not name or name == "Unknown":
                name = report.get("app_name") or str(app_id)
            icon_url = info.get("icon_url") or report.get("icon_url")
            report.update(app_name=name, icon_url=icon_url)
            options = {}
            if selection:
                options = {"seen": selection["seen"][str(app_id)], "started_at": selection["started_at"],
                           "max_age_days": appstore_cfg["max_age_days"], "stars": appstore_cfg.get("stars", (1, 3)),
                           "check": config["check"]}
            # One country after the other. Each gives up to the limit, and
            # choose_reviews then takes the newest of them all.
            reviews, reports = [], []
            for country in appstore_cfg.get("countries") or DEFAULT:
                if selection:
                    reports.append({})
                    options["report"] = reports[-1]
                if country != US:
                    options["country"] = country
                else:
                    options.pop("country", None)
                reviews.extend(scrape_app(str(app_id), name,
                                          info.get("app_rating_count", 0), cat, max_reviews, **options))
            if len(reports) > 1:
                # Apple sometimes says a country has no reviews when it has
                # (seen 2026-12-30), so those that came back empty are asked once more.
                countries = appstore_cfg["countries"]
                empty = [i for i, r in enumerate(reports) if not r.get("received") and not r.get("failed")]
                if empty:
                    time.sleep(EMPTY_FEED_WAIT)
                for i in empty:
                    if not fetch_reviews_page(str(app_id), 1, check=config["check"], country=countries[i]):
                        continue
                    reports[i] = {}
                    reviews.extend(scrape_app(str(app_id), name, info.get("app_rating_count", 0), cat, max_reviews,
                                              **{**options, "report": reports[i], "country": countries[i]}))
            if reports:
                report.update(merge_reports(reports))
            for review in reviews:
                review["icon_url"] = icon_url
            results.extend(reviews)

    return results
