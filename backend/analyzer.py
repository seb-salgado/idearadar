import anthropic
import json
import os
from typing import Optional

# Both can be overridden from the environment, so an eval can try another
# model or effort level without a code change.
MODEL = os.environ.get("ANALYZER_MODEL", "claude-sonnet-4-6")
# How hard the model thinks before answering: low, medium or high. None sends
# no effort, so the model uses its own default.
EFFORT = os.environ.get("ANALYZER_EFFORT") or None

# Why a theme was rejected: the opportunity rubric's gate
# (backend/prompts/opportunity_rubric.md, Step 1), plus "keep" for themes that pass.
TRIAGE_VERDICTS = ["keep", "bug", "pricing", "moderation_or_support", "too_vague", "already_common"]
HARD_TO_FIX_TESTS = ["business_model", "data_ops", "cross_app", "different_user", "none"]
# Shared with Step B (backend/matcher.py) so both steps judge the same way.
HARD_TO_FIX_DEFINITIONS = """  - business_model: fixing it would hurt how the incumbent makes money.
  - data_ops: it needs data or an operation the incumbent doesn't have and can't easily get (lab testing, human experts, hardware, supply-chain data). Adding foods to a database, better search, or new conditions to a list is not data_ops.
  - cross_app: it needs data from competing apps or platforms the incumbent won't integrate with.
  - different_user: it is a whole product for a user the incumbent isn't built for, whose needs clash with the app's core design. Extra profiles, filters, toggles or a gentler tone for current users is not different_user. Being a distinct kind of user is not enough on its own: what they need must clash with the app's core design.
  - none: a missing feature, setting, integration, database gap or UX fix the incumbent could add. Most findings are "none"; say so honestly."""
SIGNAL_MEANINGS = """Workaround = the user does extra work to get around the gap (spreadsheets, a second app, googling every item). Pay_or_switch = willing to pay, already switched, or looking for an alternative; wanting it free or cheaper does NOT count. Intensity = daily use, health or safety risk, "useless without this", strong emotion; a mild "would be nice" does NOT count."""

_EVIDENCE = {"anyOf": [{"type": "string"}, {"type": "null"}]}

# Structured outputs: the API forces the reply to match this JSON schema, so it
# can't come back as invalid JSON. Field order matters: the model writes the
# triage and the signals before it commits to a score.
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "app": {"type": "string"},
        "triage": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string"},
                    "review_indices": {"type": "array", "items": {"type": "integer"}},
                    "verdict": {"type": "string", "enum": TRIAGE_VERDICTS},
                },
                "required": ["theme", "review_indices", "verdict"],
                "additionalProperties": False,
            },
        },
        "unmet_needs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "user": {"type": "string"},
                    "need": {"type": "string"},
                    "description": {"type": "string"},
                    "evidence_quotes": {"type": "array", "items": {"type": "string"}},
                    "review_indices": {"type": "array", "items": {"type": "integer"}},
                    "hard_to_fix": {
                        "type": "object",
                        "properties": {
                            "test": {"type": "string", "enum": HARD_TO_FIX_TESTS},
                            "why": {"type": "string"},
                        },
                        "required": ["test", "why"],
                        "additionalProperties": False,
                    },
                    "workaround": _EVIDENCE,
                    "pay_or_switch": _EVIDENCE,
                    "intensity": _EVIDENCE,
                    "counter_evidence": _EVIDENCE,
                    "opportunity_score": {"type": "integer", "enum": [1, 2, 3, 4]},
                    "opportunity_rationale": {"type": "string"},
                },
                "required": ["user", "need", "description", "evidence_quotes", "review_indices", "hard_to_fix",
                             "workaround", "pay_or_switch", "intensity", "counter_evidence",
                             "opportunity_score", "opportunity_rationale"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["app", "triage", "unmet_needs"],
    "additionalProperties": False,
}


def create_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key)


def _output_config(**config) -> dict:
    if EFFORT:
        config["effort"] = EFFORT
    return config


def _sampling() -> dict:
    # Sonnet 4.6 was evaluated at temperature 0. Newer models reject temperature.
    return {"temperature": 0} if MODEL == "claude-sonnet-4-6" else {}


def response_text(message) -> str:
    """The reply's text. Newer models think first, so the first block can be a
    thinking block; the answer is in the text block."""
    return next(b.text for b in message.content if b.type == "text")


def _strip_json_fences(text: str) -> str:
    return text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()


def build_analyzer_prompt(app_name: str, category: str, reviews: list[dict], max_age_days: Optional[int] = 90,
                          stars: tuple = (1, 3)) -> str:
    reviews_text = "\n\n".join([
        f"[{i + 1}] Stars: {r.get('star_rating', '?')}/5\n"
        f"Title: {r.get('title', '')}\n"
        f"{r['body']}"
        for i, r in enumerate(reviews)
    ])
    period = "from any date" if max_age_days is None else f"from the last {max_age_days} days"
    recent = "" if max_age_days is None else "recent "
    # Reviews arrive in English (backend/translator.py); this is only for when that failed.
    language = "" if not any(r.get("untranslated") for r in reviews) else (
        "\n\nSome of these reviews may not be in English. Judge them the same way and write everything in English, except "
        "evidence_quotes, which stay word for word in the review's own language.")
    # Only a loop that reads 4–5★ reviews gets other words: the evals so far cover
    # the 1–3★ ones, which a loop reading fewer of them (1–2★, say) has always had.
    low, high = stars if stars[1] > 3 else (1, 3)
    praise = "" if high <= 3 else (
        "\n\nSome of these reviews are 4-5 stars. Praise is not a problem, so it is never a theme. Use such a review only "
        "for what the person says they still can't do, or have to work around, although they like the app.")
    return f"""You are reading App Store reviews of {app_name} ({category}) to find opportunities for a NEW product.

The reader is a product designer deciding what to build. A finding is useful to him only if a new product could win it. If {app_name}'s own developers could fix it in their next few releases, it is a feature request for them, not an opportunity for him.

<reviews>
{len(reviews)} {recent}reviews ({low if low == high else f"{low}-{high}"} stars, {period}):

{reviews_text}
</reviews>{language}{praise}

Work in two steps.

STEP 1: TRIAGE. Group the reviews into themes (a review can be in more than one theme; one that describes two separate problems belongs in two). Group by what went wrong for the person, not by the words they use or how angry they are.

Then ask one question of each theme: if {app_name} worked exactly as designed, with the usual features of its category, at a price they accept and with support that answers, would these people still have the problem?
- No: reject it. Its own team can settle it. This holds however the complaint is worded: "I need it to be reliable" is still a bug.
- Yes: keep it. The cause is something a working app doesn't change. Usually one of these: a person, place or service outside the app lets them down; the app imposes a step or a choice they can't skip or undo, and it gets in the way of what they came for; the app is built for someone else, and the review shows who they are; or the approach itself doesn't get them to their goal.
Judge the cause, not where the story ends. A review that also mentions a refund, a cancelled plan or unhelpful support is still a keep if what went wrong first passes the question. If the only problem is the money or the support, reject it.

When you reject a theme, say which it mainly is:
- bug: something the app already does, but badly. Crashes, won't load, logs out, loses data, doesn't sync, slow, settings revert or can't be saved, alerts or notifications don't arrive, a feature that works in one case but not another, and wrong output (bad AI estimates or generations, wrong scans or ratings, wrong forecasts, radar missing data, wrong calorie burn). Making it "work properly" or "be accurate" is the incumbent's job, even when phrased as a wish and even when the stakes are high (safety, health).
- pricing: too expensive, subscriptions, paywalls, free tier, billing, cancelling, refunds, ads. Always reject it: a complaint that something costs money is never an opportunity, whatever the reason. Distrust of the app's ratings or advice is not pricing, even when users suspect money is behind it.
- moderation_or_support: community or content moderation, bans, age limits, customer support, policies.
- too_vague: you can't say in one sentence what a product would do ("confusing", "worse since the update"). A review about how the app makes someone feel is not vague when you can say who they are and what they need, and neither is a short or angry review that says plainly what they want instead.
- already_common: a basic feature that apps in this category normally have; the user just wants this app to have it too (manual entry, favourites, dark mode, a standard integration).
Who is asking never rescues a bug or pricing theme: if what they want is for the app to work, be accurate, or cost less, it is a bug or pricing, whoever they are.
Otherwise the verdict is "keep".

STEP 2: FINDINGS. Write one finding per kept theme (merge kept themes that are the same need). The unit is an unmet need; then judge it as an opportunity.

For each finding:
- user: who this is for. Look past the surface request to the person behind it and why this app fails them. If the reviews show a distinct kind of user the app isn't built for (for example, people who want to lose weight but feel judged by weight tracking, coaches managing several athletes, caregivers managing someone else's routine), name that user. Otherwise say plainly who the current users are. Never invent a user group the reviews don't show.
- need: a short, plain-language lowercase statement of the unmet need (ideally 4-8 words), suitable for a table row. Name the user only when it is essential to understand the need; the separate user field carries the full audience. Use wording that works across apps. Never name this app's feature, screen or setting.
- description: one or two plain sentences: who the user is, what they can't do today, and what a product for them would do. Describe; don't argue for a score. Say only what the cited reviews say: don't turn one reviewer into a group, and don't add conditions, goals or competitors they didn't mention.
- evidence_quotes: 1-3 short quotes (max 20 words each), copied word for word from the cited reviews. Don't fix typos or paraphrase. Use "..." only to skip words inside one review.
- review_indices: the bracketed [n] numbers of every review that describes this need. List them; do not estimate a count.
- hard_to_fix: why the incumbent can't just ship this. test is one of:
{HARD_TO_FIX_DEFINITIONS}
  Before choosing a test other than none, ask: could this app's team ship it in a few releases without losing money? If yes, the test is none.
  why: one sentence, pointing at what in the reviews shows it.
- workaround, pay_or_switch, intensity: for each, a quote with its [n] if a review shows it, else null. {SIGNAL_MEANINGS} No evidence means null; don't infer.
- counter_evidence: a quote if a review names a competitor that already solves it, or shows users won't pay; else null.
- opportunity_score:
  1 = feature request: the incumbent could ship it and demand signals are weak.
  2 = weak opportunity: hard to fix but thin evidence (one review, no demand signal), OR strong demand (two or more of workaround / pay_or_switch / intensity, several reviews) but the incumbent could fix it.
  3 = opportunity: hard to fix (test is not "none"), AND at least one of workaround / pay_or_switch / intensity, AND two or more reviews.
  4 = strong opportunity: everything in 3, plus at least two different demand signals with their own quotes.
  Then lower the score by 1 (not below 1) if there is counter-evidence. When unsure between two scores, pick the lower one.
- opportunity_rationale: one sentence naming the signal that decided the score. Never state user counts or market sizes.

Be strict: most findings score 1 or 2, and a 3 is rare. A single review is enough for a finding when it shows who the person is and why this app fails them; score it 1 or 2. Skip a plain feature ask from one review (favourites, dark mode); it's for the developer, not for this reader.

Return at most 8 findings, highest opportunity_score first. Don't pad: only kept themes become findings. If every theme was rejected, return an empty unmet_needs list; that is a valid answer, not a failure.

Return JSON with "app": "{app_name}", "triage", and "unmet_needs"."""


def analyze_app_batch(client: anthropic.Anthropic, app_name: str, category: str,
                      reviews: list[dict], max_age_days: Optional[int] = 90,
                      stars: tuple = (1, 3)) -> dict:
    """Analyze a batch of reviews for one app. Returns structured findings.

    Each finding in unmet_needs has an opportunity_score (1-4, see
    backend/prompts/opportunity_rubric.md). Themes that fail the rubric's gate
    (bugs, pricing, moderation...) are listed in triage with the reason and get
    no finding. So an empty unmet_needs with a triage list means "nothing worth
    building here", which is different from an error (errors raise). Findings
    whose reviews belong to no kept theme are dropped.
    """
    prompt = build_analyzer_prompt(app_name, category, reviews, max_age_days, stars)
    message = client.messages.create(
        model=MODEL,
        max_tokens=16000,
        **_sampling(),
        messages=[{"role": "user", "content": prompt}],
        # extra_body because anthropic 0.40.0 predates the output_config parameter.
        extra_body={"output_config": _output_config(format={"type": "json_schema", "schema": OUTPUT_SCHEMA})},
    )
    # Raise instead of returning no findings: an empty result would look like a
    # deliberate "nothing worth building here" run and extend the app's streak.
    if message.stop_reason == "max_tokens":
        raise ValueError(f"Analysis of {app_name} was cut off at max_tokens")
    if message.stop_reason == "refusal":
        raise ValueError(f"Analysis of {app_name} was refused")
    text = _strip_json_fences(response_text(message))
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Analysis of {app_name} returned invalid JSON: {e}. Raw output: {text[:300]}") from e

    # Reviews that sit in a theme triage kept. None means no triage to enforce
    # (older replies and some tests have none), so every finding stays.
    triage = parsed.get("triage")
    kept = None
    if isinstance(triage, list) and triage:
        kept = {i for theme in triage if isinstance(theme, dict) and theme.get("verdict") == "keep"
                for i in (theme.get("review_indices") or []) if isinstance(i, int)}

    needs = []
    for need in parsed.get("unmet_needs", []):
        indices = need.get("review_indices", [])
        valid = {i for i in indices if isinstance(i, int) and 1 <= i <= len(reviews)}
        # The prompt says only kept themes become findings; enforced here
        # because evals showed findings written from themes triage rejected.
        if kept is not None and not (valid & kept):
            continue
        need["frequency"] = len(valid) or 1
        score = need.get("opportunity_score")
        # A 3 or 4 needs two or more reviews (rubric), enforced here rather than
        # trusted. One-review findings stay (spec 2026-10-03): alone they're
        # weak, but Step B (backend/matcher.py) can join them to the same person
        # in other apps.
        if isinstance(score, int) and score >= 3 and len(valid) < 2:
            need["opportunity_score"] = 2
        needs.append(need)
    parsed["unmet_needs"] = sorted(needs, key=lambda n: -(n.get("opportunity_score") or 0))
    return parsed


def run_meta_analysis(client: anthropic.Anthropic, config_yaml: str,
                      findings: list[dict], app_results: Optional[list[dict]] = None,
                      stars: tuple = (1, 3)) -> str:
    """Read this run's findings and return an updated config.yaml string."""
    findings_text = json.dumps(findings, indent=2)
    domain = _extract_domain(config_yaml)

    if app_results:
        rows = "\n".join(
            f"  - {r['app_name']} (id={r['app_id']}): "
            f"{r['reviews_new']} new reviews, {r['findings']} findings — {r['status']}"
            for r in app_results
        )
        app_results_section = f"\nPer-app scrape results this run:\n{rows}\n"
        # As in the analyzer's prompt, only 4–5★ changes the words.
        low, high = stars if stars[1] > 3 else (1, 3)
        read = f"{low}★" if low == high else f"{low}–{high}★"
        rest = "the feed may hold only 4–5★ reviews" if high <= 3 else "the feed may hold only other ratings"
        app_results_note = (
            "Status key: 'ok' = had new reviews and was analyzed; "
            "'no_new_reviews' = reviews exist in App Store but all were already seen in prior runs (deduplication filtered them); "
            f"'no_reviews_fetched' = the scraper returned no {read} reviews for this app (it reads {read} only, so {rest}, or none at all); "
            f"'no_reviews_passed_prefilter' = {read} reviews were fetched, but none passed the prefilter "
            "(each was older than max_age_days, under 20 words, or mentioned a crash, bug, glitch or ads); "
            "'error' = analysis failed."
        )
    else:
        app_results_section = ""
        app_results_note = ""

    prompt = f"""You are the IdeaRadar agent. You just completed a scraping and analysis run.

Current config.yaml:
{config_yaml}
{app_results_section}
Findings from this run (unmet needs found per app):
{findings_text}

{app_results_note}

IMPORTANT: Do NOT modify agent_state.consecutive_low_signal, appstore.curated_lists or appstore.max_age_days — the system manages them. Leave them exactly as they are in the current config. consecutive_low_signal only counts each app's recent runs in a row with no findings, for information: apps are never dropped for it, and no findings is a normal result.

Based on what you observed:
1. What new apps in the {domain} space might be worth trying next run? Only suggest if you saw clear evidence (e.g., users comparing to another app by name). Replace apps_to_try_next with your new list (at most 3, can be empty). Apps already in it are waiting for the user's answer and are kept for you, so don't repeat them. Format each entry as a YAML mapping with "id" (App Store ID string), "name" (human-readable app name) and "called" (the app's name the way reviewers write it, e.g. "Proton Mail").
2. Never suggest apps whose IDs appear in agent_state.excluded_apps — those have been manually removed by the user.

Output a complete updated config.yaml. Write your analysis in agent_state.observations — describe what each app produced this run, any patterns you notice, and what you expect will happen next based on the per-app results above.
Be honest about what you don't know. Keep the YAML structure and comments intact.
Return only the raw YAML content — no markdown fences, no explanation."""

    message = client.messages.create(
        model=MODEL,
        # Room for thinking as well as the YAML: thinking counts toward max_tokens.
        max_tokens=16000,
        messages=[{"role": "user", "content": prompt}],
        extra_body={"output_config": {"effort": EFFORT}} if EFFORT else None,
    )
    return response_text(message).strip()


def _extract_domain(config_yaml: str) -> str:
    for line in config_yaml.splitlines():
        if "active_domain:" in line:
            return line.split("active_domain:")[-1].strip().strip('"\'')
    return "surfing"
