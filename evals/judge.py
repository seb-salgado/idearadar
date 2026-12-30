"""Score each finding in a rating set with the opportunity rubric, using Claude as judge.

First version of the Eval 4 judge. In Phase 4 its scores are shown to the user as
a hidden-by-default suggestion; it is only trusted once it agrees with their ratings.

Usage: python -m evals.judge --label fix-max-tokens [--repeat 1]
"""
import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from backend.analyzer import _strip_json_fences, create_client

EVALS_DIR = Path(__file__).parent
RUBRIC = (EVALS_DIR.parent / "backend" / "prompts" / "opportunity_rubric.md").read_text()
MODEL = "claude-opus-5-5"


def build_prompt(finding: dict) -> str:
    reviews = "\n\n".join(
        f"[{r['n']}] Stars: {r['stars']}/5\nTitle: {r['title']}\n{r['body']}" for r in finding["reviews"]
    )
    quotes = "\n".join(f"- \"{q['text']}\"" for q in finding["quotes"])
    return f"""You are the LLM judge described in this rubric. Score one finding with it.

<rubric>
{RUBRIC}
</rubric>

<finding>
App: {finding['app']}
Need: {finding['need']}
Description: {finding['description']}
Evidence quotes:
{quotes}
</finding>

<cited_reviews>
{reviews}
</cited_reviews>

The finding comes from one app's reviews, so recurrence across apps is 1.
Return only the JSON object from the rubric's "LLM judge output" section. No markdown."""


def judge_finding(client, finding: dict) -> dict:
    message = client.messages.create(
        model=MODEL, max_tokens=4000,
        messages=[{"role": "user", "content": build_prompt(finding)}],
    )
    # The reply starts with a thinking block; the answer is in the text block.
    text = next(b.text for b in message.content if b.type == "text")
    result = json.loads(_strip_json_fences(text))
    if result.get("score") not in range(5):
        raise ValueError(f"{finding['id']}: score out of range: {result.get('score')}")
    return result


def judge_all(client, findings: list, workers: int = 6) -> dict:
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(lambda f: judge_finding(client, f), findings))
    return {f["id"]: r for f, r in zip(findings, results)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    load_dotenv()
    labels = EVALS_DIR / "labels"
    findings = json.loads((labels / f"phase4_findings_{args.label}_r{args.repeat}.json").read_text())["findings"]
    judged = judge_all(create_client(os.environ["ANTHROPIC_API_KEY"]), findings)
    out = labels / f"phase4_judge_{args.label}_r{args.repeat}.json"
    out.write_text(json.dumps({"model": MODEL, "judgments": judged}, indent=1, ensure_ascii=False))
    scores = [j["score"] for j in judged.values()]
    print({s: scores.count(s) for s in range(5)}, f"→ {out}")
