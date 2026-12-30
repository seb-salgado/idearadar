"""The App Store countries a watchlist can read. Apple keeps a separate feed of
reviews for each, with at most 500 in it.

The same list is in frontend/lib/countries.ts; tests/test_countries.py compares them.
"""
US = "us"
DEFAULT = [US]
# Each one is up to 10 more requests to Apple per app.
MAX_COUNTRIES = 10

COUNTRIES = {
    "us": "United States", "ar": "Argentina", "au": "Australia", "at": "Austria", "be": "Belgium",
    "br": "Brazil", "ca": "Canada", "cl": "Chile", "co": "Colombia", "cz": "Czechia", "dk": "Denmark",
    "eg": "Egypt", "fi": "Finland", "fr": "France", "de": "Germany", "gr": "Greece", "hk": "Hong Kong",
    "hu": "Hungary", "in": "India", "id": "Indonesia", "ie": "Ireland", "il": "Israel", "it": "Italy",
    "jp": "Japan", "my": "Malaysia", "mx": "Mexico", "nl": "Netherlands", "nz": "New Zealand",
    "no": "Norway", "pe": "Peru", "ph": "Philippines", "pl": "Poland", "pt": "Portugal", "ro": "Romania",
    "sa": "Saudi Arabia", "sg": "Singapore", "za": "South Africa", "kr": "South Korea", "es": "Spain",
    "se": "Sweden", "ch": "Switzerland", "tw": "Taiwan", "th": "Thailand", "tr": "Turkey", "ua": "Ukraine",
    "ae": "United Arab Emirates", "gb": "United Kingdom", "vn": "Vietnam",
}
# Where reviews are mostly written in English.
ENGLISH = {"us", "gb", "ca", "au", "ie", "nz", "sg", "za", "in", "ph"}


def countries_of(limits) -> list[str]:
    """The countries these limits read. Saved limits leave out the default, so
    ones from before 2026-12-29 mean the same."""
    return list((limits or {}).get("countries") or DEFAULT)


def with_countries(limits: dict, codes) -> dict:
    """The limits with other countries, always in the list's order, so the same
    choice is always saved the same way."""
    picked = [c for c in COUNTRIES if c in set(codes)]
    rest = {k: v for k, v in limits.items() if k != "countries"}
    return rest if picked in ([], DEFAULT) else {**rest, "countries": picked}


def valid_countries(limits: dict) -> bool:
    if "countries" not in limits:
        return True
    codes = limits["countries"]
    return (isinstance(codes, list) and 1 <= len(codes) <= MAX_COUNTRIES
            and all(isinstance(c, str) and c in COUNTRIES for c in codes) and len(set(codes)) == len(codes))


def names_of(limits) -> str:
    return ", ".join(COUNTRIES[c] for c in countries_of(limits))
