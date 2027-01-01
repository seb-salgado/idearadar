"""The ⌘K palette's search across every loop (chat 2026-10-29)."""
from fastapi.testclient import TestClient

from backend.storage import _snippet, create_loop, get_people_brief, search, short_app_name
from tests.test_grouping_view import BITE, CAL, JUDGED, LOOP, MFP, SCAN, db, grouped  # noqa: F401 (fixtures)


def make_loops(*names):
    """Loops 1, 2, 3…, so the grouping fixture's LOOP (3) is a real loop."""
    return [create_loop({"name": n, "category": "c", "curated_apps": [], "app_names": {}}) for n in names]


def test_finds_findings_by_name_only(grouped):
    make_loops("Sobriety", "Baby sleep", "Calorie tracker apps")
    found = search("JUDGED")["findings"]
    # Once, though it's in two apps.
    assert [(f["id"], f["loop_id"], f["score"]) for f in found] == [(grouped[JUDGED]["id"], LOOP, 5)]
    # Every description is "about <name>": a match there only would show nothing in bold.
    assert search("about")["findings"] == []


def test_never_finds_what_the_dashboard_hides(grouped):
    make_loops("a", "b", "c")
    assert search("crashes")["findings"] == []
    # c3 is cited only by the row scored 0.
    assert "c3" not in [q["source_id"] for q in search("body c3")["quotes"]]


def test_quotes_are_each_review_once_with_the_finding_that_cites_it(grouped):
    make_loops("a", "b", "c")
    found = search("body")
    assert sorted(q["source_id"] for q in found["quotes"]) == ["b1", "b2", "b3", "c1", "c2", "m1"]
    b2 = next(q for q in found["quotes"] if q["source_id"] == "b2")
    assert b2 == {"source_id": "b2", "loop_id": LOOP, "finding_id": grouped[JUDGED]["id"], "text": "body b2"}


def test_every_matching_quote_is_listed(db):
    from tests.test_grouping_view import add_finding, person, row
    from backend.storage import save_grouping_state
    make_loops("a", "b", "c")
    reviews = [(f"r{i}", "2026-09-01") for i in range(150)]
    finding = add_finding(BITE, "BitePal", reviews)
    save_grouping_state(LOOP, {"rows": [row("r", BITE, "BitePal", [finding], "o", name="n")],
                               "opportunities": [person("o", ["r"], name="n", score=2, display_score=2)]},
                        removed_opportunity_ids=[])
    assert len(search("body")["quotes"]) == 150


def test_apps_and_loops(grouped):
    make_loops("Sobriety", "Baby sleep", "Calorie tracker apps")
    assert [(a["app_id"], a["loop_id"]) for a in search("myfitness")["apps"]] == [(MFP, LOOP)]
    # By the short name the palette shows: "BitePal: Food Calorie Tracker" is "BitePal".
    assert [a["app_id"] for a in search("bitepal")["apps"]] == [BITE]
    assert search("food calorie")["apps"] == []
    assert [lp["name"] for lp in search("sleep")["loops"]] == ["Baby sleep"]


def test_blank_query_finds_nothing(grouped):
    make_loops("a", "b", "c")
    assert search("   ") == {"total": 0, "findings": [], "quotes": [], "apps": [], "loops": []}


def test_snippet_starts_at_the_sentence_or_near_the_match():
    assert _snippet("Love it. Hate the streak thing.", 18) == "Hate the streak thing."
    long = "word " * 30 + "streak here"
    snip = _snippet(long, long.index("streak"))
    assert snip.startswith("…") and "streak here" in snip and len(snip) < 70


def test_short_app_name():
    assert short_app_name("Cal AI - Calorie Tracker") == "Cal AI"
    assert short_app_name("MyFitnessPal: Calorie Counter") == "MyFitnessPal"
    assert short_app_name("Sunflower – Sober Tracker") == "Sunflower"
    assert short_app_name("Calorie Counter by FatSecret") == "Calorie Counter by FatSecret"
    # The tagline first, or run on from the brand.
    assert short_app_name("Calorie Counter - MyNetDiary") == "MyNetDiary"
    assert short_app_name("Food Calorie Tracker: BitePal") == "BitePal"
    assert short_app_name("Loosid Recovery & Sober App") == "Loosid"
    assert short_app_name("Nomo -  Sobriety Clocks") == "Nomo"
    # No brand to find, so the name stays as it was.
    assert short_app_name("Calorie Counter - Fast & Easy") == "Calorie Counter"
    assert short_app_name("Sober App") == "Sober App"
    assert short_app_name("I Am Sober") == "I Am Sober"


def test_people_brief_keeps_order_and_skips_hidden(grouped):
    ids = [grouped[SCAN]["id"], 9999, grouped[JUDGED]["id"]]
    assert [p["id"] for p in get_people_brief(ids)] == [grouped[SCAN]["id"], grouped[JUDGED]["id"]]
    assert get_people_brief([]) == []


def test_api(grouped):
    make_loops("a", "b", "c")
    from backend.api import app
    client = TestClient(app)
    assert client.get("/api/search", params={"q": "judged"}).json()["findings"][0]["score"] == 5
    brief = client.get("/api/people/brief", params={"ids": f"{grouped[SCAN]['id']}"}).json()
    assert brief[0]["score"] == 2
    assert client.get("/api/people/brief", params={"ids": "x"}).status_code == 422


def test_total_counts_what_the_results_page_lists(grouped):
    make_loops("a", "b", "c")
    shown = len({q["finding_id"] for q in search("body")["quotes"]})
    assert shown and search("body")["total"] == shown
    # By a description, which the page shows and the palette doesn't.
    assert search("about")["total"] == shown
    assert search("zzzz")["total"] == 0
