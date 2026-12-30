"""Step B: match findings that describe the same person, across runs and apps.


The analyzer (Step A) reads one app at a time, so one person who shows up in
several apps comes back as several findings. This step reads a loop's new
findings next to what is already grouped and returns a plan of:
  rows:   one person in one app, across runs (never shown on their own; the
          next run is matched against them)
  people: one person across the loop's apps (an Opportunity: a row in the
          Findings table)
It reads findings, never reviews: one small Claude call per loop.

Shapes (plain dicts, so evals can run this without a database):
  finding: id, app_id, app_name, need, description, evidence_quotes, score,
           signals {user, hard_to_fix, workaround, pay_or_switch, intensity,
           counter_evidence}, review_ids
  state:   {"rows": [row], "opportunities": [opportunity]}
  row:     key "r<n>", id (None until saved), app_id, app_name, name, description,
           score, rationale, opportunity_key, manual, last_new_review_at,
           seen_at, finding_ids, review_ids
  opportunity: key "o<n>", id, name, description, score (0-4, 0 = hidden),
           display_score (0-5), rationale, signals, manual, row_keys
"""
import json
import os
import re

from backend.analyzer import (HARD_TO_FIX_DEFINITIONS, HARD_TO_FIX_TESTS, SIGNAL_MEANINGS, _EVIDENCE,
                              _strip_json_fences, response_text)

# Matching is a judgment task, so it runs on Opus (on v2 dev Opus passed
# 4 of 6 checks where Sonnet 4.6 passed 1). MATCHER_MODEL overrides it, e.g. for evals.
MATCHER_MODEL = os.environ.get("MATCHER_MODEL", "claude-opus-5-5")
MATCHER_EFFORT = os.environ.get("MATCHER_EFFORT")  # None = the model's default

_SAVED_PERSON_KEY = re.compile(r"o\d+$")
SIGNAL_KEYS = ["hard_to_fix", "workaround", "pay_or_switch", "intensity", "counter_evidence"]
_SCORE = {"type": "integer", "enum": [0, 1, 2, 3, 4]}

# Structured outputs: the reply must match this schema, so it can't be invalid JSON.
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "finding_ids": {"type": "array", "items": {"type": "integer"}},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "score": _SCORE,
                    "rationale": {"type": "string"},
                },
                "required": ["key", "finding_ids", "name", "description", "score", "rationale"],
                "additionalProperties": False,
            },
        },
        "people": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "opportunity_key": {"type": "string"},
                    "row_keys": {"type": "array", "items": {"type": "string"}},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "hard_to_fix": {
                        "type": "object",
                        "properties": {"test": {"type": "string", "enum": HARD_TO_FIX_TESTS},
                                       "why": {"type": "string"}},
                        "required": ["test", "why"],
                        "additionalProperties": False,
                    },
                    "workaround": _EVIDENCE,
                    "pay_or_switch": _EVIDENCE,
                    "intensity": _EVIDENCE,
                    "counter_evidence": _EVIDENCE,
                    "score": _SCORE,
                    "rationale": {"type": "string"},
                },
                "required": ["opportunity_key", "row_keys", "name", "description", "hard_to_fix", "workaround",
                             "pay_or_switch", "intensity", "counter_evidence", "score", "rationale"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["rows", "people"],
    "additionalProperties": False,
}


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _text(value) -> str:
    """A value as the prompt shows it: JSON, so quotes are escaped and None reads as null."""
    return json.dumps(value, ensure_ascii=False)


def _row_line(row: dict) -> str:
    return (f'{row["key"]} · {row["app_name"]} · {_text(row["name"])} · score {row["score"]} · '
            f'{_count(len(row["review_ids"]), "review")} · in {row["opportunity_key"] or "no person yet"}\n'
            f'  description: {_text(row.get("description"))}')


def _person_line(opp: dict) -> str:
    s = opp.get("signals") or {}
    hard = s.get("hard_to_fix") or {}
    return (f'{opp["key"]} · {_text(opp["name"])} · score {opp["score"]} · rows: {", ".join(opp["row_keys"])}\n'
            f'  description: {_text(opp.get("description"))}\n'
            f'  hard_to_fix: {_text(hard.get("test"))}: {_text(hard.get("why"))}\n'
            f'  workaround: {_text(s.get("workaround"))} | pay_or_switch: {_text(s.get("pay_or_switch"))} | '
            f'intensity: {_text(s.get("intensity"))} | counter_evidence: {_text(s.get("counter_evidence"))}')


def _finding_block(f: dict) -> str:
    s = f.get("signals") or {}
    hard = s.get("hard_to_fix") or {}
    quotes = " | ".join(_text(q) for q in f.get("evidence_quotes") or [])
    return (f'f{f["id"]} · {f["app_name"]} · {_count(len(f["review_ids"]), "review")} · score {_text(f.get("score"))}\n'
            f'user: {_text(s.get("user"))}\n'
            f'need: {f["need"]}\n'
            f'description: {_text(f["description"])}\n'
            f'quotes: {quotes}\n'
            f'hard_to_fix: {_text(hard.get("test"))}: {_text(hard.get("why"))}\n'
            f'workaround: {_text(s.get("workaround"))} | pay_or_switch: {_text(s.get("pay_or_switch"))} | '
            f'intensity: {_text(s.get("intensity"))} | counter_evidence: {_text(s.get("counter_evidence"))}')


def build_matcher_prompt(loop_name: str, category: str, state: dict, findings: list[dict]) -> str:
    rows_text = "\n".join(_row_line(r) for r in state["rows"]) or "(none yet)"
    people_text = "\n".join(_person_line(o) for o in state["opportunities"]) or "(none yet)"
    findings_text = "\n\n".join(_finding_block(f) for f in findings)
    return f"""You are grouping findings from App Store reviews of {category} apps (loop: {loop_name}) by the person behind them.

The reader is a product designer looking for something new to build. He sees two views:
- a table with one row per person per app ("rows"), and
- a list with one row per person across the apps ("people"), showing the people seen in two or more apps; opening one shows its name above one card per app with that app's row.
A "person" here is a need that one new product could serve, together with the people who have it. Two findings describe the same person when one new product would serve both, even if the reviewers are different kinds of users or each app's reviews complain about a different feature. The same user with two needs that call for different products is two people. One product means one core thing it does that these apps don't; a product that would just bundle several unrelated fixes does not count.
Each finding's score and hard_to_fix come from reading one app's reviews: treat them as a first guess and judge them again. Existing rows and people show what earlier runs found.

<existing_rows>
{rows_text}
</existing_rows>

<existing_people>
{people_text}
</existing_people>

<new_findings>
{findings_text}
</new_findings>

Work in two steps.

STEP 1: ROWS. Place every new finding in exactly one row:
- If it is the same person as an existing row of the same app, add it to that row (use the row's key, like "r5").
- Otherwise start a new row keyed "new-f" plus the id of its first finding (for example "new-f12"). New findings of the same app that are the same person share one new row.
- A row never mixes apps.
List every row you add findings to or create, with finding_ids (the numbers after "f", new findings only), and write for it:
- name: a short, plain-language lowercase statement of the unmet need (ideally 4-8 words), suitable for a table row. Say it the way this app's findings put it, so each app's row reads as its own version of the need. Name the user only when it is essential to understand the need; put the full audience in the description. Never name an app's feature, screen or setting.
- description: one or two plain sentences: who they are, what they can't do, and what a product for them would do. Use only what the findings say.
- score and rationale: the opportunity score below, using the evidence of all the row's findings, old and new.

STEP 2: PEOPLE. Group the rows into people across apps. List every person that has a new or updated row, loses a row, or merges with another, with all of its rows, old and new. People you don't list stay exactly as they are. A row a person loses must be in another listed person; use "new" for a person of its own. Every new row must be in a listed person; a person seen in only one app is fine. Keep an existing person's key (like "o3") when it is still the same group; use "new" for a new person. For each listed person write:
- name: a short, plain-language lowercase statement of the need its rows share (ideally 4-8 words), in wording that works across apps. Name the user only when it is essential; never name an app's feature, screen or setting. A person in two or more apps is named above its rows' cards, so say what they have in common in your own words: never repeat a row's name word for word.
- description: one or two plain sentences: who they are, what they can't do, and what a product for them would do, across all its rows. Use only what the findings say.
- the signals, and a score using the evidence of all its rows and what the existing people show.

Signals, for each person:
- hard_to_fix: test is one of:
{HARD_TO_FIX_DEFINITIONS}
  Before choosing a test other than none, ask: could one of these apps' teams ship this in a few releases without losing money? If yes, it is none.
  why: one sentence.
- workaround, pay_or_switch, intensity, counter_evidence: copy a quote from the findings or the existing people if one shows it, else null. {SIGNAL_MEANINGS} Counter_evidence = a finding names a competitor that already solves it, or shows users won't pay.

Opportunity score, for rows and people:
  0 = not an opportunity: what they want is for the app to work, be accurate, or cost less, or it is about moderation or support. A complaint that something costs money is never an opportunity. Distrust of an app's ratings or advice is not about cost. Rows and people scored 0 stay hidden. A row scored 0 is evidence for no one: give it a person of its own.
  1 = feature request: an app could ship it and demand signals are weak.
  2 = weak opportunity: hard to fix but thin evidence, OR strong demand but an app could fix it.
  3 = opportunity: hard to fix (test is not none), AND at least one of workaround / pay_or_switch / intensity, AND two or more reviews.
  4 = strong opportunity: everything in 3, plus one of: at least two different demand signals with their own quotes, or (people only) the same person in two or more apps.
  Then lower the score by 1 (not below 1) if there is counter-evidence. Be strict: most score 1 or 2, and a 3 is rare. When unsure between two scores, pick the lower one.

Return JSON with "rows" and "people"."""


def tidy_people(result: dict, state: dict) -> dict:
    """Fix two slips Claude makes when listing people, where its intent is clear:
    - it cites a row key that doesn't exist (dropped);
    - it lists a row as a person of its own and again inside the group it merged it
      into (the row stays only in the biggest group that lists it, the first on a tie).
    People left with no rows are dropped."""
    known = {r["key"] for r in state["rows"]} | {r["key"] for r in result["rows"]}
    people = [{**p, "row_keys": [k for k in dict.fromkeys(p["row_keys"]) if k in known]} for p in result["people"]]
    home = {}
    for i, planned in enumerate(people):
        for rkey in planned["row_keys"]:
            if rkey not in home or len(planned["row_keys"]) > len(people[home[rkey]]["row_keys"]):
                home[rkey] = i
    tidy = [{**p, "row_keys": [k for k in p["row_keys"] if home[k] == i]} for i, p in enumerate(people)]
    return {**result, "people": [p for p in tidy if p["row_keys"]]}


class LeftOut(ValueError):
    """The plan follows every rule but skips some of the new findings."""

    def __init__(self, missing: list[int], result: dict):
        super().__init__(f"Findings not placed in any row: {missing}")
        self.missing, self.result = missing, result


def validate_match(result: dict, state: dict, findings: list[dict]) -> None:
    """Raise ValueError unless the plan places every new finding exactly once,
    keeps each row to one app, and only uses keys that exist."""
    rows_by_key = {r["key"]: r for r in state["rows"]}
    app_of = {f["id"]: f["app_id"] for f in findings}
    listed, new_keys, placed = set(), set(), set()
    for planned in result["rows"]:
        key = planned["key"]
        if key in listed or not (key in rows_by_key or key.startswith("new-")):
            raise ValueError(f"Unknown or repeated row key {key!r}")
        listed.add(key)
        if key not in rows_by_key:
            new_keys.add(key)
            if not planned["finding_ids"]:
                raise ValueError(f"New row {key} has no findings")
        app = rows_by_key[key]["app_id"] if key in rows_by_key else None
        for fid in planned["finding_ids"]:
            if fid not in app_of:
                raise ValueError(f"Row {key} cites unknown finding {fid}")
            if fid in placed:
                raise ValueError(f"Finding {fid} is in more than one row")
            placed.add(fid)
            app = app or app_of[fid]
            if app_of[fid] != app:
                raise ValueError(f"Row {key} mixes apps")
    known_rows = set(rows_by_key) | new_keys
    opp_keys = {o["key"] for o in state["opportunities"]}
    used_opps, grouped = set(), set()
    for planned in result["people"]:
        okey = planned["opportunity_key"]
        # Only "o<n>" keys mean a saved person; any other key ("new", "new-A") is a new one.
        if okey in opp_keys:
            if okey in used_opps:
                raise ValueError(f"Unknown or repeated person key {okey!r}")
            used_opps.add(okey)
        elif _SAVED_PERSON_KEY.match(okey):
            raise ValueError(f"Unknown or repeated person key {okey!r}")
        for rkey in planned["row_keys"]:
            if rkey not in known_rows:
                raise ValueError(f"Person cites unknown row {rkey!r}")
            if rkey in grouped:
                raise ValueError(f"Row {rkey} is in more than one person")
            grouped.add(rkey)
    # Last, so a plan that only leaves findings out is known to be right otherwise.
    missing = sorted(set(app_of) - placed)
    if missing:
        raise LeftOut(missing, result)


def match_findings(client, loop_name: str, category: str, state: dict, findings: list[dict]) -> dict:
    """Ask Claude for a plan of rows and people, check it, and return it.
    Raises ValueError when the reply is cut off, refused, or breaks a rule."""
    message = client.messages.create(
        model=MATCHER_MODEL,
        # Newer models always think, and thinking counts against max_tokens.
        max_tokens=24000,
        # Sonnet 4.6 was evaluated at temperature 0. Newer models reject temperature.
        **({"temperature": 0} if MATCHER_MODEL == "claude-sonnet-4-6" else {}),
        messages=[{"role": "user", "content": build_matcher_prompt(loop_name, category, state, findings)}],
        # extra_body because anthropic 0.40.0 predates the output_config parameter.
        extra_body={"output_config": {"format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
                                      **({"effort": MATCHER_EFFORT} if MATCHER_EFFORT else {})}},
    )
    if message.stop_reason == "max_tokens":
        raise ValueError(f"Matching {loop_name} was cut off at max_tokens")
    if message.stop_reason == "refusal":
        raise ValueError(f"Matching {loop_name} was refused")
    text = _strip_json_fences(response_text(message))
    try:
        result = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Matching {loop_name} returned invalid JSON: {e}") from e
    result = tidy_people(result, state)
    validate_match(result, state, findings)
    return result


def _cap(score, n_reviews: int):
    """A 3 or 4 needs two or more reviews (rubric), enforced here too."""
    return 2 if isinstance(score, int) and score >= 3 and n_reviews < 2 else score


def _next_number(keys, prefix: str) -> int:
    numbers = [int(k[len(prefix):]) for k in keys if k.startswith(prefix) and k[len(prefix):].isdigit()]
    return max(numbers, default=0) + 1


def apply_match(state: dict, findings: list[dict], result: dict, now: str) -> tuple[dict, list[int]]:
    """Turn a checked plan into the loop's new state. Pure: `state` is not modified.

    Returns (new_state, ids of saved opportunities that no longer exist).
    New rows and opportunities get the next free "r<n>" / "o<n>" key and id None.
    Rules enforced here, not trusted to the model: a 3 or 4 needs two reviews;
    a 4 seen in two or more apps shows as 5; a row the user placed by hand (manual)
    stays with the person they put it in; a row the plan leaves out stays with
    its person, or gets its own; a row scored 0 gets a person of its own
    (unless the user placed it).
    """
    findings_by_id = {f["id"]: f for f in findings}
    rows = {r["key"]: {**r, "finding_ids": list(r["finding_ids"]), "review_ids": list(r["review_ids"])}
            for r in state["rows"]}
    old_opps = {o["key"]: o for o in state["opportunities"]}
    home_of = {r["key"]: r.get("opportunity_key") for r in state["rows"]}

    new_key = {}
    next_row = _next_number(rows, "r")
    for planned in result["rows"]:
        added = [findings_by_id[i] for i in planned["finding_ids"]]
        if planned["key"] in rows:
            target = rows[planned["key"]]
        else:
            key = f"r{next_row}"
            next_row += 1
            new_key[planned["key"]] = key
            target = rows[key] = {"key": key, "id": None, "app_id": added[0]["app_id"],
                                  "app_name": added[0]["app_name"], "opportunity_key": None, "manual": False,
                                  "last_new_review_at": None, "seen_at": None, "finding_ids": [], "review_ids": []}
        before = len(target["review_ids"])
        for f in added:
            target["finding_ids"].append(f["id"])
            target["app_name"] = f["app_name"]  # an app the App Store renamed keeps its newest name
            target["review_ids"] += [rid for rid in f["review_ids"] if rid not in target["review_ids"]]
        if len(target["review_ids"]) > before:
            target["last_new_review_at"] = now
        target.update(name=planned["name"], description=planned["description"], rationale=planned["rationale"],
                      score=_cap(planned["score"], len(target["review_ids"])))

    opps = {}
    next_opp = _next_number(old_opps, "o")

    def new_opportunity(**fields) -> None:
        nonlocal next_opp
        key = f"o{next_opp}"
        next_opp += 1
        opps[key] = {"key": key, "id": None, "manual": False, **fields}

    for planned in result["people"]:
        row_keys = [new_key.get(k, k) for k in planned["row_keys"]]
        if not row_keys:
            continue
        fields = {"name": planned["name"], "description": planned["description"],
                  "rationale": planned["rationale"], "score": planned["score"],
                  "signals": {k: planned[k] for k in SIGNAL_KEYS}, "row_keys": row_keys}
        if planned["opportunity_key"] not in old_opps:
            new_opportunity(**fields)
        else:
            old = old_opps[planned["opportunity_key"]]
            opps[old["key"]] = {"key": old["key"], "id": old.get("id"), "manual": old.get("manual", False),
                                **fields}

    def send_home(key: str) -> bool:
        home = home_of.get(key)
        if home not in old_opps:
            return False
        if home not in opps:
            opps[home] = {**old_opps[home], "row_keys": []}
        opps[home]["row_keys"].append(key)
        return True

    # The user's placements win over the plan.
    for key, target in rows.items():
        home = home_of.get(key)
        if not target.get("manual") or home not in old_opps:
            continue
        current = next((o for o in opps.values() if key in o["row_keys"]), None)
        if current and current["key"] == home:
            continue
        if current:
            current["row_keys"].remove(key)
        send_home(key)

    # Rows the plan left out keep their person, or get their own.
    placed = {k for o in opps.values() for k in o["row_keys"]}
    for key, target in rows.items():
        if key not in placed and not send_home(key):
            new_opportunity(name=target["name"], description=target["description"],
                            rationale=target["rationale"], score=target["score"], signals={}, row_keys=[key])

    # A row scored 0 is evidence for no one: it gets a person of its own, so its
    # reviews and app never lift a visible person. The user's manual placements stay.
    for key, target in rows.items():
        if target.get("score") != 0 or target.get("manual"):
            continue
        current = next((o for o in opps.values() if key in o["row_keys"]), None)
        if current and len(current["row_keys"]) > 1:
            current["row_keys"].remove(key)
            new_opportunity(name=target["name"], description=target["description"],
                            rationale=target["rationale"], score=0, signals={}, row_keys=[key])
    # A person whose rows are all scored 0 is hidden too (unless the user made it).
    for o in opps.values():
        if o["row_keys"] and not o.get("manual") and all(rows[k].get("score") == 0 for k in o["row_keys"]):
            o["score"] = 0

    kept = {k: o for k, o in opps.items() if o["row_keys"]}
    for o in kept.values():
        members = [rows[k] for k in o["row_keys"]]
        counted = [r for r in members if r.get("score") != 0] or members  # hidden rows lift no one
        reviews = {rid for r in counted for rid in r["review_ids"]}
        apps = {r["app_id"] for r in counted}
        o["score"] = _cap(o["score"], len(reviews))
        o["display_score"] = 5 if o["score"] == 4 and len(apps) >= 2 else o["score"]
        for r in members:
            r["opportunity_key"] = o["key"]
    removed = [o["id"] for k, o in old_opps.items() if k not in kept and o.get("id") is not None]
    return {"rows": list(rows.values()), "opportunities": list(kept.values())}, removed
