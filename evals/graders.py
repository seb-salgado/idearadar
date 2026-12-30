"""Code graders for Eval 1 (evidence is real) and Eval 2 (output is stable).

Both take analyzer outputs ({"unmet_needs": [...]}) and need no API calls.
"""
import re
from itertools import combinations

_ELLIPSIS = re.compile(r"\.\.\.|…")
MATCH_THRESHOLD = 0.5  # min overlap of cited reviews for two needs to count as the same need


def _normalize(text: str) -> str:
    """Words only: case, punctuation and spacing differences don't make a quote fake."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _fragments(quote: str) -> list[str]:
    """Split a quote on ellipses, so "I coach… no way to track" checks both parts."""
    parts = [_normalize(p) for p in _ELLIPSIS.split(quote)]
    return [p for p in parts if p]


def _appears_in(fragments: list[str], text: str) -> bool:
    """Every fragment appears in the text, in order."""
    pos = 0
    for frag in fragments:
        found = text.find(frag, pos)
        if found == -1:
            return False
        pos = found + len(frag)
    return True


def _valid_indices(need: dict, n_reviews: int) -> set[int]:
    return {i for i in need.get("review_indices", []) if isinstance(i, int) and 1 <= i <= n_reviews}


def quote_accuracy(reviews: list[dict], output: dict) -> dict:
    """Eval 1. For each quote: credited (in a review it cites), misattributed
    (in some other review of the batch), or not_found (paraphrased or invented)."""
    texts = [_normalize(f"{r.get('title', '')} {r['body']}") for r in reviews]
    quotes = []
    for need in output.get("unmet_needs", []):
        cited = _valid_indices(need, len(reviews))
        for quote in need.get("evidence_quotes", []):
            frags = _fragments(quote)
            if frags and any(_appears_in(frags, texts[i - 1]) for i in cited):
                result = "credited"
            elif frags and any(_appears_in(frags, t) for t in texts):
                result = "misattributed"
            else:
                result = "not_found"
            quotes.append({"need": need.get("need"), "quote": quote, "result": result})

    counts = {k: sum(q["result"] == k for q in quotes) for k in ("credited", "misattributed", "not_found")}
    return {"total": len(quotes), **counts, "quotes": quotes}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _pair_overlap(a: list[set], b: list[set]) -> float:
    """Greedy one-to-one match of needs by cited-review overlap. Returns 2*matches / (|a|+|b|)."""
    if not a and not b:
        return 1.0  # both empty agree; only reached when some other run is non-empty
    pairs = sorted(((_jaccard(x, y), i, j) for i, x in enumerate(a) for j, y in enumerate(b)), reverse=True)
    used_a, used_b, matches = set(), set(), 0
    for score, i, j in pairs:
        if score < MATCH_THRESHOLD:
            break
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            matches += 1
    return 2 * matches / (len(a) + len(b))


def stability(outputs: list[dict], n_reviews: int = 10_000) -> dict:
    """Eval 2. Average overlap of needs across every pair of runs on the same batch.
    Needs match when they cite mostly the same reviews, since names vary run to run.
    Score is None when every run came back empty: that's a failure, not stability."""
    runs = [[_valid_indices(n, n_reviews) for n in o.get("unmet_needs", [])] for o in outputs]
    overlaps = [_pair_overlap(a, b) for a, b in combinations(runs, 2)]
    return {
        "score": round(sum(overlaps) / len(overlaps), 3) if overlaps and any(runs) else None,
        "need_counts": [len(r) for r in runs],
    }
