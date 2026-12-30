"""Reviews in other languages, read and shown in English."""
import json
from types import SimpleNamespace

import pytest

from backend import storage
from backend.analyzer import build_analyzer_prompt
from backend.translator import MAX_REVIEWS, add_english, batches, in_english, maybe_foreign, translate

ITALIAN = "Ho prenotato un deposito ma il negozio era chiuso e nessuno mi ha risposto per tutto il giorno, quindi ho perso il treno."
ENGLISH = "I booked a deposit but the shop was closed and nobody answered me for the whole day, so I missed my train."


def review(n, body=ITALIAN, title="Chiuso"):
    return {"source_id": f"appstore_1_{n}", "title": title, "body": body, "star_rating": 1,
            "post_created_at": "2026-12-01T00:00:00+00:00", "channel": "Bounce", "url": ""}


class Claude:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(stop_reason="end_turn", content=[
            SimpleNamespace(type="text", text=json.dumps({"reviews": reply}))])


@pytest.mark.parametrize("body", [
    ITALIAN,
    "Quiero eliminar la suscripción y no me deja, llevo una semana intentándolo.",
    "Leider kann man in der App die Zeiten nicht ändern und der Support antwortet nicht.",
    "Het is niet mogelijk om in de app een andere tijd te kiezen, dus ik was mijn geld kwijt.",
    "Абсолютно неудобен в отправке писем, не первый раз письмо не отправляется",
    "とても使いにくいです。予約した店が閉まっていました。",
])
def test_other_languages_are_checked(body):
    assert maybe_foreign(review(1, body))


def test_ordinary_english_is_not_sent():
    assert not maybe_foreign(review(1, ENGLISH))
    claude = Claude()
    assert add_english(claude, [review(1, ENGLISH)], {}, lambda _: None) == 0
    assert claude.calls == []


def answer(number, title="Closed", body=ENGLISH, language="Italian"):
    return {"number": number, "language": language, "title": title, "body": body}


def test_every_review_needs_an_answer_that_is_really_in_english():
    claude = Claude([answer(1), answer(9), answer(2, "", "", "English"), answer(3, "Chiuso", ITALIAN + "!")])
    assert translate(claude, [review(n) for n in (1, 2, 3, 4)]) == {
        "appstore_1_1": {"english_title": "Closed", "english_body": ENGLISH}, "appstore_1_2": {}}


def test_a_skipped_review_is_asked_about_once_more():
    reviews, saved = [review(1), review(2)], {}
    claude = Claude([answer(1)], [answer(1)])
    assert add_english(claude, reviews, {}, saved.update) == 2
    assert list(saved) == ["appstore_1_1", "appstore_1_2"]
    assert not any("untranslated" in r for r in reviews)


def test_reviews_that_fail_twice_are_read_as_written_and_the_others_are_kept():
    reviews = [review(n) for n in range(MAX_REVIEWS + 1)]
    saved = {}
    claude = Claude(RuntimeError("busy"), [answer(1)], RuntimeError("busy"))
    assert add_english(claude, reviews, {}, saved.update) == 1
    assert list(saved) == [f"appstore_1_{MAX_REVIEWS}"]
    assert in_english(reviews[0])["body"] == ITALIAN and in_english(reviews[-1])["body"] == ENGLISH
    assert reviews[-1]["body"] == ITALIAN
    assert "word for word in the review's own language" in build_analyzer_prompt("A", "x", reviews)
    assert "own language" not in build_analyzer_prompt("A", "x", [in_english(reviews[-1])])


def test_a_stored_translation_is_not_paid_for_again():
    claude = Claude()
    stored = {"appstore_1_1": {"english_title": "Closed", "english_body": ENGLISH}}
    assert add_english(claude, [review(1)], stored, lambda _: None) == 1
    assert claude.calls == []


def test_long_reviews_are_split_into_batches():
    assert [len(b) for b in batches([review(n, "ciao " * 1500) for n in range(3)])] == [1, 1, 1]


def test_storage_keeps_the_original_and_shows_the_english(tmp_path):
    db = tmp_path / "t.db"
    storage.startup_db(db)
    for n in (1, 2):
        storage.save_raw_review(review(n), passed_prefilter=True, run_id="r", db_path=db)
    english = {"appstore_1_1": {"english_title": "Closed", "english_body": ENGLISH}}
    storage.save_translations(english, db)
    assert storage.get_translations(["appstore_1_1", "appstore_1_2"], db) == english
    with storage.get_connection(db) as conn:
        rows = conn.execute("SELECT title, body, english_title, english_body FROM raw_reviews ORDER BY source_id").fetchall()
        read = conn.execute(f"SELECT {storage.text_as_read(conn)} FROM raw_reviews ORDER BY source_id").fetchall()
    assert storage._shown_review(rows[0]) == {"title": "Closed", "body": ENGLISH,
                                              "original": {"title": "Chiuso", "body": ITALIAN}}
    assert storage._shown_review(rows[1]) == {"title": "Chiuso", "body": ITALIAN}
    assert [r["body"] for r in read] == [ENGLISH, ITALIAN]
