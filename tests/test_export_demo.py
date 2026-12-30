from backend import export_demo
from backend.export_demo import renamed, without_contacts


def test_contact_details_in_reviews_are_taken_out():
    review = {"body": "Call +31 6 1234 5678 or me@example.com", "source_id": "appstore_123456789_14353451847"}
    assert without_contacts([review]) == [{"body": "Call [phone number] or [email address]",
                                           "source_id": "appstore_123456789_14353451847"}]


def test_signatures_are_taken_out():
    assert without_contacts({"body": "No answer. Kind regards, Jane Doe."}) == {"body": "No answer. Kind regards, [name]"}


def test_dates_stay():
    for text in ("Since 25.11.2026 I wait", "On 2026-11-25 10 times", "Paid 12/05/2026"):
        assert without_contacts({"body": text}) == {"body": text}


def test_old_chats_say_watchlist():
    chat = {"title": "New budgeting loop", "turns": [{"role": "user", "text": "Start loop"}, {"role": "run", "run_id": "loop"}]}
    out = renamed(chat)
    assert out["title"] == "New budgeting watchlist"
    assert out["turns"] == [{"role": "user", "text": "Start watchlist"}, {"role": "run", "run_id": "loop"}]


def test_notes_on_apps_not_queued_are_left_out():
    activity = {"runs": [{"log_lines": ["Starting scrape...", "Didn't queue PayPal (1): that id is Facebook", "Done"]}]}
    assert export_demo.without_app_checks(activity)["runs"][0]["log_lines"] == ["Starting scrape...", "Done"]


def test_the_watchlists_come_in_the_demos_order_and_a_new_one_last():
    names = ["Something new", "Weather", "Counting calories"]
    assert [l["name"] for l in export_demo.in_order([{"name": n} for n in names])] == [
        "Counting calories", "Weather", "Something new"]
