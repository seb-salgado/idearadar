"""Why an app is suggested, from the reviews that name it."""
import json
from types import SimpleNamespace

from backend import reasons

REVIEW = {"app_name": "Outlook", "title": "Meh", "body": "Proton Mail is nicer"}


class Claude:
    """Answers every request with `reason`, and keeps the prompts."""
    def __init__(self, reason="It is nicer.", stop="end_turn"):
        self.prompts, self.messages = [], self
        self.answer = SimpleNamespace(stop_reason=stop, content=[
            SimpleNamespace(type="text", text=json.dumps({"reason": reason}))])

    def create(self, **asked):
        self.prompts.append(asked["messages"][0]["content"])
        return self.answer


def add(client, *apps, reviews=(REVIEW,)):
    return reasons.add_reasons(client, list(apps), lambda app: list(reviews))


def test_the_reason_is_written_from_the_reviews():
    claude = Claude(" It is nicer. ")
    assert add(claude, {"id": "5", "name": "Encrypted Email - Proton Mail", "called": "Proton Mail"}) == [
        {"id": "5", "name": "Encrypted Email - Proton Mail", "called": "Proton Mail", "reason": "It is nicer."}]
    prompt, = claude.prompts
    assert "Proton Mail is nicer" in prompt and 'of="Outlook"' in prompt and "Encrypted" not in prompt


def test_no_review_or_a_reason_already_there_costs_nothing():
    claude, app = Claude(), {"id": "5", "name": "Proton Mail"}
    assert add(claude, app, reviews=()) == [app]
    assert add(claude, {**app, "reason": "Why"}) == [{**app, "reason": "Why"}]
    assert claude.prompts == []


def test_an_empty_or_failed_reason_is_left_out():
    app = {"id": "5", "name": "Proton Mail"}
    assert add(Claude("  "), app) == add(Claude(stop="max_tokens"), app) == [app]


def test_an_older_suggestion_goes_by_its_short_name():
    claude = Claude()
    add(claude, {"id": "5", "name": "Encrypted Email - Proton Mail"})
    assert "names Proton Mail." in claude.prompts[0]
