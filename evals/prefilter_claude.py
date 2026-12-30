"""Claude's yes/no pre-label for the Eval 3 prefilter set: does each review contain a real unmet need?

Shown to the user behind a hidden-by-default toggle on the labeling page. Like the Phase 4
judge, it is only trusted once it agrees with their blind labels (see prefilter_report.py).
It sees the same thing the user sees: app, stars, title, body. Never the rejection reason.

Usage: python -m evals.prefilter_claude [--version prefilter_v1]
       python -m evals.prefilter_claude --page-data out.json   # no API calls: builds the
       labeling page's reviews.json (visible fields + Claude's label, never the rejection reason)
"""
import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from backend.analyzer import _strip_json_fences, create_client

EVALS_DIR = Path(__file__).parent
MODEL = "claude-opus-5-5"
EFFORT = "low"  # a yes/no call on one short review; low effort keeps the run well under $1
PRICE_PER_MTOK = {"input": 4.00, "output": 20.00}  # claude-opus-5-5

# The same definition is shown on the labeling page, so the user and Claude label against one question.
NEED_DEFINITION = """Answer "yes" if the review names something the person needs or wants that the app
fails to give them, specific enough that you could say what a product would have to do.
A bug, crash or ad complaint is "yes" only when it also reveals a need beyond "fix it" or
"remove the ads" (e.g. "sync keeps failing and I need my log on both my phone and iPad").
Answer "no" for: a pure bug/crash report, an ad or price complaint with nothing behind it,
a vague rant ("worst app ever"), praise, or text too short or unclear to name a need."""


def build_prompt(review: dict) -> str:
    return f"""You are helping evaluate a filter that drops App Store reviews before analysis.
Decide whether this review contains a real unmet need.

{NEED_DEFINITION}

<review>
App: {review['app']}
Stars: {review['stars']}/5
Title: {review['title']}
{review['body']}
</review>

Return only JSON: {{"label": "yes" or "no", "reason": "<one short sentence naming the need, or why there is none>"}}"""


def label_review(client, review: dict) -> tuple[dict, dict]:
    message = client.messages.create(
        model=MODEL, max_tokens=4000,
        messages=[{"role": "user", "content": build_prompt(review)}],
        extra_body={"output_config": {"effort": EFFORT}},  # SDK 0.40 predates the named parameter
    )
    text = next(b.text for b in message.content if b.type == "text")
    result = json.loads(_strip_json_fences(text))
    if result.get("label") not in ("yes", "no"):
        raise ValueError(f"{review['id']}: bad label {result.get('label')!r}")
    usage = {"input": message.usage.input_tokens, "output": message.usage.output_tokens}
    return {"label": result["label"], "reason": result.get("reason", "")}, usage


PAGE_FIELDS = ("id", "app", "loop", "stars", "title", "body")


def page_data(reviews: list, labels: dict, dataset: str) -> dict:
    """What the labeling page may show. Stratum, dates and matched words stay out, so
    nothing hints at why (or whether) a review was rejected."""
    return {"dataset": dataset,
            "reviews": [{**{k: r[k] for k in PAGE_FIELDS}, "claude": labels.get(r["id"])} for r in reviews]}


def cost_usd(usages: list[dict]) -> float:
    return round(sum(u["input"] * PRICE_PER_MTOK["input"] + u["output"] * PRICE_PER_MTOK["output"]
                     for u in usages) / 1e6, 4)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--version", default="prefilter_v1")
    parser.add_argument("--page-data", type=Path)
    args = parser.parse_args()
    out = EVALS_DIR / "labels" / f"prefilter_claude_{args.version.removeprefix('prefilter_')}.json"
    if args.page_data:
        reviews = json.loads((EVALS_DIR / "datasets" / args.version / "reviews.json").read_text())["reviews"]
        labels = json.loads(out.read_text())["labels"] if out.exists() else {}
        args.page_data.write_text(json.dumps(page_data(reviews, labels, args.version), ensure_ascii=False))
        print(f"{len(reviews)} reviews → {args.page_data}")
        raise SystemExit(0)
    if out.exists():
        raise SystemExit(f"{out} already exists; delete it first if you really want to re-label (costs money).")
    load_dotenv()
    reviews = json.loads((EVALS_DIR / "datasets" / args.version / "reviews.json").read_text())["reviews"]
    client = create_client(os.environ["ANTHROPIC_API_KEY"])
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda r: label_review(client, r), reviews))
    labels = {r["id"]: lab for r, (lab, _) in zip(reviews, results)}
    usages = [u for _, u in results]
    record = {"model": MODEL, "effort": EFFORT, "dataset": args.version,
              "tokens": {k: sum(u[k] for u in usages) for k in ("input", "output")},
              "cost_usd": cost_usd(usages), "labels": labels}
    out.write_text(json.dumps(record, indent=1, ensure_ascii=False))
    yes = sum(v["label"] == "yes" for v in labels.values())
    print(f"{yes}/{len(labels)} yes, ${record['cost_usd']} → {out}")
