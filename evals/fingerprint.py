"""Fingerprints: short hashes that say exactly which prompt version produced a result.

A fingerprint is a hash of the request we'd send to Claude for a fixed dummy
input. It's built by calling the real analyzer (or judge) with a fake client
that records the request instead of sending it. So it covers everything that
changes the output: the prompt wording, the rubric pasted into it, the model,
max_tokens and temperature. Change any of those and the hash changes; change
only a comment and it doesn't.
"""
import hashlib
import json
from types import SimpleNamespace

from backend import analyzer
from evals import judge

_DUMMY_REVIEWS = [{"title": "T", "body": "B", "star_rating": 1}]
_DUMMY_FINDING = {"id": "x__n1", "app": "APP", "need": "N", "description": "D",
                  "quotes": [{"text": "Q", "result": "credited"}],
                  "reviews": [{"n": 1, "stars": 1, "title": "T", "body": "B"}]}


class _CapturingClient:
    """Stands in for anthropic.Anthropic: remembers the request, returns a canned reply."""

    def __init__(self, reply_text: str):
        self.request = None
        self.messages = self
        self._reply = reply_text

    def create(self, **kwargs):
        self.request = kwargs
        text = SimpleNamespace(type="text", text=self._reply)
        return SimpleNamespace(content=[text], stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=0, output_tokens=0))


def _hash(request: dict) -> str:
    return hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def analyzer_request() -> dict:
    client = _CapturingClient('{"unmet_needs": []}')
    analyzer.analyze_app_batch(client, "APP", "CATEGORY", _DUMMY_REVIEWS)
    return client.request


def judge_request() -> dict:
    client = _CapturingClient('{"score": 0}')
    judge.judge_finding(client, _DUMMY_FINDING)
    return client.request


def analyzer_fingerprint() -> str:
    return _hash(analyzer_request())


def judge_fingerprint() -> str:
    return _hash(judge_request())
