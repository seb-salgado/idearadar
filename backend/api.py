import os
import logging
import threading
import yaml
from pathlib import Path
from uuid import uuid4
from dotenv import load_dotenv
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from fastapi import Response, BackgroundTasks, FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from backend import cards, lookups, runs, storage
from backend.storage import (
    startup_db,
    get_ideas, get_idea_by_id,
    bookmark_idea, update_notes, get_themes,
    get_findings,
    get_runs, get_current_run,
    get_stats, get_apps_db_info, get_read_review_counts, get_loop, create_loop, update_loop,
    get_first_loop,
    finding_exists, set_finding_rating, clear_finding_rating, validate_rating,
    get_people, mark_people_seen as mark_seen,
    set_level_rating, set_level_rating_note, clear_level_rating,
    get_grouping_status, set_grouping_failures, MAX_GROUPING_FAILURES,
    get_chart_data, search, get_people_brief,
    MAX_APPS_PER_LOOP, add_loop_change, delete_loop_change, get_loop_changes,
    add_loop_event, create_chat, delete_chat, get_chat, get_chats, save_chat,
    get_findings_by_run, get_run_since,
)
from backend.activity import get_activity, get_suggested_apps
from backend.loop_setup import LoopError, review_window, validate_limits
from backend.loop_start import start_loop
from backend.appstore_scraper import search_apps
from backend.loop_apps import act, place_of, put
from backend.scheduler import INTERVAL_WEEKS, STUCK_RUN_AFTER, keep_limits, schedule_of, start
from backend.analyzer import create_client
from backend.chat import next_turn, on_step

app = FastAPI()


@app.exception_handler(LoopError)
@app.exception_handler(runs.Refused)
async def loop_error(request, exc):
    if isinstance(exc, LoopError):
        exc = runs.Refused(str(exc))
    return JSONResponse(status_code=exc.status, content={"detail": exc.detail})


@app.on_event("startup")
def startup():
    startup_db()
    with storage.transaction() as conn:
        for chat in get_chats(conn):
            pending = [t for t in chat["turns"] if t.get("status") == "pending"]
            for turn in pending:
                turn.update(kind="error", status="failed", text=NO_REPLY,
                            error=dict(code="reply_interrupted", message=NO_REPLY))
            if pending:
                save_chat(chat, db_path=conn)
        for loop in storage.get_loops(conn):
            limits = keep_limits(loop, {})
            if limits:
                update_loop(loop["id"], conn, **limits)
        cards.save_old(conn)
    runs.interrupt_stale()
    start()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin
        for port in range(3000, 3004)
        for origin in (f"http://localhost:{port}", f"http://127.0.0.1:{port}")
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Loop helpers
# ---------------------------------------------------------------------------

def _resolve_loop_id(loop_id: Optional[int]) -> Optional[int]:
    """Use the given loop, or fall back to the oldest one."""
    loop = _resolve_loop(loop_id)
    return loop["id"] if loop else None


def _resolve_loop(loop_id: Optional[int], conn=None) -> Optional[dict]:
    if loop_id is None:
        return get_first_loop(conn)
    with storage.connection(conn) as db:
        return runs.require_loop(db, loop_id)


def _agent_state_response(loop: Optional[dict]) -> dict:
    state = loop.get("agent_state", {}) if loop else {}
    raw_low_signal = state.get("consecutive_low_signal", {})
    weak_signal_apps = [
        {"id": app_id, "name": entry["name"], "count": entry["count"]}
        for app_id, entry in raw_low_signal.items()
        if isinstance(entry, dict) and entry.get("count", 0) >= 1
    ]
    return {
        "loop_id": loop["id"] if loop else None,
        "loop_name": loop["name"] if loop else None,
        "last_run": state.get("last_run"),
        "active_domain": loop.get("category") if loop else None,
        "observations": state.get("observations"),
        "apps_to_try_next": state.get("apps_to_try_next", []),
        "excluded_apps": state.get("excluded_apps", []),
        "weak_signal_apps": weak_signal_apps,
    }


# ---------------------------------------------------------------------------
# Loops CRUD
# ---------------------------------------------------------------------------

class SetupMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    plan: Optional[dict] = None


class LoopSetup(BaseModel):
    """How a loop was set up before chats were saved (2026-12-22), kept on the
    loop so its Activity tab can show it."""
    request: str
    messages: list[SetupMessage]
    plan: dict


class CreateLoopPayload(BaseModel):
    name: str
    category: str
    curated_apps: list[str] = []
    app_names: dict[str, str] = {}
    limits: Optional[object] = None  # storage returns invalid_limits for malformed values
    setup: Optional[LoopSetup] = None


class NewLoopApp(BaseModel):
    id: str
    name: str
    icon_url: Optional[str] = None


class StartLoopPayload(BaseModel):
    name: str
    category: str
    apps: list[NewLoopApp]
    limits: Any = None       # Checked by validate_limits.
    schedule: str
    price_usd: Any = None    # Checked by runs.shown_price.


class UpdateLoopPayload(BaseModel):
    price_usd: Any = None    # Needed to turn a schedule on.
    name: Optional[str] = None
    category: Optional[str] = None
    schedule_enabled: Optional[bool] = None
    schedule_interval: Optional[str] = None
    curated_apps: Optional[list[str]] = None
    app_names: Optional[dict[str, str]] = None
    limits: Optional[object] = None  # storage returns invalid_limits for malformed values


def _loop_response(loop_id: int) -> dict:
    runs.interrupt_stale()
    with storage.snapshot() as conn:
        return lookups.loop_responses([runs.require_loop(conn, loop_id)], conn)[0]


@app.get("/api/loops")
def list_loops():
    """Each loop, with when it next runs by itself (null while its schedule is off)."""
    runs.interrupt_stale()
    with storage.snapshot() as conn:
        return lookups.listed_loops(conn)


@app.post("/api/loops")
def create_loop_endpoint(payload: CreateLoopPayload):
    agent_state = {"apps_to_try_next": [], "excluded_apps": [],
                   "consecutive_low_signal": {}}
    icons = {}
    if payload.setup is not None:
        icons = {a["id"]: a["icon_url"] for a in payload.setup.plan.get("apps", [])
                 if isinstance(a, dict) and a.get("id") and a.get("icon_url")}
        agent_state["setup"] = {
            **payload.setup.model_dump(),
            "started_at": None,
        }
    if len(set(payload.curated_apps)) > MAX_APPS_PER_LOOP:
        raise runs.Refused("loop_full")
    with storage.transaction() as conn:
        loop_id = create_loop({
            "name": payload.name, "category": payload.category, "curated_apps": payload.curated_apps,
            "app_names": payload.app_names, "app_icons": icons, "limits": payload.limits, "agent_state": agent_state,
            "schedule_enabled": False,
        }, conn)
    return _loop_response(loop_id)


def _usable(text: str, most: int) -> bool:
    """Not blank, not too long, and without half characters, which can't be saved."""
    return 0 < len(text) <= most and not any("\ud800" <= c <= "\udfff" for c in text)


def _invalid_loop(loop_id: Optional[int] = None) -> HTTPException:
    return HTTPException(status_code=422, detail=dict(
        code="invalid_loop", message="A watchlist needs a short name and apps from the App Store.",
        loop_id=loop_id, run_id=None))


def _picked_apps(picked: list) -> list[dict]:
    """The apps someone picked from the App Store search, each once."""
    apps = list({a.id: a.model_dump() for a in picked}.values())
    if not all(_usable(a["id"], 20) and a["id"].isascii() and a["id"].isdigit() and _usable(a["name"].strip(), 300)
               and (not a["icon_url"] or _usable(a["icon_url"], 2000)) for a in apps):
        raise _invalid_loop()
    return apps


# These two stay above /api/loops/{loop_id}, which would take their last word for an id.
@app.get("/api/loops/defaults")
def loop_defaults():
    """What the New loop dialog starts with."""
    return {"limits": review_window()}


@app.post("/api/loops/start")
def start_new_loop(payload: StartLoopPayload):
    """Create a loop and start its first run, or neither."""
    name, category = payload.name.strip(), payload.category.strip()
    apps = _picked_apps(payload.apps)
    if not (_usable(name, 100) and _usable(category, 100)):
        raise _invalid_loop()
    if payload.schedule not in ("off", *INTERVAL_WEEKS):
        raise runs.Refused("invalid_schedule")
    validate_limits(payload.limits)
    price_usd = runs.shown_price(payload.price_usd)
    runs.interrupt_stale()
    with storage.transaction() as conn:
        _, run_id = start_loop(conn, dict(name=name, category=category, apps=apps, limits=payload.limits,
                                          schedule=payload.schedule), trigger="button", price_usd=price_usd)
    runs.launch(run_id, _start_run)
    return runs.get(run_id)


@app.get("/api/loops/{loop_id}")
def get_loop_endpoint(loop_id: int):
    return _loop_response(loop_id)


@app.get("/api/loops/{loop_id}/runs")
def loop_runs(loop_id: int):
    runs.interrupt_stale()
    return {"runs": runs.of_loop(loop_id)}


@app.post("/api/loops/{loop_id}/seen")
def mark_loop_seen(loop_id: int):
    with storage.transaction() as conn:
        runs.require_loop(conn, loop_id)
        storage.mark_unread_seen("loops", loop_id, conn)
    return {"id": loop_id, "unread": False}


@app.patch("/api/loops/{loop_id}")
def update_loop_endpoint(loop_id: int, payload: UpdateLoopPayload):
    fields = payload.model_dump(exclude_none=True)
    _update_loop(loop_id, fields, price_usd=fields.pop("price_usd", None))
    return _loop_response(loop_id)


def _update_loop(loop_id: int, fields: dict, chat_id: Optional[int] = None, price_usd=None) -> None:
    """Change a loop, keeping what changed for its Activity tab. Turning a
    schedule on takes the price that was shown for each of its runs."""
    with storage.transaction() as conn:
        before = runs.require_loop(conn, loop_id)
        if len(set(fields.get("curated_apps", []))) > max(MAX_APPS_PER_LOOP, len(before["curated_apps"])):
            raise runs.Refused("loop_full", loop_id)
        if "name" in fields:
            # The same names as a new loop can have.
            fields = {**fields, "name": fields["name"].strip()}
            if not _usable(fields["name"], 100):
                raise _invalid_loop(loop_id)
        update_loop(loop_id, conn, **fields, **keep_limits(before, fields))
        after = get_loop(loop_id, conn)
        if after["schedule_enabled"] and schedule_of(after) == "off" and fields.keys() & {"schedule_enabled", "schedule_interval"}:
            raise runs.Refused("invalid_schedule", loop_id)
        if schedule_of(before) == "off" != schedule_of(after):
            if not after["curated_apps"]:
                raise runs.Refused("no_apps", loop_id)
            shown, price = runs.shown_price(price_usd), lookups.full_run_price(after)
            if price > shown:
                raise runs.Refused("price_changed", loop_id, price_usd=price)
        for what, of in (("schedule", schedule_of), ("name", lambda l: l["name"]), ("category", lambda l: l["category"])):
            if of(before) != of(after):
                add_loop_event(loop_id, what, of(after), chat_id, conn)


@app.delete("/api/loops/{loop_id}")
def delete_loop_endpoint(loop_id: int):
    with storage.transaction() as conn:
        run_id = runs.delete(conn, loop_id)
    if run_id:
        return JSONResponse(status_code=202, content={"status": "deleting", "run_id": run_id})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Legacy ideas (HN) — unchanged
# ---------------------------------------------------------------------------

@app.get("/api/ideas")
def list_ideas(
    signal_strength: str = Query(None),
    source_type: str = Query(None),
    channel: str = Query(None),
    search: str = Query(None),
    bookmarked: bool = Query(None),
    platform: str = Query(None),
    theme: str = Query(None),
):
    return get_ideas(
        signal_strength=signal_strength,
        source_type=source_type,
        channel=channel,
        search=search,
        bookmarked=bookmarked,
        platform=platform,
        theme=theme,
    )


@app.get("/api/ideas/{idea_id}")
def get_idea(idea_id: int):
    idea = get_idea_by_id(idea_id)
    if not idea:
        raise HTTPException(status_code=404, detail="Idea not found")
    return idea


class BookmarkPayload(BaseModel):
    bookmarked: bool


class NotesPayload(BaseModel):
    notes: str


class SchedulerSettings(BaseModel):
    enabled: bool
    interval: str  # "weekly", "biweekly", "monthly"
    price_usd: Any = None    # Needed to turn it on.


class AddAppPayload(BaseModel):
    id: str
    name: str


@app.get("/api/scheduler")
def get_scheduler_settings(loop_id: int = Query(None)):
    """Schedule of the active (or given) loop. Kept for backward compatibility."""
    loop = _resolve_loop(loop_id)
    return {
        "enabled": bool(loop and loop.get("schedule_enabled")),
        "interval": (loop.get("schedule_interval") or "weekly") if loop else "weekly",
    }


@app.post("/api/scheduler")
def update_scheduler_settings(payload: SchedulerSettings, loop_id: int = Query(None)):
    loop = _resolve_loop(loop_id)
    if loop is None:
        raise runs.Refused("not_found", loop_id)
    _update_loop(loop["id"], {"schedule_enabled": payload.enabled, "schedule_interval": payload.interval},
                 price_usd=payload.price_usd)
    return get_scheduler_settings(loop_id=loop["id"])


@app.patch("/api/ideas/{idea_id}/bookmark")
def toggle_bookmark(idea_id: int, payload: BookmarkPayload):
    idea = get_idea_by_id(idea_id)
    if not idea:
        raise HTTPException(status_code=404, detail="Idea not found")
    bookmark_idea(idea_id, payload.bookmarked)
    return {"id": idea_id, "bookmarked": payload.bookmarked}


@app.patch("/api/ideas/{idea_id}/notes")
def save_notes(idea_id: int, payload: NotesPayload):
    idea = get_idea_by_id(idea_id)
    if not idea:
        raise HTTPException(status_code=404, detail="Idea not found")
    update_notes(idea_id, payload.notes)
    return {"id": idea_id, "notes": payload.notes}


@app.get("/api/themes")
def list_themes():
    return get_themes()


# ---------------------------------------------------------------------------
# Loop-scoped reads
# ---------------------------------------------------------------------------

@app.get("/api/findings")
def list_findings(
    loop_id: int = Query(None),
    app_name: str = Query(None),
    domain: str = Query(None),
    search: str = Query(None),
):
    return get_findings(
        app_name=app_name, domain=domain, search=search,
        loop_id=_resolve_loop_id(loop_id),
    )


class RatingPayload(BaseModel):
    verdict: Literal["up", "down"]
    score: Optional[int] = None   # 0–4 on the opportunity rubric; must agree with verdict
    note: Optional[str] = None


@app.put("/api/findings/{finding_id}/rating")
def put_finding_rating(finding_id: int, payload: RatingPayload):
    """Create or replace the user's rating of a finding (Phase 7 ground truth)."""
    if not finding_exists(finding_id):
        raise HTTPException(status_code=404, detail="Finding not found")
    try:
        validate_rating(payload.verdict, payload.score)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return set_finding_rating(finding_id, payload.verdict, payload.score, payload.note)


@app.delete("/api/findings/{finding_id}/rating")
def delete_finding_rating(finding_id: int):
    if not finding_exists(finding_id):
        raise HTTPException(status_code=404, detail="Finding not found")
    clear_finding_rating(finding_id)
    return {"status": "cleared", "id": finding_id}


# ---------------------------------------------------------------------------
# The Findings table (2026-12-21): one finding is one unmet need, with the apps
# it was found in. Storage hides the ones scored 0.
# ---------------------------------------------------------------------------

@app.get("/api/people")
def list_people(loop_id: int = Query(None)):
    """The Findings table: each unmet need once, across apps and runs, with each app's reviews."""
    resolved = _resolve_loop_id(loop_id)
    return get_people(resolved) if resolved is not None else []


@app.post("/api/people/{person_id}/seen")
def mark_person_seen(person_id: int):
    """The user opened the finding, so its "new reviews since you last looked" marker clears."""
    seen_at = datetime.now(tz=timezone.utc).isoformat()
    if not mark_seen([person_id], seen_at):
        raise HTTPException(status_code=404, detail="Finding not found")
    return {"id": person_id, "seen_at": seen_at}


class PeopleSeenPayload(BaseModel):
    ids: list[int]
    seen: bool   # True: Mark As Opened. False: Mark As New.


@app.post("/api/people/seen")
def mark_people_seen(payload: PeopleSeenPayload):
    """The table's batch action: many findings marked opened (or new again) at once."""
    seen_at = datetime.now(tz=timezone.utc).isoformat() if payload.seen else None
    return {"updated": mark_seen(payload.ids, seen_at)}


class LevelRatingPayload(BaseModel):
    verdict: Literal["agree", "disagree"]
    level: Optional[int] = None   # 0–5 on the dashboard's scale; needed for disagree, Claude's for agree
    note: Optional[str] = None


@app.put("/api/people/{person_id}/rating")
def put_level_rating(person_id: int, payload: LevelRatingPayload):
    """Create or replace the user's rating of a finding's opportunity potential (ground truth for the evals)."""
    try:
        rating = set_level_rating(person_id, payload.verdict, payload.level, payload.note)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if rating is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    return rating


class LevelRatingNotePayload(BaseModel):
    note: Optional[str] = None


@app.put("/api/people/{person_id}/rating/note")
def put_level_rating_note(person_id: int, payload: LevelRatingNotePayload):
    """Change only the note, keeping the verdict and level as they are."""
    rating = set_level_rating_note(person_id, payload.note)
    if rating is None:
        raise HTTPException(status_code=404, detail="No rating for this finding")
    return rating


@app.delete("/api/people/{person_id}/rating")
def delete_level_rating(person_id: int):
    """Forget the rating, so the finding shows Claude's level again."""
    if not clear_level_rating(person_id):
        raise HTTPException(status_code=404, detail="Finding not found")
    return {"status": "cleared", "id": person_id}


@app.get("/api/search")
def search_everything(q: str = Query("")):
    """The ⌘K palette: findings, review quotes, apps and loops that contain `q`, across every loop."""
    return search(q)


@app.get("/api/people/brief")
def people_brief(ids: str = Query("")):
    """The ⌘K palette's "Recently opened": name, potential and loop of each finding id
    (comma-separated), in that order, skipping ones that are gone or hidden."""
    try:
        person_ids = [int(i) for i in ids.split(",") if i.strip()]
    except ValueError:
        raise HTTPException(status_code=422, detail="ids must be comma-separated integers")
    return get_people_brief(person_ids)


@app.get("/api/charts")
def charts(loop_id: int = Query(None)):
    """The Insights tab's review topics by app, with the reviews behind each. The
    unmet needs chart is drawn from /api/people, which the dashboard already
    loads for its table."""
    resolved = _resolve_loop_id(loop_id)
    if resolved is None:
        return {"apps": []}
    return get_chart_data(resolved)


@app.get("/api/grouping")
def grouping_status(loop_id: int = Query(None)):
    """How many findings aren't grouped yet, whether grouping has paused, and
    what sorting them now costs: POST /api/runs/{run_id}/regroup."""
    resolved = _resolve_loop_id(loop_id)
    if resolved is None:
        return {"ungrouped": 0, "failures": 0, "paused": False, "regroup": None}
    status, last = get_grouping_status(resolved), storage.get_latest_runs().get(resolved)
    return {**status, "regroup": {"run_id": last["id"], "estimate_usd": runs.REGROUP_USD} if status["ungrouped"] and last else None}


@app.post("/api/grouping/resume")
def resume_grouping(loop_id: int = Query(None)):
    """The user's "Try again next run": allows one more try. The count goes to one
    below the pause limit, so if the next run's batch fails again, grouping
    pauses again instead of paying for up to three more failures."""
    loop = _require_loop(loop_id)
    set_grouping_failures(loop["id"], MAX_GROUPING_FAILURES - 1)
    return get_grouping_status(loop["id"])


@app.get("/api/agent-state")
def get_agent_state(loop_id: int = Query(None)):
    """Return the active (or given) loop's learning state for the dashboard."""
    return _agent_state_response(_resolve_loop(loop_id))


# ---------------------------------------------------------------------------
# Per-loop app list management (was config-backed)
# ---------------------------------------------------------------------------

def _require_loop(loop_id: Optional[int], conn=None) -> dict:
    loop = _resolve_loop(loop_id, conn)
    if loop is None:
        raise runs.Refused("not_found", loop_id)
    return loop


def _check_room(loop: dict) -> None:
    if len(loop["curated_apps"]) >= MAX_APPS_PER_LOOP:
        raise runs.Refused("loop_full", loop["id"])


def _save_apps(loop: dict, conn) -> None:
    update_loop(loop["id"], conn, curated_apps=loop["curated_apps"], app_names=loop["app_names"],
                agent_state=loop["agent_state"])


def _change_app(loop_id: Optional[int], what: str, app_id: str, name: Optional[str] = None,
                chat_id: Optional[int] = None) -> dict:
    """One of the user's actions on a loop's app, kept for the Activity tab. The
    answer's change_id is what Undo takes; null when nothing changed."""
    with storage.transaction() as conn:
        loop = _require_loop(loop_id, conn)
        before = place_of(loop, app_id)
        if what in ("added", "restored") and before["listed"] is None:
            _check_room(loop)
        # Adding an app that was removed brings it back.
        if what == "added" and before["removed"]:
            what = "restored"
        change_id = None
        if act(loop, what, app_id):
            if name:
                loop["app_names"][app_id] = name
            if before["suggestion"] and not name:
                name = before["suggestion"].get("name") if isinstance(before["suggestion"], dict) else None
            name = (name or get_apps_db_info(conn, loop["id"]).get(app_id, {}).get("app_name")
                    or loop["app_names"].get(app_id) or app_id)
            _save_apps(loop, conn)
            change_id = add_loop_change(loop["id"], what, app_id, name, before, db_path=conn, chat_id=chat_id)
    return {**_agent_state_response(get_loop(loop["id"])), "change_id": change_id}


@app.post("/api/apps/add")
def add_app(payload: AddAppPayload, loop_id: int = Query(None)):
    return _change_app(loop_id, "added", payload.id, payload.name)


class AppIdPayload(BaseModel):
    id: str


@app.post("/api/apps/remove")
def remove_app(payload: AppIdPayload, loop_id: int = Query(None)):
    return _change_app(loop_id, "removed", payload.id)


@app.post("/api/apps/dismiss")
def dismiss_app(payload: AppIdPayload, loop_id: int = Query(None)):
    """Decline an app the agent suggested. It won't be suggested again."""
    return _change_app(loop_id, "declined", payload.id)


@app.post("/api/apps/restore")
def restore_app(payload: AppIdPayload, loop_id: int = Query(None)):
    return _change_app(loop_id, "restored", payload.id)


@app.get("/api/apps/suggested")
def suggested_apps(loop_id: int = Query(None)):
    """The apps the agent suggests, each with why."""
    return get_suggested_apps(_require_loop(loop_id))


class UndoPayload(BaseModel):
    change_id: int


@app.post("/api/apps/undo")
def undo_app_change(payload: UndoPayload, loop_id: int = Query(None)):
    """Take back the loop's last app change: the app goes back to where it was
    and the change leaves the Activity tab. Only the last one, since an older
    one's place may have been taken since."""
    with storage.transaction() as conn:
        loop = _require_loop(loop_id, conn)
        last = next(iter(get_loop_changes(loop["id"], conn)), None)
        if last is None or last["id"] != payload.change_id:
            raise HTTPException(status_code=409, detail="Only the last change can be undone")
        if last["before"]["listed"] is not None and place_of(loop, last["app_id"])["listed"] is None:
            _check_room(loop)
        put(loop, last["app_id"], last["before"])
        _save_apps(loop, conn)
        delete_loop_change(last["id"], conn)
    return {**_agent_state_response(get_loop(loop["id"])), "change_id": None}


@app.get("/api/appstore/search")
def appstore_search(q: str = Query("")):
    """App Store apps by name, for Add app."""
    if not q.strip():
        return []
    try:
        return search_apps(q.strip())
    except Exception as e:
        raise HTTPException(status_code=502, detail="The App Store didn't respond") from e


@app.get("/api/activity")
def activity(loop_id: int = Query(None)):
    """The Activity tab: what each run did and found, the apps the loop watches,
    and what the user changed about them."""
    return get_activity(_require_loop(loop_id))


@app.get("/api/runs")
def list_runs(loop_id: int = Query(None)):
    return get_runs(loop_id=_resolve_loop_id(loop_id))


@app.get("/api/runs/current")
def current_run(loop_id: int = Query(None)):
    # Returns null rather than 404 when idle: the dashboard polls this every
    # 2s, and a 404 per poll buries real errors in the browser console.
    return get_current_run(loop_id=_resolve_loop_id(loop_id))


@app.get("/api/runs/since")
def run_since(loop_id: int, at: str):
    """How the run a chat started at `at` is going, or null before it has begun."""
    _require_loop(loop_id)
    run = get_run_since(loop_id, at)
    if run is None:
        return None
    status = run["status"]
    # Its process was killed, so nothing will ever finish it.
    if status == "running" and run["state"] not in runs.LIVE and not _still_running(run):
        status = "error"
    lines = [line for line in (run["log"] or "").split("\n") if line.strip()]
    return {
        "status": status,
        "progress": lines[-1] if lines else None,
        "reviews": run["reviews_passed"] or 0,
        # As the Activity tab counts them: one per unmet need, not one per app.
        "findings": len(get_findings_by_run(loop_id).get(run["run_id"], [])),
        "error": run["error_message"],
    }


@app.get("/api/runs/live")
def live_run():
    """The run going now, in any loop. Every screen polls this."""
    runs.interrupt_stale()
    return {"run": runs.live()}


# After the fixed paths above, or it would take them for ids.
@app.get("/api/runs/{run_id}")
def read_run(run_id: str):
    runs.interrupt_stale()
    return runs.get(run_id)


@app.get("/api/stats")
def app_stats(loop_id: int = Query(None)):
    """Headline stats: total reviews, active app count, latest run info."""
    loop = _resolve_loop(loop_id)
    resolved_id = loop["id"] if loop else None
    stats = get_stats(loop_id=resolved_id)
    active_app_count = len(loop.get("curated_apps", [])) if loop else 0
    return {**stats, "active_app_count": active_app_count}


@app.get("/api/apps/status")
def apps_status(loop_id: int = Query(None)):
    """Per-app status combining the loop's state with DB run history."""
    loop = _resolve_loop(loop_id)
    if loop is None:
        return []

    state = loop.get("agent_state", {})
    curated_ids = [str(a) for a in loop.get("curated_apps", [])]
    excluded_ids: set[str] = set(state.get("excluded_apps", []))

    raw_low_signal = state.get("consecutive_low_signal", {})
    # The "no findings" tag: 2+ analyzed runs in a row with no findings. One
    # such run is a normal answer from the analyzer, so it isn't tagged.
    weak_signal_map: dict[str, str] = {
        app_id: entry["name"]
        for app_id, entry in raw_low_signal.items()
        if isinstance(entry, dict) and entry.get("count", 0) >= 2
    }

    apps_to_try: dict[str, str] = {
        a["id"]: a["name"]
        for a in state.get("apps_to_try_next", [])
        if isinstance(a, dict)
    }

    app_name_map: dict[str, str] = loop.get("app_names", {})
    db_info = get_apps_db_info(loop_id=loop["id"])
    read_counts = get_read_review_counts(loop["id"])

    results = []
    seen: set[str] = set()

    def _app_status(app_id: str, name: str) -> dict:
        if app_id in excluded_ids:
            status = "excluded"
        elif app_id in apps_to_try:
            status = "queued"
        else:
            status = "active"
        is_weak = app_id in weak_signal_map and status == "active"
        db = db_info.get(app_id, {})
        return {
            "app_id": app_id,
            "app_name": name or db.get("app_name", app_id),
            "status": status,
            "weak_signal": is_weak,
            "has_been_read": app_id in read_counts,
            "last_scraped": db.get("last_scraped"),
            "findings_this_run": db.get("findings_this_run", 0),
            "icon_url": db.get("icon_url"),
        }

    for app_id in curated_ids:
        seen.add(app_id)
        name = db_info.get(app_id, {}).get("app_name") or app_name_map.get(app_id) or app_id
        results.append(_app_status(app_id, name))

    for app_id, name in weak_signal_map.items():
        if app_id not in seen:
            seen.add(app_id)
            results.append(_app_status(app_id, name))

    for app_id, name in apps_to_try.items():
        if app_id not in seen:
            seen.add(app_id)
            results.append(_app_status(app_id, name))

    for app_id in excluded_ids:
        if app_id not in seen:
            seen.add(app_id)
            name = db_info.get(app_id, {}).get("app_name", app_id)
            results.append(_app_status(app_id, name))

    return results


_start_run = runs.spawn


class RunRequest(BaseModel):
    app_ids: Optional[list[str]] = None
    retry_of: Optional[str] = None
    price_usd: Any = None    # Checked by runs.shown_price.


class RegroupRequest(BaseModel):
    price_usd: Any = None


@app.post("/api/loops/{loop_id}/run")
def start_loop_run(loop_id: int, payload: Optional[RunRequest] = None):
    runs.interrupt_stale()
    asked = payload or RunRequest()
    with storage.transaction() as conn:
        runs.require_loop(conn, loop_id)
        run_id = runs.reserve(conn, loop_id, app_ids=asked.app_ids, retry_of=asked.retry_of,
                              price_usd=runs.shown_price(asked.price_usd))
    runs.launch(run_id, _start_run)
    return runs.get(run_id)


@app.post("/api/runs/{run_id}/stop")
def stop_run(run_id: str):
    runs.interrupt_stale()
    with storage.transaction() as conn:
        return runs.stop(conn, run_id)


@app.post("/api/runs/{run_id}/regroup")
def regroup_run(run_id: str, payload: Optional[RegroupRequest] = None):
    runs.interrupt_stale()
    with storage.transaction() as conn:
        parent = runs.row_for(conn, run_id)
        new_id = runs.reserve(conn, parent["loop_id"], retry_of=run_id, regroup=True,
                              price_usd=runs.shown_price(payload and payload.price_usd))
    runs.launch(new_id, _start_run)
    return runs.get(new_id)


def _still_running(run: Optional[dict]) -> bool:
    return bool(run) and runs.now_utc() - datetime.fromisoformat(run.get("heartbeat_at") or run["started_at"]) < STUCK_RUN_AFTER


# ---------------------------------------------------------------------------
# Chats (2026-12-22): Claude proposes, and only an approval changes anything.
# ---------------------------------------------------------------------------

# One server process writes the chats. The lock keeps two requests from
# writing over each other, or starting the same paid run twice.
_chat_lock = threading.Lock()
# The chats Claude is answering right now. Gone after a restart, on purpose:
# a reply that was cut short then shows as missing instead of pending forever.
_replying: set[int] = set()
# What each of those replies is doing, for the line that waits for it.
_doing: dict[int, str] = {}

NO_REPLY = "I couldn’t answer just now. Try sending that again."
NO_KEY = "I need a Claude key to answer. Add ANTHROPIC_API_KEY to the .env file and restart the server."


class ChatMessagePayload(BaseModel):
    text: str


CHOICE_FIELDS = ("action_id", "label", "kind", "price_usd", "used")


def _chat_response(chat: dict) -> dict:
    """What a choice starts (its loop, apps and limits) stays on the server."""
    turns = [{**t, "choices": [{k: c[k] for k in CHOICE_FIELDS} for c in t["choices"]]} if "choices" in t else t
             for t in chat["turns"]]
    if chat["id"] in _doing:
        turns = [{**t, "doing": _doing[chat["id"]]} if t.get("status") == "pending" else t for t in turns]
    return {**chat, "turns": turns, "replying": chat["id"] in _replying}


def _require_chat(chat_id: int, conn=None) -> dict:
    chat = get_chat(chat_id, conn)
    if chat is None:
        raise runs.Refused("not_found")
    return chat


def _chat_to_change(chat_id: int, conn) -> dict:
    """A chat whose cards can be settled: not while Claude is answering, since
    the reply may replace them."""
    chat = cards.normalize(conn, _require_chat(chat_id, conn))
    if chat_id in _replying:
        raise runs.Refused("card_not_open", message="Wait for the reply first.")
    return chat


def _pending():
    return dict(cards.assistant(""), status="pending", turn_id=uuid4().hex)


def _reply(chat_id: int, turn_id: str) -> None:
    """Claude's answer to the chat's last message, saved to the chat. It carries
    on if the user closes the page, and always ends as an answer or as failed."""
    # Each reply has its own thread, so this is only heard by its own.
    on_step.set(lambda step: _doing.__setitem__(chat_id, step))
    try:
        _answer(chat_id, turn_id)
    except Exception:
        logging.getLogger(__name__).exception("The reply in chat %s couldn't be saved", chat_id)
        with _chat_lock, storage.transaction() as conn:
            chat = get_chat(chat_id, conn)
            for turn in chat["turns"] if chat else []:
                if turn.get("turn_id") == turn_id and turn.get("status") == "pending":
                    turn.update(kind="error", status="failed", text=NO_REPLY,
                                error=dict(code="reply_failed", message=NO_REPLY))
                    save_chat(chat, db_path=conn)
    finally:
        _doing.pop(chat_id, None)
        _replying.discard(chat_id)


def _answer(chat_id: int, turn_id: str) -> None:
    chat = get_chat(chat_id)
    load_dotenv(Path(__file__).parent.parent / ".env")
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    answer = None
    if chat is None:
        return
    if not api_key:
        turn = {"kind": "error", "text": NO_KEY}
    else:
        try:
            runs.interrupt_stale()
            with storage.snapshot() as conn:
                turns = cards.normalize(conn, chat)["turns"]
                loops = lookups.loops_for_chat(conn)
            answer = next_turn(create_client(api_key), turns, loops)
            revisions = {loop["id"]: loop["revision"] for loop in loops}
            for edit in answer["turn"].get("edits", []):
                edit["base_revision"] = revisions.get(edit["loop_id"])
            turn = answer["turn"]
        except Exception:
            logging.getLogger(__name__).exception("Chat %s got no reply", chat_id)
            turn = {"kind": "error", "text": NO_REPLY}
    with _chat_lock, storage.transaction() as conn:
        chat = get_chat(chat_id, conn)
        if not chat:
            return
        pending = next((t for t in chat["turns"] if t.get("turn_id") == turn_id
                        and t.get("status") == "pending"), None)
        if pending is None:
            return
        if answer:
            # Named after its first card, or its first reply until it has one.
            if answer["title"] and not any(t.get("plan") or t.get("edits") for t in chat["turns"]):
                chat["title"] = answer["title"]
            cards.normalize(conn, chat)
            for loop_id in answer["cancel"]:
                cards.dismiss_open(chat, loop_id)
            turn = cards.settle_reply(conn, turn)
        pending.clear()
        pending.update(turn, turn_id=turn_id)
        save_chat(cards.normalize(conn, chat), db_path=conn)


def _now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


@app.get("/api/chats")
def list_chats():
    runs.interrupt_stale()
    with storage.snapshot() as conn:
        return [_chat_response(cards.normalize(conn, c)) for c in get_chats(conn)]


@app.get("/api/chats/{chat_id}")
def read_chat(chat_id: int):
    runs.interrupt_stale()
    with storage.snapshot() as conn:
        return _chat_response(cards.normalize(conn, _require_chat(chat_id, conn)))


@app.post("/api/chats/{chat_id}/seen")
def mark_chat_seen(chat_id: int):
    with storage.transaction() as conn:
        _require_chat(chat_id, conn)
        storage.mark_unread_seen("chats", chat_id, conn)
    return {"id": chat_id, "unread": False}


def _written(payload: ChatMessagePayload) -> str:
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Write a message first")
    return text


@app.post("/api/chats")
def start_chat(payload: ChatMessagePayload, background: BackgroundTasks):
    """A new chat and its first message. The reply follows: poll the chat until
    it's no longer replying."""
    text = _written(payload)
    turns = [{"role": "user", "kind": "user", "text": text}, _pending()]
    with storage.transaction() as conn:
        chat_id = create_chat(text[:1].upper() + text[1:80], turns, conn)
        _replying.add(chat_id)
    background.add_task(_reply, chat_id, turns[-1]["turn_id"])
    return _chat_response(get_chat(chat_id))


@app.post("/api/chats/{chat_id}/messages")
def write_in_chat(chat_id: int, payload: ChatMessagePayload, background: BackgroundTasks):
    text = _written(payload)
    with _chat_lock, storage.transaction() as conn:
        chat = _chat_to_change(chat_id, conn)
        chat["turns"].append({"kind": "user", "role": "user", "text": text})
        chat["turns"].append(_pending())
        save_chat(chat, written=True, db_path=conn)
        _replying.add(chat_id)
    background.add_task(_reply, chat_id, chat["turns"][-1]["turn_id"])
    return _chat_response(get_chat(chat_id))


@app.delete("/api/chats/{chat_id}")
def delete_chat_endpoint(chat_id: int):
    _require_chat(chat_id)
    delete_chat(chat_id)
    return {"status": "deleted", "id": chat_id}


def _card_apps(given) -> list[dict]:
    """The apps sent for a card. It always keeps at least one."""
    try:
        apps = _picked_apps([NewLoopApp(**app) for app in given])
    except (TypeError, ValidationError):
        raise _invalid_loop()
    if not apps:
        raise _invalid_loop()
    return apps


@app.patch("/api/chats/{chat_id}/cards/{card_id}")
def patch_card(chat_id: int, card_id: str, payload: Optional[dict] = None):
    payload = payload or {}
    apps = _card_apps(payload["apps"]) if "apps" in payload else None
    with _chat_lock, storage.transaction() as conn:
        chat = _chat_to_change(chat_id, conn)
        i, card = cards.find(chat, card_id)
        if apps:
            cards.edit_apps(chat["turns"][i], card, apps)
        if "limits" in payload or not apps:
            cards.edit_limits(chat["turns"][i], card, payload.get("limits"))
        save_chat(chat, db_path=conn)
        return _chat_response(chat)


def _act(chat_id, action_id, payload, background):
    with _chat_lock, storage.transaction() as conn:
        chat = cards.normalize(conn, _require_chat(chat_id, conn))
        index, item = cards.find(chat, action_id)
        # Done already, or an offer that has changed since: only show what there is now.
        if (item.get("used") or item.get("state") in ("approved", "dismissed")
                or "card_id" not in item and item["action_id"] != action_id):
            return _chat_response(chat)
        if chat_id in _replying:
            raise runs.Refused("card_not_open", message="Wait for the reply first.")
        run_id, reply = cards.perform(conn, chat, index, item, action_id, payload)
        outdated = item.get("state") == "outdated"
        if reply:
            chat["turns"].append(_pending())
            save_chat(chat, True, conn)
            _replying.add(chat_id)
            background.add_task(_reply, chat_id, chat["turns"][-1]["turn_id"])
    if outdated:
        raise runs.Refused("card_outdated", item["loop_id"], chat=read_chat(chat_id))
    if run_id:
        runs.launch(run_id, _start_run)
    return read_chat(chat_id)


@app.post("/api/chats/{chat_id}/actions/{action_id}")
def chat_action(chat_id: int, action_id: str, background: BackgroundTasks, payload: Optional[dict] = None):
    runs.interrupt_stale()
    try:
        return _act(chat_id, action_id, payload or {}, background)
    except runs.Refused as refused:
        if refused.detail["code"] == "price_changed":
            refused.detail["chat"] = read_chat(chat_id)
        raise
