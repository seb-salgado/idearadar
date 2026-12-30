import json
from pathlib import Path

import pytest

from evals.key_report import load_grades, report

KEY = {
    "holdout_apps": ["H"],
    "items": {
        "K1": {"name": "one", "score": 4, "apps": ["A", "B", "H"]},
        "K2": {"name": "two", "score": 3, "apps": ["C"]},
        "K3": {"name": "three", "score": 3, "apps": ["A"]},
    },
}


def grades(**units):
    return {"unit": "finding", "grades": units}


def test_counts_units_per_key_item():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "K1"}, u2={"app": "B", "score": 2, "maps_to": "K1"},
               u3={"app": "C", "score": 3, "maps_to": "K2"})
    r = report(KEY, g)
    assert r["one_unit"] == ["K2"]
    assert r["many_units"] == ["K1"]
    assert r["missed"] == ["K3"]


def test_app_coverage_counts_listed_apps_only():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "K1"}, u2={"app": "Z", "score": 3, "maps_to": "K1"})
    r = report(KEY, g)
    assert r["items"]["K1"]["apps_covered"] == 1
    assert r["app_coverage"] == [1, 5]


def test_grouped_units_can_span_apps():
    g = {"unit": "opportunity", "grades": {"o1": {"apps": ["A", "B"], "score": 5, "maps_to": "K1"}}}
    r = report(KEY, g)
    assert r["items"]["K1"]["apps_covered"] == 2
    assert r["fours_hit"] == ["K1"]


def test_top_tier_wrong_and_zeros():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "zero"},
               u2={"app": "C", "score": 3, "maps_to": "FL-privacy", "key_score": 2},
               u3={"app": "C", "score": 2, "maps_to": "zero"},
               u4={"app": "C", "score": 3, "maps_to": "K2"})
    r = report(KEY, g)
    assert r["top_tier"] == 3
    assert sorted(r["top_tier_wrong"]) == ["u1", "u2"]
    assert r["top_tier_items"] == ["K2"]
    assert sorted(r["zeros"]) == ["u1", "u3"]


def test_units_scored_zero_are_hidden_and_count_nowhere():
    g = grades(u1={"app": "A", "score": 0, "maps_to": "zero"}, u2={"app": "C", "score": 0, "maps_to": "K2"})
    r = report(KEY, g)
    assert r["zeros"] == []
    assert r["units"] == 0
    assert "K2" in r["missed"]


def test_dev_split_drops_holdout_apps():
    g = grades(u1={"app": "H", "score": 4, "maps_to": "K1"}, u2={"app": "A", "score": 2, "maps_to": "K1"})
    r = report(KEY, g, split="dev")
    assert r["items"]["K1"]["apps_total"] == 2
    assert r["items"]["K1"]["units"] == 1
    assert r["fours_hit"] == []


def test_counts_findings_named_after_the_person():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "K1", "person_named": True},
               u2={"app": "C", "score": 3, "maps_to": "K2", "person_named": False},
               u3={"app": "C", "score": 1, "maps_to": "other"})
    assert report(KEY, g)["person_named"] == [1, 2]


def test_long_app_names_are_normalized():
    key = {**KEY, "app_names": {"App A: Long": "A"}}
    g = grades(u1={"app": "App A: Long", "score": 3, "maps_to": "K1"})
    assert report(key, g)["items"]["K1"]["apps_covered"] == 1


NAMED_KEY = {**KEY, "app_names": {"App A: Long": "A", "B": "B", "C": "C", "H": "H"}}


def test_rejects_an_unknown_app_when_the_key_has_app_names():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "K1"},
               u2={"app": "Reframe ", "score": 3, "maps_to": "K1"})
    with pytest.raises(ValueError, match="u2.*Reframe "):
        report(NAMED_KEY, g, split="dev")


def test_accepts_long_and_short_app_names_when_the_key_has_app_names():
    g = grades(u1={"app": "App A: Long", "score": 3, "maps_to": "K1"},
               u2={"app": "B", "score": 3, "maps_to": "K1"})
    assert report(NAMED_KEY, g)["items"]["K1"]["apps_covered"] == 2


def test_rejects_apps_given_as_a_string():
    g = {"unit": "opportunity", "grades": {"o1": {"apps": "BitePal", "score": 5, "maps_to": "K1"}}}
    with pytest.raises(ValueError, match="o1.*apps"):
        report(KEY, g)


def test_rejects_a_unit_with_no_app_at_all():
    with pytest.raises(ValueError, match="u1.*app"):
        report(KEY, grades(u1={"score": 3, "maps_to": "K1"}))


def test_rejects_a_maps_to_that_is_not_a_key_id_or_a_known_label():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "f1"}, u2={"app": "A", "score": 3, "maps_to": "Zero"},
               u3={"app": "A", "score": 3, "maps_to": "K9"}, u4={"app": "A", "score": 3, "maps_to": ["K1"]})
    with pytest.raises(ValueError) as e:
        report(KEY, g)
    for unit_id in ("u1", "u2", "u3", "u4"):
        assert unit_id in str(e.value)


def test_accepts_other_zero_and_stay_low_labels():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "other"}, u2={"app": "A", "score": 3, "maps_to": "zero"},
               u3={"app": "A", "score": 3, "maps_to": "FL-privacy"}, u4={"app": "A", "score": 3, "maps_to": "WL-pros"},
               u5={"app": "A", "score": 3, "maps_to": "VL-music"}, u6={"app": "A", "score": 3, "maps_to": "SL-filter"})
    assert report(KEY, g)["units"] == 6


def test_rejects_a_score_that_is_not_an_int():
    g = grades(u1={"app": "A", "score": "3", "maps_to": "K1"}, u2={"app": "A", "score": 2.5, "maps_to": "K1"},
               u3={"app": "A", "maps_to": "K1"})
    with pytest.raises(ValueError) as e:
        report(KEY, g)
    for unit_id in ("u1", "u2", "u3"):
        assert unit_id in str(e.value)


def test_rejects_person_named_that_is_not_a_bool():
    g = grades(u1={"app": "A", "score": 3, "maps_to": "K1", "person_named": "false"})
    with pytest.raises(ValueError, match="person_named"):
        report(KEY, g)


def test_lists_every_problem_in_one_error():
    g = grades(u1={"app": "A", "score": "x", "maps_to": "nope"}, u2={"app": ["A"], "score": 3, "maps_to": "K1"})
    with pytest.raises(ValueError) as e:
        report(KEY, g)
    assert str(e.value).count("\n") >= 2
    assert "u1" in str(e.value) and "u2" in str(e.value)


def test_load_grades_rejects_a_duplicate_unit_id(tmp_path):
    (tmp_path / "key.json").write_text(json.dumps(KEY))
    (tmp_path / "grades.json").write_text(
        '{"key_file": "key.json", "unit": "finding", "grades": {'
        '"u1": {"app": "A", "score": 3, "maps_to": "K1"}, "u1": {"app": "B", "score": 2, "maps_to": "K1"}}}')
    with pytest.raises(ValueError, match="u1"):
        load_grades(tmp_path / "grades.json")
