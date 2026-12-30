import json
from unittest.mock import MagicMock

import pytest

from evals.judge import build_prompt, judge_all

FINDING = {"id": "b1__n1", "app": "Yuka", "need": "trust scores", "description": "d",
           "quotes": [{"text": "paid scores", "result": "credited"}],
           "reviews": [{"n": 3, "stars": 1, "title": "t", "body": "I think these are paid scores"}]}


def make_client(reply):
    client = MagicMock()
    thinking, text = MagicMock(type="thinking"), MagicMock(type="text")
    text.text = reply
    client.messages.create.return_value.content = [thinking, text]
    return client


def test_prompt_includes_rubric_finding_and_full_reviews():
    prompt = build_prompt(FINDING)
    assert "Opportunity Rubric" in prompt
    assert "trust scores" in prompt
    assert "[3] Stars: 1/5" in prompt and "I think these are paid scores" in prompt


def test_judge_all_keys_results_by_finding_id():
    client = make_client(json.dumps({"score": 3, "rationale": "r"}))
    assert judge_all(client, [FINDING], workers=1) == {"b1__n1": {"score": 3, "rationale": "r"}}


def test_out_of_range_score_raises():
    client = make_client(json.dumps({"score": 7}))
    with pytest.raises(ValueError):
        judge_all(client, [FINDING], workers=1)
