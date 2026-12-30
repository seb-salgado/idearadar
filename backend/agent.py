import sys
import sqlite3
import yaml
import os
import json
import signal
import logging
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone
from dotenv import load_dotenv
from backend import runs, storage
from backend.activity import reviews_naming
from backend.analyzer import create_client, analyze_app_batch, run_meta_analysis
from backend.storage import (
    init_db, migrate_v2, init_findings_db, migrate_findings_v2, save_finding, save_raw_review, get_seen_source_ids,
    mark_reviews_analyzed, get_translations, save_translations,
    init_runs_db, append_run_log, save_run_app_result,
    init_loops_db, migrate_loop_id_columns, get_loop, get_first_loop, update_loop,
    save_finding_reviews, save_filter_theme,
    get_grouping_state, get_ungrouped_findings, save_grouping_state,
    MAX_GROUPING_FAILURES, grouping_failures, set_grouping_failures,
    save_run_fetched, save_run_notes,
)
from backend.appstore_scraper import scrape_appstore, choose_reviews, review_time, lookup_app_name, name_words
from backend.matcher import LeftOut, apply_match, match_findings
from backend.reasons import add_reasons
from backend.countries import DEFAULT, countries_of
from backend.translator import add_english, in_english
from backend.loop_setup import review_window, stars_of

load_dotenv(Path(__file__).parent.parent / ".env", override=True)


def build_run_config(loop: dict, globals_cfg: dict) -> dict:
    """Adapt a loop row into the config-shaped dict that scrape_appstore and
    run_meta_analysis expect. The loop IS the domain, so its category becomes
    active_domain and its curated_apps become the curated list for that domain.
    """
    limits = loop.get("limits") or globals_cfg
    domain = loop.get("category") or "supplements"
    agent_state = dict(loop.get("agent_state", {}))  # copy — never mutate the loop
    # Older loops still carry this; apps are no longer dropped, so the
    # meta-analysis prompt shouldn't see a threshold.
    agent_state.pop("low_signal_drop_threshold", None)
    # Bookkeeping for the dashboard (backend/storage.py), not for the meta-analysis.
    agent_state.pop("grouping_failures", None)
    agent_state.pop("declined_apps", None)
    agent_state["active_domain"] = domain
    agent_state["app_names"] = dict(loop.get("app_names", {}))
    return {
        "appstore": {
            "max_age_days": limits.get("max_age_days", 90),
            "max_reviews_per_app": limits.get("max_reviews_per_app", 50),
            "stars": stars_of(limits),
            **({"countries": countries_of(limits)} if countries_of(limits) != DEFAULT else {}),
            "curated_lists": {domain: list(dict.fromkeys(map(str, loop.get("curated_apps", []))))},
        },
        "agent_state": agent_state,
    }


# Fields of an analyzer finding saved together as findings.opportunity_signals (JSON).
OPPORTUNITY_SIGNAL_KEYS = ["user", "hard_to_fix", "workaround", "pay_or_switch", "intensity", "counter_evidence"]


def source_ids_for(indices, reviews: list[dict]) -> list[str]:
    """Turn the analyzer's [n] review numbers (1-based positions in the batch it
    was sent) into those reviews' source_ids. Keeps the analyzer's order and
    drops numbers that are out of range, repeated, or not integers."""
    ids: list[str] = []
    for i in indices or []:
        if isinstance(i, int) and not isinstance(i, bool) and 1 <= i <= len(reviews):
            source_id = reviews[i - 1].get("source_id")
            if source_id and source_id not in ids:
                ids.append(source_id)
    return ids


def save_analysis(result: dict, reviews: list[dict], *, run_id: str, loop_id: int,
                  app_name: str, app_id: str, domain: str, scraped_at: str,
                  offset: int = 0, conn=None) -> list[dict]:
    """Save one app's analyzer result and return its findings for the meta-analysis.

    Saves each finding, the reviews each finding cites (finding_reviews),
    and every theme the AI filter sorted (filter_themes). `reviews` must be the
    batch exactly as it was sent to the analyzer, since [n] points into it.
    """
    app_findings = []
    for unmet_need in result.get("unmet_needs", [])[:8]:
        finding = {
            "run_id": run_id,
            "app_name": app_name,
            "app_id": app_id,
            "domain": domain,
            "need": unmet_need["need"],
            "description": unmet_need["description"],
            "evidence_quotes": json.dumps(unmet_need.get("evidence_quotes", [])),
            "frequency": unmet_need.get("frequency", 1),
            "scraped_at": scraped_at,
            "opportunity_score": unmet_need.get("opportunity_score"),
            "opportunity_rationale": unmet_need.get("opportunity_rationale"),
            "loop_id": loop_id,
        }
        # Stored for the dashboard and the opportunity judge (evals/judge_agreement.py),
        # but kept out of `finding`, which also feeds the meta-analysis prompt.
        indices = [offset + i for i in unmet_need.get("review_indices", [])
                   if type(i) is int and 1 <= i <= len(reviews)]
        finding_id = save_finding({
            **finding,
            "review_indices": json.dumps(indices),
            "opportunity_signals": json.dumps({k: unmet_need.get(k) for k in OPPORTUNITY_SIGNAL_KEYS}),
        }, conn=conn)
        save_finding_reviews(finding_id, source_ids_for(unmet_need.get("review_indices"), reviews), conn=conn)
        app_findings.append(finding)

    # Themes after findings: findings are the product, themes only feed a chart.
    for theme in result.get("triage", []):
        save_filter_theme({
            "run_id": run_id, "loop_id": loop_id, "app_id": app_id, "app_name": app_name,
            "theme": theme["theme"], "verdict": theme["verdict"],
            "review_source_ids": json.dumps(source_ids_for(theme.get("review_indices"), reviews)),
            "scraped_at": scraped_at,
        }, conn=conn)
    return app_findings


BATCH_SIZE = 100


def translate_app(client, reviews, outcome):
    """Put the app's reviews that aren't in English into English, and keep it."""
    run_id = outcome["run_id"]

    def before_call():
        with runs.writing(run_id, boundary=True) as conn:
            runs.paid(conn, run_id)
            save_run_app_result({**outcome, "state": "reading"}, conn=conn)

    def save(found):
        with runs.writing(run_id) as conn:
            save_translations(found, conn=conn)

    count = add_english(client, reviews, get_translations([r["source_id"] for r in reviews]), save, before_call)
    if count:
        log(run_id, f"{count} reviews of {outcome['app_name']} are in other languages, read in English")


def past_three(config):
    """The ratings for Claude's prompts, only when a loop reads 4–5★ reviews too:
    for the others the prompts say 1–3★, as they always have."""
    stars = config["appstore"].get("stars", (1, 3))
    return {"stars": stars} if stars[1] > 3 else {}


def read_app(client, reviews, outcome, domain, max_age_days, **stars):
    """Make every call before opening the app's single write transaction."""
    batches = []
    translate_app(client, reviews, outcome)
    outcome["newest_review_at"] = review_time(reviews[0]).isoformat()
    for offset in range(0, len(reviews), BATCH_SIZE):
        batch = reviews[offset:offset + BATCH_SIZE]
        outcome["oldest_review_at"] = review_time(batch[-1]).isoformat()
        category = batch[0].get("category", domain)
        with runs.writing(outcome["run_id"], boundary=not offset) as conn:
            runs.paid(conn, outcome["run_id"])
            save_run_app_result({**outcome, "state": "reading"}, conn=conn)
        result = analyze_app_batch(client, outcome["app_name"], category, [in_english(r) for r in batch],
                                   max_age_days=max_age_days, **stars)
        batches.append((offset, batch, result))

    # Retry only the transaction. The paid responses stay in memory.
    for attempt in range(3):
        try:
            return save_batches(batches, reviews, outcome, domain)
        except sqlite3.OperationalError as exc:
            if attempt == 2 or "locked" not in str(exc).lower():
                raise


def save_batches(batches, reviews, outcome, domain):
    findings = []
    with runs.writing(outcome["run_id"]) as conn:
        # A loop sharing these reviews may have been deleted while Claude read them, and their text with it.
        for review in reviews:
            save_raw_review(review, passed_prefilter=True, run_id=outcome["run_id"], loop_id=outcome["loop_id"], conn=conn)
        for offset, batch, result in batches:
            findings.extend(save_analysis(
                result, batch, run_id=outcome["run_id"], loop_id=outcome["loop_id"],
                app_name=outcome["app_name"], app_id=outcome["app_id"], domain=domain,
                scraped_at=outcome["scraped_at"], offset=offset, conn=conn,
            ))
        mark_reviews_analyzed([r["source_id"] for r in reviews], outcome["run_id"], outcome["loop_id"], conn=conn)
        save_run_app_result({**outcome, "status": "ok", "state": "read" if findings else "nothing_found",
                             "reviews_passed": len(reviews), "findings_count": len(findings)}, conn=conn)
    return findings


# The eval grouped a 32-finding loop in one call; a bigger backlog (the first run
# after this ships, or a re-read) goes in batches so one call can't outgrow max_tokens.
MAX_FINDINGS_PER_MATCH = 30


def group_loop_findings(client, loop: dict, run_id=None) -> int:
    """Step B: join the loop's ungrouped findings into rows (one person per app,
    across runs) and people (one person across apps), in batches of
    MAX_FINDINGS_PER_MATCH, saving after each. Returns how many findings it
    grouped. Findings a plan skips are asked about
    once more. Raises if Claude's plan breaks a rule; that batch isn't saved and
    its findings stay ungrouped for the next run to try again.

    Each batch is stamped (last_new_review_at) when its matching call returns,
    not when grouping began: a batch is one slow call, and a row the user opens while
    a later batch runs must not end up with a seen_at newer than the stamp that
    batch then saves."""
    findings = get_ungrouped_findings(loop["id"])
    batches = [findings[i:i + MAX_FINDINGS_PER_MATCH] for i in range(0, len(findings), MAX_FINDINGS_PER_MATCH)]
    asked_again, grouped = False, []
    while batches:
        batch = batches.pop(0)
        state = get_grouping_state(loop["id"])
        if run_id:
            with runs.writing(run_id, boundary=True) as conn:
                runs.paid(conn, run_id)
        try:
            plan = match_findings(client, loop["name"], loop.get("category") or "", state, batch)
        except LeftOut as e:
            # Keep the rest and ask once more about the ones it skipped.
            if asked_again or len(e.missing) == len(batch):
                raise
            asked_again, plan = True, e.result
            batches.append([f for f in batch if f["id"] in e.missing])
            batch = [f for f in batch if f["id"] not in e.missing]
        grouped += [f["id"] for f in batch]
        now = datetime.now(tz=timezone.utc).isoformat()
        new_state, removed = apply_match(state, batch, plan, now=now)
        if not run_id:  # standalone historical re-read script
            save_grouping_state(loop["id"], new_state, removed)
            continue
        with runs.writing(run_id) as conn:
            save_grouping_state(loop["id"], new_state, removed, conn)
            conn.execute("UPDATE runs SET grouped_ids=? WHERE run_id=?",
                         (json.dumps(grouped), run_id))
    return len(findings)


# Statuses where the app was NOT actually analyzed this run, so the run says
# nothing about the app (dedup exhaustion, scraper miss, nothing passed the
# prefilter, transient error).
NO_DATA_STATUSES = {"no_new_reviews", "no_reviews_fetched", "no_reviews_passed_prefilter", "error"}


def update_no_findings_streaks(app_run_summary: list[dict], streaks: dict) -> dict:
    """Count, per app, how many analyzed runs in a row produced no findings.

    Information only: an app is never dropped for it (decided 2026-10-02).
    The analyzer often answers "nothing worth building here"
    on purpose, and cross-app comparison needs a stable set of competitors, so
    apps stay on a loop until the user removes them. Findings end a streak; no-data
    runs (NO_DATA_STATUSES) leave it as it is. Returns a new dict; `streaks` is
    not modified.
    """
    new_streaks = dict(streaks)
    for entry in app_run_summary:
        app_id = entry.get("app_id")
        if not app_id:
            continue
        if entry.get("findings", 0) > 0:
            new_streaks.pop(app_id, None)
            continue
        if entry.get("status") in NO_DATA_STATUSES:
            continue
        current = new_streaks.get(app_id, {})
        count = current.get("count", 0) if isinstance(current, dict) else 0
        new_streaks[app_id] = {"name": entry.get("app_name"), "count": count + 1}
    return new_streaks


def _suggested_app_id(app) -> Optional[str]:
    """An apps_to_try_next entry is {"id", "name"} or a bare id. App Store ids
    are all digits; anything else is None."""
    app_id = str(app.get("id") if isinstance(app, dict) else app).strip()
    return app_id if app_id.isdigit() else None


def blocked_apps(agent_state: dict) -> set[str]:
    """The apps the user said no to: removed from the loop, or declined as a suggestion."""
    return {str(a) for key in ("excluded_apps", "declined_apps") for a in agent_state.get(key, [])}


def next_agent_state(latest_loop: dict, app_run_summary: list[dict], *,
                     observations, apps_to_try_next, last_run: str) -> dict:
    """The loop's agent_state once a run ends.

    Built on `latest_loop`, the loop re-read from the DB at the end of the run,
    so a Remove or Restore the user clicked while the run was going isn't undone.
    Sets only what the run owns: observations, apps_to_try_next, the no-findings streaks (only for apps still listed) and last_run. The app list itself is never
    touched here. `latest_loop` is not modified.

    apps_to_try_next holds {"id", "name"} with string ids, plus "called" and
    "reason" when the run gave them, once each and minus apps already listed,
    removed or declined. One the user hasn't answered stays, in its place; suggested
    again, it takes the new reason. The new ones come after.
    """
    state = dict(latest_loop.get("agent_state", {}))
    listed = {str(a) for a in latest_loop.get("curated_apps", [])}
    skip = listed | blocked_apps(state)
    waiting = state.get("apps_to_try_next") or []
    suggestions: dict[str, dict] = {}
    for i, app in enumerate([*waiting, *(apps_to_try_next or [])]):
        app_id = _suggested_app_id(app)
        if not app_id or app_id in skip:
            continue
        given = app if isinstance(app, dict) else {}
        # Always "id" and "name": the API's add, dismiss and status endpoints
        # read both keys. The first name stays, since it was checked.
        entry = suggestions.setdefault(app_id, {"id": app_id, "name": given.get("name") or app_id})
        if i < len(waiting) or given.get("reason") or "reason" not in entry:
            entry.update({k: str(given[k]).strip() for k in ("called", "reason") if given.get(k)})
    state["observations"] = observations
    state["apps_to_try_next"] = list(suggestions.values())
    # Key name kept from when these streaks dropped apps, so saved loops still load.
    streaks = update_no_findings_streaks(app_run_summary, state.get("consecutive_low_signal", {}))
    state["consecutive_low_signal"] = {k: v for k, v in streaks.items() if str(k) in listed}
    state.pop("low_signal_drop_threshold", None)
    state["last_run"] = last_run
    return state


def verify_suggested_apps(apps: list[dict], lookup=None) -> tuple[list[dict], list[str]]:
    """Check the meta-analysis's suggestions against the App Store before queueing them.

    Claude writes App Store ids from memory and gets them wrong: on 2026-10-02
    eleven listed ids pointed at no app (one at a song), and "Adobe Premiere
    Rush" was really Amazon Prime Video. A suggestion ({"id", "name"}) is kept
    only if the id is an app whose App Store name shares a word with the
    suggested name, and it is kept under the App Store name. A suggestion that
    can't be checked is dropped too; the next run suggests again.
    Returns (kept, one note per dropped suggestion).
    """
    if lookup is None:
        lookup = lookup_app_name
    kept, dropped = [], []
    for app in apps:
        try:
            real_name = lookup(app["id"])
        except Exception:
            logging.getLogger(__name__).exception("Couldn't look up app %s", app["id"])
            dropped.append(f"Didn't queue {app['name']} ({app['id']}): couldn't check it")
            continue
        if real_name is None:
            dropped.append(f"Didn't queue {app['name']} ({app['id']}): no App Store app has that id")
            continue
        suggested = name_words(app["name"])
        if suggested and not suggested & name_words(real_name):
            dropped.append(f"Didn't queue {app['name']} ({app['id']}): that id is {real_name}")
            continue
        kept.append({**app, "name": real_name})
    return kept, dropped


def fetch_apps(config, run_id, loop_id, apps):
    """Finish the first pass before retrying an empty or failed feed."""
    started = datetime.fromisoformat(run_id)
    settings = config["appstore"]
    domain = config["agent_state"]["active_domain"]
    waiting = list(apps)
    selections = {}
    counts = {}
    for attempt in range(2):
        retry = []
        for app in waiting:
            app_id = app["app_id"]
            seen = get_seen_source_ids(app_id, loop_id=loop_id)
            outcome = dict(app, status="fetching", state="fetching")
            with runs.writing(run_id, boundary=True) as conn:
                save_run_app_result(outcome, conn=conn)
            report = {"app_name": app["app_name"], "icon_url": app.get("icon_url")}
            try:
                rows = scrape_appstore({**config, "appstore": {**settings, "curated_lists": {domain: [app_id]}},
                                        "report": report, "check": lambda: runs.check_stop(run_id),
                                        "selection": {"seen": {app_id: seen}, "started_at": started}})
                rows = [r for r in rows if r["source_id"].startswith(f"appstore_{app_id}_")]
            except (runs.Ended, runs.Stopped):
                raise
            except Exception:
                logging.getLogger(__name__).exception("Couldn't get reviews of app %s", app_id)
                rows = []
                report.update(failed=True, feed_end="unknown")
            received = report.pop("received", False) or bool(rows)
            rows = [r for r in rows if 1 <= r["star_rating"] <= max(3, settings["stars"][1])]
            if not received and not attempt:
                retry.append({**app, **report})
                continue
            failed = report.pop("failed", False) or (not received and app.get("failed", False))
            outcome.update(report)
            if received:
                counts[app_id] = len(rows)
                reviews, state, count = choose_reviews(rows, seen, started, settings["max_age_days"],
                                                        settings["max_reviews_per_app"], settings["stars"])
                status = "fetched" if reviews else ("no_new_reviews" if state == "no_new_reviews"
                                                    else "no_reviews_passed_prefilter")
                outcome.update(app_name=(rows and rows[0].get("channel")) or report["app_name"],
                               icon_url=(rows and rows[0].get("icon_url")) or report["icon_url"],
                               partial=failed, reviews=count, reviews_scraped=len(reviews),
                               status=status, state=state or "fetched")
            else:
                reviews = []
                outcome.update(status="no_reviews_fetched", state="fetch_failed" if failed else "empty", can_retry=True)
            selected = {r["source_id"] for r in reviews}
            with runs.writing(run_id) as conn:
                for row in rows:
                    passed = row["source_id"] in selected
                    save_raw_review(row, passed_prefilter=passed, run_id=run_id,
                                    loop_id=loop_id, awaiting_analysis=passed, conn=conn)
                save_run_app_result(outcome, conn=conn)
            selections[app_id] = reviews, outcome
        waiting = retry
    with runs.writing(run_id) as conn:
        save_run_fetched(run_id, counts, conn)
        append_run_log(run_id, f"{sum(counts.values())} raw reviews fetched", conn)
    return selections


def log(run_id, line):
    with runs.writing(run_id) as conn:
        append_run_log(run_id, line, conn)


def read_apps(client, run_id, loop, apps, config):
    domain = config["agent_state"]["active_domain"]
    log(run_id, "Starting scrape...")
    selections = fetch_apps(config, run_id, loop["id"], apps)
    if any(reviews for reviews, _ in selections.values()):
        runs.advance(run_id, "read_reviews")
    findings, summary = [], []
    for app in apps:
        reviews, outcome = selections[app["app_id"]]
        name = outcome["app_name"]
        status = outcome["status"]
        found = []
        if reviews:
            log(run_id, f"Analyzing {name} ({len(reviews)} reviews)...")
            try:
                found = read_app(client, reviews, outcome, domain, loop["limits"]["max_age_days"],
                                 **past_three(config))
                findings.extend(found)
                status = "ok"
            except (runs.Ended, runs.Stopped):
                raise
            except Exception:
                logging.getLogger(__name__).exception("Couldn't read the reviews of %s", name)
                status = "error"
                problem = f"Couldn't read the reviews of {name}."
                with runs.writing(run_id) as conn:
                    append_run_log(run_id, problem, conn)
                    save_run_app_result({**outcome, "status": status, "state": "read_failed",
                                         "can_retry": True, "error_message": problem}, conn=conn)
        summary.append(dict(app_id=app["app_id"], app_name=name, reviews_new=len(reviews),
                            findings=len(found), status=status))
    log(run_id, f"{len(findings)} findings across {len(apps)} apps")
    return findings, summary


def group(client, loop, run_id, regroup):
    failures = grouping_failures(loop)
    if not get_ungrouped_findings(loop["id"]):
        return "skipped"
    if failures >= MAX_GROUPING_FAILURES and not regroup:
        log(run_id, f"Grouping paused: it failed {failures} runs in a row.")
        return "paused"
    try:
        grouped = group_loop_findings(client, loop, run_id)
    except (runs.Ended, runs.Stopped):
        raise
    except Exception:
        logging.getLogger(__name__).exception("Grouping failed in loop %s", loop["id"])
        with runs.writing(run_id) as conn:
            set_grouping_failures(loop["id"], failures + 1, conn)
            append_run_log(run_id, f"Grouping failed ({failures + 1} in a row).", conn)
        return "failed"
    with runs.writing(run_id) as conn:
        if failures:
            set_grouping_failures(loop["id"], 0, conn)
        append_run_log(run_id, f"Grouped {grouped} findings by person", conn)
    return "done"


def plan_next(client, run_id, loop_id, config, findings, summary):
    config_yaml = yaml.safe_dump(config, allow_unicode=True, default_flow_style=False, sort_keys=False)
    with runs.writing(run_id, boundary=True) as conn:
        append_run_log(run_id, "Running meta-analysis...", conn)
        runs.paid(conn, run_id)
    updated = yaml.safe_load(run_meta_analysis(client, config_yaml, findings, summary, **past_three(config))) or {}
    proposed = updated.get("agent_state", {})
    latest = get_loop(loop_id)
    if not latest:
        raise runs.Ended()
    observations = proposed.get("observations", latest["agent_state"].get("observations"))
    args = dict(observations=observations, last_run=runs.now_utc().isoformat())
    # It copies back the reasons of the ones waiting, maybe reworded. Only reviews give a reason.
    picked = [{k: v for k, v in a.items() if k != "reason"} if isinstance(a, dict) else a
              for a in proposed.get("apps_to_try_next") or []]
    candidate = next_agent_state(latest, summary, apps_to_try_next=picked, **args)
    # The ones already waiting were checked when they were first suggested.
    waiting = {_suggested_app_id(a) for a in latest["agent_state"].get("apps_to_try_next") or []}
    again = [a for a in candidate["apps_to_try_next"] if a["id"] in waiting]
    verified, dropped = verify_suggested_apps([a for a in candidate["apps_to_try_next"] if a["id"] not in waiting])
    # Claude also makes up who named an app: on 2026-12-30 it said a YNAB review
    # named Simplifi, and none did. So a new one needs a review that names it.
    named = [a for a in verified if reviews_naming(latest, a)]
    dropped += [f"Didn't queue {a['name']} ({a['id']}): no review names it" for a in verified if a not in named]
    suggested = add_reasons(client, again + named, lambda app: reviews_naming(latest, app),
                            before_call=lambda: runs.check_stop(run_id))
    with runs.writing(run_id) as conn:
        state = next_agent_state(get_loop(loop_id, conn), summary, apps_to_try_next=suggested, **args)
        update_loop(loop_id, conn, agent_state=state)
        save_run_notes(run_id, proposed.get("observations"), conn)
        for note in dropped:
            append_run_log(run_id, note, conn)
        append_run_log(run_id, "Meta-analysis complete", conn)


def work(run_id):
    """Claim only a committed starting run. Never re-open a completed one."""
    pid, began, awake = runs.worker_fields(os.getpid())
    with storage.transaction() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not row or row["state"] not in runs.LIVE:
            return
        if row["state"] == "stopping" and not row["worker_started_at"]:
            runs.finish(conn, run_id)
            return
        if row["state"] != "starting":
            return
        now = runs.now_utc()
        conn.execute("""UPDATE runs SET worker_started_at=?,heartbeat_at=?,worker_pid=?,worker_began=?,heartbeat_awake=?
                        WHERE run_id=?""", (now.isoformat(), now.isoformat(), pid, began, awake, run_id))
        regroup, retry = row["scope"] == "regroup", bool(row["retry_of"])
        first = "group_findings" if regroup else "get_reviews"
        steps = json.loads(row["steps"])
        next(st for st in steps if st["key"] == first)["state"] = "now"
        conn.execute("UPDATE runs SET state='running',step=?,steps=? WHERE run_id=?",
                     (first, json.dumps(steps), run_id))
        apps = runs.app_rows(conn, run_id)
        loop = get_loop(row["loop_id"], conn)
        loop.update(name=row["loop_name"], category=row["run_category"], limits=json.loads(row["limits"]),
                    curated_apps=[a["app_id"] for a in apps], app_names={a["app_id"]: a["app_name"] for a in apps})

    grouping = None
    with runs.heartbeat(run_id):
        try:
            client = create_client(api_key=os.environ["ANTHROPIC_API_KEY"])
            config = build_run_config(loop, loop["limits"])
            findings, summary = [], []
            if not regroup:
                findings, summary = read_apps(client, run_id, loop, apps, config)
                # A retry was offered instead of sorting, so it sorts whatever it reads.
                if (all(a["status"] in ("error", "no_reviews_fetched") for a in summary)
                        and not (retry and get_ungrouped_findings(loop["id"]))):
                    with storage.transaction() as conn:
                        runs.finish(conn, run_id)
                    return
                attempted = [a for a in summary if a["reviews_new"]]
                previous = "failed" if attempted and all(a["status"] == "error" for a in attempted) else "done"
                runs.advance(run_id, "group_findings", previous)
            grouping = group(client, loop, run_id, regroup or retry)
            previous = {"done": "done", "failed": "failed"}.get(grouping, "skipped")
            runs.advance(run_id, "finish_up", previous)
            if any(a["status"] == "ok" for a in summary):
                try:
                    plan_next(client, run_id, loop["id"], config, findings, summary)
                except (runs.Ended, runs.Stopped):
                    raise
                except Exception:
                    logging.getLogger(__name__).exception("Planning failed in run %s", run_id)
                    with runs.writing(run_id) as conn:
                        runs.finish(conn, run_id, grouping=grouping, code="planning_failed",
                                    message="I couldn't plan the next run.")
                    return
        except runs.Ended:
            return
        except runs.Stopped:
            pass
        except BaseException as exc:
            # Raised again below, so the server log has what really went wrong.
            with storage.transaction() as conn:
                if isinstance(exc, Exception):
                    runs.finish(conn, run_id, grouping=grouping, code="worker_error",
                                message="Something went wrong during the run.")
                else:    # Ctrl-C in the server's terminal reaches the worker too.
                    runs.interrupt(conn, run_id, grouping)
            raise
        with storage.transaction() as conn:
            runs.finish(conn, run_id, grouping=grouping)


def run(loop_id: int = None, config_path: str = "config.yaml"):
    """Synchronous CLI entry point uses the same reservation as the API."""
    storage.startup_db(storage.DB_PATH)
    runs.interrupt_stale()
    with storage.transaction() as conn:
        if loop_id is None:
            first = get_first_loop(conn)
            if not first:
                raise RuntimeError("No loop to run.")
            loop_id = first["id"]
        run_id = runs.reserve(conn, loop_id, defaults=review_window(config_path))
    work(run_id)


def main(argv):
    # Told to quit, like Ctrl-C: leave through work's own ending, which keeps what was read.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    # Set too: a process started in the background ignores Ctrl-C otherwise.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    if len(argv) == 3 and argv[1] == "--run-id":
        work(argv[2])
    else:
        run(int(argv[1]) if len(argv) > 1 else None)


if __name__ == "__main__":
    main(sys.argv)
