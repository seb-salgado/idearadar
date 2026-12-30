"""What a plan for a new loop is built from: the App Store apps behind the names
Claude gives, what a first run costs, and which reviews it reads.
backend/chat.py puts the plan together.
"""
from decimal import Decimal, ROUND_HALF_UP
import os
import re
from typing import Callable, Optional

import yaml

from backend.appstore_scraper import name_words, search_app
from backend.countries import ENGLISH, countries_of, valid_countries

# A small model for the chat: it names apps and settings, it reads no reviews.
MODEL = os.environ.get("SETUP_MODEL", "claude-haiku-5-5")

# A suggested loop plan starts small.
MAX_APPS = 5


class LoopError(ValueError):
    """A refused change to a loop's name or reading limits."""


def review_window(config_path: str = "config.yaml") -> dict:
    """Which reviews a run reads, from config.yaml, for the card's Reads line."""
    try:
        with open(config_path) as f:
            appstore = (yaml.safe_load(f) or {}).get("appstore", {})
    except OSError:
        appstore = {}
    return {
        "max_stars": 3,
        "max_age_days": appstore.get("max_age_days", 90),
        "max_reviews_per_app": appstore.get("max_reviews_per_app", 50),
    }


def stars_of(limits: dict) -> tuple:
    """The lowest and highest rating to read. Limits saved before 2026-12-28 have
    no lowest, which is 1."""
    return limits.get("min_stars", 1), limits.get("max_stars", 3)


def validate_limits(limits: dict, defaults: Optional[dict] = None, *, saved=None) -> None:
    defaults = defaults or review_window()
    if not isinstance(limits, dict) or set(limits) - {"min_stars", "countries"} != {"max_stars", "max_age_days", "max_reviews_per_app"}:
        raise LoopError("invalid_limits")
    days, cap = limits["max_age_days"], limits["max_reviews_per_app"]
    periods = (30, 90, 180, 365, None, defaults["max_age_days"])  # None is all time.
    caps = (50, 100, 200, defaults["max_reviews_per_app"])
    if saved:
        periods += (saved["max_age_days"],)
        caps += (saved["max_reviews_per_app"],)
    low, high = stars_of(limits)
    if (type(low) is not int or type(high) is not int or not 1 <= low <= high <= 5
            or days is not None and type(days) is not int or days not in periods
            or not valid_countries(limits)
            or cap is not None and (type(cap) is not int or cap not in caps)):
        raise LoopError("invalid_limits")


def estimate_first_run_usd(app_count: int, max_reviews_per_app: Optional[int] = 100, countries: int = 1,
                           translated: bool = False) -> float:
    """What a run costs if every app fills its limit: reading, plus sorting the
    findings. Fitted to real token counts (2026-12-24) and kept a little high,
    since a run mustn't cost more than its button says. The limit is for an app
    in all its countries together, so they only count without one. Reviews in other languages are translated first,
    up to 2 cents per 100 (measured 2026-12-29). Same as `estimate` in
    frontend/lib/limits.ts."""
    cap = 300 * countries if max_reviews_per_app is None else max_reviews_per_app
    cost = app_count * cap * Decimal("0.0020" if translated else "0.0018") + Decimal("0.10")
    return float(cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def price_of(app_count: int, limits: dict) -> float:
    """What reading this many apps under these limits costs at most."""
    return estimate_first_run_usd(app_count, limits["max_reviews_per_app"], len(countries_of(limits)),
                                  translated=bool(set(countries_of(limits)) - ENGLISH))


def short_app_name(store_name: str, asked_for: str = "") -> str:
    """The brand part of an App Store name: "MyFitnessPal: Calorie Counter"
    becomes "MyFitnessPal". The loop's tables and chips show this name.

    When the App Store name starts with the name Claude asked for ("Noom" for
    "Noom Weight Loss, Food Tracker"), that part is the brand, in the App
    Store's spelling."""
    asked = asked_for.strip()
    if asked and store_name.lower().startswith(asked.lower()):
        return store_name[:len(asked)]
    short = re.split(r"\s*[:|,]\s*|\s+[-–—]\s+", store_name, maxsplit=1)[0].strip()
    return short or store_name


def find_app(name: str, search: Callable[[str], Optional[dict]] = search_app) -> Optional[dict]:
    """The App Store's app for a name, its own name shortened to the brand.

    Kept only if the top search result shares a word with the name, so a
    misremembered name doesn't quietly become some other app. None too when
    the search can't answer.
    """
    try:
        found = search(name)
    except Exception:
        return None
    if found is None:
        return None
    wanted = name_words(name)
    if wanted and not wanted & name_words(found["name"]):
        return None
    return {**found, "name": short_app_name(found["name"], name)}


def find_apps(names: list[str], search: Callable[[str], Optional[dict]] = search_app) -> list[dict]:
    """The App Store's apps for these names, at most MAX_APPS, each once."""
    apps: list[dict] = []
    for name in names:
        app = find_app(name, search)
        if app and app["id"] not in [a["id"] for a in apps]:
            apps.append(app)
        if len(apps) == MAX_APPS:
            break
    return apps
