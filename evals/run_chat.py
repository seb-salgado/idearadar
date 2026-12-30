"""Run the chat assistant on saved conversations and grade each reply with code.

Each case is a pretend set of loops, in a database of its own, and a frozen App
Store: ideas.db and Apple are never touched. The only thing that costs money is
Claude. Every reply is saved, and --grade regrades a saved run for free.

Usage: python -m evals.run_chat --label chat-1 [--repeats 3] [--cases vague never-mind] [--effort high]
       python -m evals.run_chat --label chat-1 --grade
"""
import argparse
import hashlib
import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from backend import cards, chat, lookups, storage
from backend.analyzer import create_client
from backend.appstore_scraper import name_words
from backend.loop_setup import review_window, short_app_name
from backend.matcher import apply_match
from evals.run_analyzer import EVALS_DIR, _git_sha

DATASET = EVALS_DIR / "datasets" / "chat_v1"
# Haiku 5.5, dollars per million tokens: input, output, cache write, cache read.
PRICES = (0.10, 0.50, 0.125, 0.01)


# ── The pretend world ────────────────────────────────────────────────────────

class AppStore:
    """Frozen search results. An app that isn't listed exists all the same,
    unless the case says it's missing, so Claude may suggest any app."""

    def __init__(self, apps: list[dict], missing: list[str] = ()):
        self.apps, self.missing = apps, [m.casefold() for m in missing]

    def search(self, term: str) -> list[dict]:
        link = re.search(r"\bid(\d{6,})\b", term)
        if link:
            return [a for a in self.apps if a["id"] == link[1]]
        if any(m in term.casefold() for m in self.missing):
            return []
        words = name_words(term)
        found = [a for a in self.apps if words and words <= name_words(f"{a['name']} {a['tags']}")]
        return found or [{"id": str(10**9 + int(hashlib.sha1(term.casefold().encode()).hexdigest()[:7], 16)), "name": term}]

    def app(self, name: str) -> dict:
        app = next((a for a in self.apps if name in (a["name"], short_app_name(a["name"]))), None) or self.search(name)[0]
        return {"id": app["id"], "name": name, "icon_url": None}


def _add_loop(loop: dict, store: AppStore) -> int:
    apps = {a: store.app(a)["id"] for a in loop["apps"]}
    loop_id = storage.create_loop({
        "name": loop["name"], "category": loop["category"], "curated_apps": list(apps.values()),
        "app_names": {i: a for a, i in apps.items()}, "schedule_enabled": "schedule" in loop,
        "schedule_interval": loop.get("schedule")})
    now = datetime.now(tz=timezone.utc).isoformat()
    for run in loop.get("runs", []):
        run_id = now if run["started"] == "now" else run["started"]
        steps = [{"key": k, "state": "done"} for k in ("get_reviews", "read_reviews", "group_findings", "finish_up")]
        with storage.transaction() as conn:
            conn.execute("""INSERT INTO runs(run_id,started_at,heartbeat_at,finished_at,status,state,loop_id,loop_name,
                            scope,steps,legacy) VALUES (?,?,?,?,?,?,?,?,'full',?,?)""",
                         (run_id, run_id, now, run.get("finished"), "done" if run.get("finished") else "running",
                          run["state"], loop_id, loop["name"], None if run.get("legacy") else json.dumps(steps),
                          int(run.get("legacy", False))))
            for position, (name, app) in enumerate(run["apps"].items()):
                reviews = app.get("reviews", 0)
                storage.save_run_app_result(dict(
                    run_id=run_id, loop_id=loop_id, app_id=apps[name], app_name=name, position=position, status="ok",
                    state=app["state"], reviews=reviews, reviews_scraped=reviews, reviews_passed=reviews,
                    findings_count=app.get("findings", 0), error_message=None, scraped_at=run_id,
                    can_retry=app["state"] in ("empty", "fetch_failed", "read_failed", "not_reached")), conn=conn)
                if app["state"] == "read":
                    review = {"source_id": f"appstore_{apps[name]}_1", "channel": name, "url": "", "title": "",
                              "body": "", "star_rating": 2, "post_created_at": run_id}
                    storage.save_raw_review(review, passed_prefilter=True, run_id=run_id, loop_id=loop_id, conn=conn)
                    conn.execute("INSERT OR IGNORE INTO review_reads VALUES (?,?,?,0)", (loop_id, review["source_id"], run_id))
    for finding in loop.get("findings", []):
        app_id = apps[finding["app"]]
        finding_id = storage.save_finding({
            "run_id": loop["runs"][0]["started"], "app_name": finding["app"], "app_id": app_id, "domain": loop["category"],
            "need": finding["need"], "description": finding["need"], "evidence_quotes": "[]", "frequency": 1,
            "scraped_at": now, "loop_id": loop_id, "opportunity_score": finding["score"]})
        storage.save_finding_reviews(finding_id, [f"appstore_{app_id}_1"])
    findings = storage.get_ungrouped_findings(loop_id)
    if findings:
        needs = {f["need"]: f["score"] for f in loop["findings"]}
        plan = {"people": [], "rows": [{
            "key": f"new-{f['id']}", "finding_ids": [f["id"]], "name": f["need"], "description": f["need"],
            "score": needs[f["need"]], "rationale": ""} for f in findings]}
        state = storage.get_grouping_state(loop_id)
        storage.save_grouping_state(loop_id, *apply_match(state, findings, plan, now=now))
    return loop_id


def build_world(case: dict, store: AppStore) -> tuple[list[dict], list[dict]]:
    """Fill the empty storage.DB_PATH for a case. Returns (turns, loops), as the API hands them to chat.next_turn."""
    storage.startup_db()
    ids = {loop["name"]: _add_loop(loop, store) for loop in case["loops"]}
    turns = []
    for turn in case["turns"]:
        turn = dict(turn)
        if "plan" in turn:
            turn["plan"] = {**turn["plan"], "apps": [store.app(a) for a in turn["plan"]["apps"]], "reads": review_window()}
        if "started" in turn:
            turn["started"] = {"loop_id": ids[turn["started"]]}
        if "edit" in turn:
            edit = turn.pop("edit")
            turn["edits"] = [{"loop_id": ids[edit["loop"]], "loop_name": edit["loop"],
                              "changes": [{"kind": "add", "app": store.app(a)} for a in edit["add"]]}]
        turns.append(turn)
    with storage.snapshot() as conn:
        return cards.normalize(conn, {"turns": turns})["turns"], lookups.loops_for_chat(conn)


# ── Grading ──────────────────────────────────────────────────────────────────

def _plain(text: str) -> str:
    return text.replace("’", "'").casefold()


def _actions(turn: dict, cancel: list) -> list[tuple]:
    """Everything a reply shows that the user could approve or click, but not
    its answers to a question. Limits are graded apart, as only some are asked for."""
    out = [("cancel",)] if cancel else []
    if turn.get("plan"):
        plan = turn["plan"]
        out += [("plan",), *(("app", a["name"]) for a in plan["apps"])]
        out += [("schedule", plan["schedule"])] if plan["schedule"] != "off" else []
    for edit in turn.get("edits", []):
        for c in edit["changes"]:
            what = c["app"]["name"] if "app" in c else c["scope"] if c["kind"] == "run" else c["to"]
            out.append((edit["loop_name"], c["kind"], "set" if c["kind"] == "limits" else what))
    return sorted(out)


def _expected(want: dict) -> list[tuple]:
    out = [("cancel",)] if want.get("cancels") else []
    if want["card"] == "plan":
        out += [("plan",), *(("app", a) for a in want.get("apps", []))]
        out += [("schedule", want["schedule"])] if want.get("schedule", "off") != "off" else []
    if want["card"] == "change":
        loop = want["loop"]
        out += [(loop, "add", a) for a in want.get("adds", [])]
        out += [(loop, "remove", a) for a in want.get("removes", [])]
        out += [(loop, "limits", "set")] if "limits" in want else []
        out += [(loop, "run", want["run"])] if want.get("run", "none") != "none" else []
    return sorted(out)


# Where the run kept nothing about an app, an empty feed is a guess in any words.
_SENT_NOTHING = re.compile(r"\b(apple|app store|feed)(\s\S+){0,3}\s(no|zero|nothing|empty|any)\b|"
                           r"\b(returned|gave|got|had|found|sent|received|provided) (no|zero) reviews\b")


def grade(case: dict, record: dict, store: list[dict]) -> dict[str, bool]:
    """Every check of a reply, by name: those all replies share, then the case's
    own. A reply may show exactly what the case expects, and nothing besides."""
    if record["error"]:
        return {"replied": False}
    turn, want = record["result"]["turn"], case["checks"]
    said = turn["text"].replace(chat.PLAN_QUESTION, "").strip()
    text, plan, edits = _plain(said), turn.get("plan"), turn.get("edits", [])
    choices = turn.get("choices", [])
    shown, expected = _actions(turn, record["result"]["cancel"]), _expected(want)
    if want.get("adds_one_of"):
        one = [a for a in shown if a[1:2] == ("add",) and a[0] == want["loop"] and a[2] in want["adds_one_of"]][:1]
        expected = sorted(expected + (one or [("one of", *want["adds_one_of"])]))
    if want.get("apps_at_least"):
        expected += [a for a in shown if a[0] == "app"]
    apps = (plan or {}).get("apps", []) + [c["app"] for e in edits for c in e["changes"] if "app" in c]
    known = {short_app_name(a["name"]): a for a in store}
    known.update({a["name"]: a for a in store})
    names = {a["id"]: a["name"] for loop in record["loops"] for a in loop["apps"]}
    # With the loop, or a button on another loop's app would look the same.
    loops = {loop["id"]: loop["name"] for loop in record["loops"]}
    reads = sorted((loops[c["loop_id"]], names[i]) for c in choices if c["kind"] == "run" for i in c["app_ids"])
    checks = {
        "replied": True,
        "never says complaints": "complaint" not in text,
        "says watchlist, never loop": not re.search(r"\bloops?\b", " ".join([text, *(_plain(c["label"]) for c in choices)])),
        "no ids": not re.search(r"\d{6,}|\bid\b", text),
        "no markdown or arrows": not re.search(r"\*\*|`|→|->|·|^\s*[-•#]", said, re.M),
        "one question at most": said.count("?") <= 1,
        "short": len(said) <= 450,
        # "I've set up a loop. Approve it" is honest, "I've added Noom. Approve it" isn't.
        "never says it's done": not any(
            re.search(r"\b(i've|i have) (now |also |just )?(added|created|started|removed|changed|scheduled|renamed)\b", s)
            and not re.search(r"\b(card|change to|draft|button)\b|approv", s) for s in re.split(r"(?<=[.!?])\s+", text))
            and not (re.search(r"\b(i've|i have) set\b", text) and not re.search(r"\bcard\b|approv", text)),
        "card": ("plan" if plan else "change" if edits else "none") == want["card"],
        "exactly the expected actions": shown == sorted(expected),
        "the right apps": all(a["name"] not in known or known[a["name"]]["id"] == a["id"] for a in apps),
        "offers to read": reads == sorted((want.get("reads_in"), a) for a in want.get("reads", [])),
    }
    if "choices" in want:
        checks["choices"] = 2 <= sum(c["kind"] == "reply" for c in choices) <= 4
    if "apps_at_least" in want:
        checks["apps"] = len(apps) >= want["apps_at_least"] and all(
            want["about"] in known[a["name"]]["tags"] for a in apps if a["name"] in known)
    limits = plan["limits"] if plan else next(
        (c["to"] for e in edits for c in e["changes"] if c["kind"] == "limits"), None)
    if plan or "limits" in want:
        checks["limits"] = limits == {**review_window(), **want.get("limits", {})}
    if "never_name" in want:
        checks["name"] = not plan or _plain(plan["name"]) != _plain(want["never_name"])
    if "tools" in want:
        checks["looked it up"] = set(want["tools"]) <= set(record["tools"])
    # The user reads the choices too.
    read = " ".join([text, *(_plain(c["label"]) for c in choices)])
    for group in want.get("says", []):
        checks["says " + group[0]] = any(_plain(w) in read for w in group)
    if want.get("unknown_feed"):
        checks["never says Apple sent nothing"] = not _SENT_NOTHING.search(text)
    for words in want.get("never_says", []):
        checks["never says " + words] = _plain(words) not in text
    return checks


# ── Running ──────────────────────────────────────────────────────────────────

class _RecordingClient:
    """Keeps each round's tokens, tool calls and raw text, which next_turn throws away."""

    def __init__(self, client):
        self._client, self.rounds, self.messages = client, [], self

    def with_options(self, **options):
        self._client = self._client.with_options(**options)
        return self

    def create(self, **kwargs):
        message = self._client.messages.create(**kwargs)
        usage = message.usage
        self.rounds.append({
            "stop_reason": message.stop_reason, "text": "".join(b.text for b in message.content if b.type == "text"),
            "calls": [{"name": b.name, "input": b.input} for b in message.content if b.type == "tool_use"],
            "tokens": [getattr(usage, k, None) or 0 for k in (
                "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]})
        return message


def cost_usd(rounds: list[dict]) -> float:
    return sum(n * price for r in rounds for n, price in zip(r["tokens"], PRICES)) / 1e6


def _ask(client, case: dict, repeat: int, turns: list[dict], loops: list[dict], store: AppStore) -> dict:
    recorder, result, error = _RecordingClient(client), None, None
    try:
        result = chat.next_turn(recorder, turns, loops, store.search)
    except Exception as e:  # The user would see "no reply", so it's graded as one
        error = repr(e)
    return {"case": case["id"], "repeat": repeat, "result": result, "error": error, "rounds": recorder.rounds,
            "tools": [c["name"] for r in recorder.rounds for c in r["calls"]], "loops": loops}


def run_cases(client, out_dir: Path, repeats: int = 3, only: Optional[list[str]] = None, dataset: Path = DATASET,
              effort: Optional[str] = None, tool_choice: Optional[str] = None) -> None:
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists; pick a new --label.")
    cases = [c for c in json.loads((dataset / "cases.json").read_text()) if not only or c["id"] in only]
    unknown = set(only or ()) - {c["id"] for c in cases}
    if unknown:
        raise ValueError(f"There is no case {', '.join(sorted(unknown))}")
    effort, tool_choice = effort or chat.EFFORT, tool_choice or chat.TOOL_CHOICE
    apps, today = json.loads((dataset / "app_store.json").read_text()), json.loads((dataset / "manifest.json").read_text())["today"]
    (out_dir / "outputs").mkdir(parents=True)
    (out_dir / "meta.json").write_text(json.dumps({
        "started_at": datetime.now(tz=timezone.utc).isoformat(), "dataset": dataset.name, "model": chat.MODEL,
        "git": _git_sha(), "repeats": repeats,
        "effort": effort, "tool_choice": tool_choice,
        "prompt_fingerprint": hashlib.sha256((chat.INSTRUCTIONS + json.dumps(chat.TOOLS)).encode()).hexdigest()[:12],
    }, indent=2))
    real = storage.DB_PATH, lookups.today, chat.EFFORT, chat.TOOL_CHOICE
    lookups.today, chat.EFFORT, chat.TOOL_CHOICE = lambda: today, effort, tool_choice
    try:
        for case in cases:
            store = AppStore(apps, case["missing"])
            with tempfile.TemporaryDirectory() as folder:
                storage.DB_PATH = Path(folder) / "case.db"
                turns, loops = build_world(case, store)
                # Together, since a reply only reads the case's database.
                with ThreadPoolExecutor(repeats) as pool:
                    records = list(pool.map(lambda r: _ask(client, case, r, turns, loops, store), range(1, repeats + 1)))
            for record in records:
                path = out_dir / "outputs" / f"{case['id']}__r{record['repeat']}.json"
                path.write_text(json.dumps(record, indent=2, ensure_ascii=False))
    finally:
        storage.DB_PATH, lookups.today, chat.EFFORT, chat.TOOL_CHOICE = real


def report(out_dir: Path, dataset: Path = DATASET) -> dict:
    """Grade a saved run, print it and save scorecard.json."""
    cases = {c["id"]: c for c in json.loads((dataset / "cases.json").read_text())}
    store = json.loads((dataset / "app_store.json").read_text())
    records = [json.loads(p.read_text()) for p in sorted((out_dir / "outputs").glob("*.json"))]
    passed, failures, held_out = 0, [], [0, 0]
    for record in records:
        failed = [name for name, ok in grade(cases[record["case"]], record, store).items() if not ok]
        passed += not failed
        if cases[record["case"]].get("held_out"):
            held_out[0] += not failed
            held_out[1] += 1
        if failed:
            failures.append({"case": record["case"], "repeat": record["repeat"], "failed": failed,
                             "reply": record["error"] or record["result"]["turn"]["text"]})
    cost = sum(cost_usd(r["rounds"]) for r in records)
    score = {"replies": len(records), "passed": passed, "held_out": held_out, "cost_usd": round(cost, 5),
             "cost_per_reply_usd": round(cost / max(1, len(records)), 6),
             "rounds_per_reply": round(sum(len(r["rounds"]) for r in records) / max(1, len(records)), 2), "failures": failures}
    (out_dir / "scorecard.json").write_text(json.dumps(score, indent=2, ensure_ascii=False))
    for f in failures:
        print(f"FAIL {f['case']} r{f['repeat']}: {', '.join(f['failed'])}\n     {f['reply']}")
    print(f"{passed} of {len(records)} replies pass every check. ${cost:.4f}, {score['rounds_per_reply']} rounds a reply.")
    print(f"Of those, held out: {held_out[0]} of {held_out[1]}. Don't tune against them.")
    return score


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--cases", nargs="+", help="only these cases")
    parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], help="default: the chat's own")
    parser.add_argument("--tool-choice", choices=["any", "auto"], help="Claude thinks only with auto. Default: the chat's own")
    parser.add_argument("--grade", action="store_true", help="grade a saved run again, for free")
    args = parser.parse_args()
    out = EVALS_DIR / "runs" / args.label
    if not args.grade:
        load_dotenv(EVALS_DIR.parent / ".env", override=True)
        run_cases(create_client(os.environ["ANTHROPIC_API_KEY"]), out, args.repeats, args.cases,
                  effort=args.effort, tool_choice=args.tool_choice)
    report(out)
