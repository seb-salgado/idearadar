"""Saved chat proposals and one-use actions. All mutations join the caller's transaction."""
import json
from datetime import datetime
from hashlib import sha256
from uuid import uuid4

from backend import runs, storage as s
from backend.loop_apps import act, place_of
from backend.countries import DEFAULT, countries_of, names_of
from backend.loop_setup import price_of, review_window, validate_limits
from backend.loop_start import schedule_fields, start_loop
from backend.scheduler import keep_limits, schedule_of as schedule, with_next_run


def assistant(text, cards=None, choices=None):
    return dict(role="assistant", kind="assistant", text=text, status="done", error=None,
                searched_apps=None, cards=cards or [], choices=choices or [])


def choice(kind, label, price=None):
    return dict(action_id="a_" + uuid4().hex, label=label, kind=kind, price_usd=price, used=False)


def approve_label(card):
    if card["kind"] == "plan":
        return "Start watchlist"
    add, remove = card["add"], card["remove"]
    n = bool(add) + bool(remove) + sum(card[k] is not None for k in ("limits", "new_name", "new_category", "schedule"))
    if card["run_scope"] != "none":
        if not n:
            return "Run now"
        if n == 1 and add:
            return "Add and read" if card["run_scope"] == "added" else "Add and run"
        return "Save and run"
    if n != 1:
        return "Save changes"
    if add or remove:
        return ("Add " if add else "Remove ") + ("app" if len(add or remove) == 1 else "apps")
    if card["new_name"]:
        return "Rename watchlist"
    if card["schedule"]:
        if card["schedule"] == "off":
            return "Turn off schedule"
        return "Turn on schedule" if card.get("schedule_from", "off") == "off" else "Save changes"
    return "Save change"


def retry_label(run):
    ids = run["result"]["retry"]["app_ids"]
    n = len(ids)
    if run["state"] == "stopped":
        read = {a["app_id"] for a in run["apps"] if a["state"] in ("read", "nothing_found")}
        if not read:
            return "Start again"
        if read.isdisjoint(ids):
            return "Read the other one" if n == 1 else f"Read the other {n}"
    if run["state"] in ("failed", "interrupted") or n < 2:
        return "Try again"
    return "Retry both" if n == 2 else f"Retry all {n}"


def regroup_label(run):
    return "Try sorting again" if run["result"]["grouping"] in ("failed", "paused") else "Sort findings"


def add_result(conn, run):
    chat = s.get_chat(run["chat"]["chat_id"], conn)
    if not chat:
        return
    choices = []
    if run["result"]["retry"]:
        choices.append(choice("retry", retry_label(run), run["result"]["retry"]["estimate_usd"]))
    if run["result"]["ungrouped_findings"]:
        choices.append(choice("regroup", regroup_label(run), runs.REGROUP_USD))
    turn = dict(role="result", run_id=run["id"], choices=choices)
    requote(conn, turn)
    chat["turns"].append(turn)
    s.save_chat(chat, True, conn)
    conn.execute("UPDATE chats SET unread=1 WHERE id=?", (chat["id"],))


def price(card, loop=None):
    limits = card["limits"] or (loop and loop["limits"]) or review_window()
    if card["kind"] == "plan":
        card["estimate_usd"] = price_of(len(card["apps"]), limits)
        return
    card["schedule_from"] = schedule(loop) if loop else "off"
    # The schedule's price shows when the card turns one on, or makes the one it has dearer.
    before = price_of(len(loop["curated_apps"]), loop["limits"] or review_window()) if loop and schedule(loop) != "off" else None
    after = price_of(card["total_apps"], limits)
    on = card["schedule"] != "off" and (card["schedule"] or before is not None and after > before)
    count = card["total_apps"] if card["run_scope"] == "full" else len(card["add"])
    card["estimate_usd"] = price_of(count, limits) if card["run_scope"] != "none" else None
    card["schedule_estimate_usd"] = after if on else None


def refresh(conn, card, loop):
    """Rebuild the remaining changes against today's membership and capacity."""
    listed = set(map(str, loop["curated_apps"]))
    remove = [a for a in card["remove"] if a["id"] in listed]
    room = max(0, s.MAX_APPS_PER_LOOP - len(listed) + len(remove))
    add = [a for a in card["add"] if a["id"] not in listed][:room]
    new = dict(card, state="open", card_id="c_" + uuid4().hex, name=loop["name"], base_revision=loop["revision"],
               add=add, remove=remove, total_apps=len(listed) - len(remove) + len(add))
    for k, current in (("schedule", schedule(loop)), ("new_name", loop["name"]),
                       ("new_category", loop["category"]), ("limits", loop["limits"] or review_window())):
        if new[k] == current:
            new[k] = None
    if not new["total_apps"] and new["schedule"] != "off":
        new["schedule"] = None
    if new["new_name"] and any(l["id"] != loop["id"] and l["name_key"] == s.name_key(new["new_name"])
                               for l in s.get_loops(conn)):
        new["new_name"] = None
    if not new["total_apps"] or (new["run_scope"] == "added" and not add):
        new["run_scope"] = "none"
    if new["run_scope"] == "none" and not any(new[k] for k in (
            "add", "remove", "schedule", "new_name", "new_category", "limits")):
        return None
    price(new, loop)
    return new


def nothing_left(card, loop):
    """Why a card that no longer fits its loop has no replacement."""
    listed = set(map(str, loop["curated_apps"]))
    if any(a["id"] not in listed for a in card["add"]):
        return f"{loop['name']} is full, at {s.MAX_APPS_PER_LOOP} apps. Remove one to make room."
    if card["new_name"] and card["new_name"] != loop["name"]:
        return "Another watchlist already has that name."
    if card["run_scope"] == "full":
        return f"{loop['name']} has no apps to read."
    if card["schedule"] not in (None, "off", schedule(loop)):
        return f"{loop['name']} has no apps to read. Add one first."
    return "That change is already done."


def normalize(conn, chat):
    """Keep legacy plan/edits fields for the existing UI. Never infer a run link."""
    open_cards = {}
    for i, turn in enumerate(chat["turns"]):
        kind = turn.get("kind")
        turn.setdefault("role", "assistant" if kind == "error" else kind)
        if turn["role"] != "assistant":
            continue
        turn.setdefault("status", "failed" if kind == "error" else "done")
        turn.setdefault("error", dict(code="reply_failed", message=turn["text"]) if kind == "error" else None)
        turn.setdefault("searched_apps", turn.get("checked"))
        turn.setdefault("choices", [])
        if "cards" not in turn:
            turn["cards"] = []
            if turn.get("plan"):
                plan = turn["plan"]
                started = turn.get("started") or {}
                previous = open_cards.get(None)
                limits = plan.get("limits") or (previous and previous["limits"]) or plan.get("reads") or review_window()
                card = dict(card_id=f"c_{i}_plan", kind="plan", state="approved" if started else "open",
                            name=plan["name"], category=plan["category"], apps=plan["apps"], limits=limits,
                            schedule=plan.get("schedule") or "off", loop_id=started.get("loop_id"), run_id=None)
                price(card)
                plan.update(reads=limits, estimate_usd=card["estimate_usd"])
                turn["cards"].append(card)
            for j, edit in enumerate(turn.get("edits", [])):
                loop_id = edit["loop_id"]
                loop = s.get_loop(loop_id, conn)
                changes = edit["changes"]
                fields = {c["kind"]: c.get("to") for c in changes}
                add = [c["app"] for c in changes if c["kind"] == "add"]
                remove = [c["app"] for c in changes if c["kind"] == "remove"]
                settled = (edit.get("settled") or {}).get("as")
                state = {"done": "approved", "cancelled": "dismissed"}.get(settled, "open")
                card = dict(card_id=f"c_{i}_{j}", kind="change", name=edit["loop_name"], loop_id=loop_id,
                            state=state, base_revision=edit.get("base_revision", loop["revision"] if loop else None),
                            add=add, remove=remove, limits=fields.get("limits"), schedule=fields.get("schedule"),
                            new_name=fields.get("name"), new_category=fields.get("category"), run_id=None,
                            total_apps=len(loop["curated_apps"]) + len(add) - len(remove) if loop else 0,
                            run_scope=next((c.get("scope", "full") for c in changes if c["kind"] == "run"), "none"))
                price(card, loop)
                if loop and not settled and "base_revision" not in edit:
                    # An old open card can already be stale the first time we read it.
                    current = refresh(conn, card, loop)
                    quoted = next((c.get("estimate_usd") for c in changes if c["kind"] == "run"), None)
                    if (not current or any(current[k] != card[k] for k in card if k != "card_id")
                            or quoted is not None and quoted != card["estimate_usd"]):
                        card["base_revision"] = None
                turn["cards"].append(card)
        for card in turn["cards"]:
            key = card["loop_id"] if card["kind"] == "change" else None
            if key in open_cards:
                open_cards.pop(key)["state"] = "replaced"
            if card["loop_id"] and conn.execute(
                    "SELECT 1 FROM deleted_loops WHERE id=:id UNION "
                    "SELECT 1 FROM loops WHERE id=:id AND delete_requested_at IS NOT NULL",
                    {"id": card["loop_id"]}).fetchone():
                card["state"] = "loop_deleted"
            if card["state"] == "open":
                open_cards[key] = card
                if key:
                    # Saved before cards said so.
                    card["schedule_from"] = schedule(s.get_loop(key, conn))
    for turn in chat["turns"]:
        requote(conn, turn)
    return chat


def is_old(chat):
    """Whether a chat was saved before cards were."""
    return any("cards" not in t and (t.get("role") or t.get("kind")) not in ("user", "run", "result") for t in chat["turns"])


def save_old(conn):
    """Give old chats their cards once, before anybody sees them. A card keeps the
    loop's revision of that moment, so a change after it makes the card outdated."""
    for chat in s.get_chats(conn):
        if is_old(chat):
            s.save_chat(normalize(conn, chat), db_path=conn)


def _offer(c, app_ids, asked):
    """Other apps than were `asked` first make it another offer, under another id."""
    first = c["first_id"]
    c["app_ids"] = app_ids
    c["action_id"] = first if app_ids == asked else f"{first}_{sha256(','.join(app_ids).encode()).hexdigest()[:8]}"


def requote(conn, turn):
    """A turn's unused choices as they'd run now: the id, label, price and apps
    always name the same apps. One with no apps left can't be used. Sorting
    can come back: it's only offered while the retry beside it, which sorts too, isn't."""
    clicked = any(c.get("clicked") for c in turn.get("choices", []))
    for c in turn.get("choices", []):
        if c["kind"] not in ("run", "retry", "regroup"):
            continue
        c.setdefault("first_id", c["action_id"])
        if c["kind"] == "regroup" and not clicked:
            c["used"] = False
        if c["used"]:
            continue
        if c["kind"] == "run":
            asked = c.setdefault("asked_ids", c.get("app_ids") or [])
            offer = runs.retry_offer(conn, c.get("loop_id"), asked, c.get("offered_at"))
            if offer:
                _offer(c, offer["app_ids"], asked)
                c["label"] = read_label(len(offer["app_ids"]), c["label"] != "Read now")
            else:
                for other in turn["choices"]:
                    other["used"] = True
        else:
            try:
                row = runs.row_for(conn, turn["run_id"])
                run = runs.serialize(conn, row)
            except runs.Refused:    # Deleted with its loop.
                run = {"result": None}
            offer = (run["result"] or {}).get(c["kind"])
            if offer and c["kind"] == "retry":
                _offer(c, offer["app_ids"], json.loads(row["result"])["retry"]["app_ids"])
            if offer:
                c["label"] = (retry_label if c["kind"] == "retry" else regroup_label)(run)
        if offer:
            c["price_usd"] = offer["estimate_usd"]
        else:
            c["used"] = True


def settle_reply(conn, turn):
    """Claude's turn, checked against what changed while it was answering."""
    def instead(text):
        return dict(kind="assistant", text=text, checked=turn.get("checked"))

    names = {s.name_key(loop["name"]) for loop in s.get_loops(conn)}
    if turn.get("plan") and s.name_key(turn["plan"]["name"]) in names:
        return instead(f"Another watchlist took the name {turn['plan']['name']} while I was answering. Which name do you want?")
    reads = [c for c in turn.get("choices", []) if c["kind"] == "run"]
    edits = turn.get("edits", [])
    try:
        loops = {x["loop_id"]: runs.require_loop(conn, x["loop_id"]) for x in edits + reads}
    except runs.Refused:
        return instead("That watchlist was deleted while I was answering, so there’s nothing left to change or read.")
    taken = [e for e in edits for c in e["changes"] if c["kind"] == "name"
             and s.name_key(c["to"]) in names - {s.name_key(loops[e["loop_id"]]["name"])}]
    if taken or any(e["base_revision"] != loops[e["loop_id"]]["revision"] for e in edits):
        old = normalize(conn, {"turns": [dict(turn)]})["turns"][0]["cards"]
        # A new loop's card has no loop to check against.
        new = [card for card in (refresh(conn, c, loops[c["loop_id"]]) if c["kind"] == "change"
                                 else dict(c, card_id="c_" + uuid4().hex) for c in old) if card]
        if not new:
            return instead(nothing_left(old[0], loops[old[0]["loop_id"]]))
        return dict(assistant("The watchlist changed while I was answering. This is what’s left to change.", new),
                    searched_apps=turn.get("checked"))
    for read in reads:
        left = runs.retry_offer(conn, read["loop_id"], read["app_ids"], read.get("offered_at"))
        if not left:
            there = set(read["app_ids"]) & set(map(str, loops[read["loop_id"]]["curated_apps"]))
            return instead(f"Those apps were {'read' if there else 'removed'} while I was answering, so there’s nothing left to read.")
        if left["app_ids"] != read["app_ids"]:
            turn = dict(turn, text="The watchlist’s apps changed while I was answering. Do you want me to read what’s left?")
    return turn


def mark_deleted(conn, loop_id):
    run_ids = {r[0] for r in conn.execute("SELECT run_id FROM runs WHERE loop_id=?", (loop_id,))}
    for chat in s.get_chats(conn):
        changed = False
        for turn in normalize(conn, chat)["turns"]:
            for card in turn.get("cards", []):
                if card["loop_id"] == loop_id:
                    card["state"] = "loop_deleted"
                    changed = True
            if turn.get("role") == "result" and turn["run_id"] in run_ids:
                for c in turn["choices"]:
                    c["used"] = True
                changed = True
            if any(c.get("loop_id") == loop_id for c in turn.get("choices", [])):
                for c in turn["choices"]:
                    c["used"] = True
                changed = True
        if changed:
            s.save_chat(chat, db_path=conn)


def dismiss_open(chat, loop_id):
    """The assistant took back everything on a loop's open card."""
    for turn in chat["turns"]:
        for card in turn.get("cards", []):
            if card["loop_id"] == loop_id and card["state"] == "open":
                card["state"] = "dismissed"
                for edit in turn.get("edits", []):
                    if edit["loop_id"] == loop_id:
                        edit["settled"] = {"as": "cancelled", "at": runs.now_utc().isoformat()}


def find(chat, action_id):
    for i, turn in enumerate(chat["turns"]):
        for item in turn.get("cards", []) + turn.get("choices", []):
            # Or an earlier offer of the same button, which the caller must not start.
            if item.get("action_id", item.get("card_id")) == action_id or action_id.startswith(item.get("first_id", "\n")):
                return i, item
    raise runs.Refused("not_found")


def edit_apps(turn, card, apps):
    """The apps picked on an open plan, which replace the ones it had."""
    if card["kind"] != "plan" or card["state"] != "open":
        raise runs.Refused("card_not_open", card.get("loop_id"))
    if len(apps) > s.MAX_APPS_PER_LOOP:
        raise runs.Refused("loop_full")
    card["apps"] = apps
    price(card)
    if turn.get("plan"):
        turn["plan"].update(apps=apps, estimate_usd=card["estimate_usd"])


def edit_limits(turn, card, limits):
    if card["kind"] != "plan" or card["state"] != "open":
        raise runs.Refused("card_not_open", card.get("loop_id"))
    validate_limits(limits, saved=card["limits"])
    card["limits"] = limits
    price(card)
    if turn.get("plan"):
        turn["plan"].update(reads=limits, limits=limits, estimate_usd=card["estimate_usd"])


def apply_change(conn, chat_id, card, loop):
    loop_id = loop["id"]
    fields = schedule_fields(card["schedule"])
    for k, field in (("new_name", "name"), ("new_category", "category"), ("limits", "limits")):
        if card[k] is not None:
            fields[field] = card[k]
    for what, apps in (("removed", card["remove"]), ("added", card["add"])):
        for app in apps:
            app_id = app["id"]
            before = place_of(loop, app_id)
            if act(loop, what, app_id):
                loop["app_names"][app_id] = app["name"]
                if app.get("icon_url"):
                    loop["app_icons"][app_id] = app["icon_url"]
                event = "restored" if what == "added" and before["removed"] else what
                s.add_loop_change(loop_id, event, app_id, app["name"], before, conn, chat_id)
    fields.update(keep_limits(loop, fields))
    if len(loop["curated_apps"]) > s.MAX_APPS_PER_LOOP:
        raise runs.Refused("loop_full", loop_id)
    for k, value in (("name", card["new_name"]), ("category", card["new_category"]), ("schedule", card["schedule"])):
        if value:
            s.add_loop_event(loop_id, k, value, chat_id, conn)
    s.update_loop(loop_id, conn, **fields, curated_apps=loop["curated_apps"], app_names=loop["app_names"],
                  app_icons=loop["app_icons"], saved_limits=card["limits"], agent_state=loop["agent_state"])


def starts_schedule(item):
    """Whether approving this card only turns a schedule on, or changes one: no run, but a price for each."""
    return item.get("kind") == "change" and item["run_scope"] == "none" and item["schedule"] not in (None, "off")


def starts_run(item):
    """Whether using this card or choice starts a run, so its price has to be sent along."""
    if "card_id" in item:
        return item["kind"] == "plan" or item["run_scope"] != "none"
    return item["kind"] in ("run", "retry", "regroup")


def approve(conn, chat, turn, card, price_usd):
    cid = chat["id"]
    if card["kind"] == "plan":
        loop_id, card["run_id"] = start_loop(conn, card, trigger="chat", price_usd=price_usd,
                                             chat_id=cid, card_id=card["card_id"])
        card["loop_id"] = loop_id
        turn["started"] = dict(loop_id=loop_id, at=runs.now_utc().isoformat())
    else:
        loop_id = card["loop_id"]
        loop = runs.require_loop(conn, loop_id)
        # Rebuilt from the loop of today, whatever version saved the card.
        replacement = refresh(conn, card, loop)
        if (not replacement or card["base_revision"] != loop["revision"]
                or any(replacement[k] != card.get(k) for k in replacement if k != "card_id")):
            card["state"] = "outdated"
            if replacement:
                chat["turns"].append(assistant("The watchlist has changed since this plan.", [replacement]))
            else:
                chat["turns"].append(assistant(nothing_left(card, loop)))
            s.save_chat(chat, db_path=conn)
            return None
        apply_change(conn, cid, card, loop)
        if card["run_scope"] != "none":
            subset = [a["id"] for a in card["add"]] if card["run_scope"] == "added" else None
            card["run_id"] = runs.reserve(conn, loop_id, trigger="chat", chat_id=cid, card_id=card["card_id"],
                                          app_ids=subset, price_usd=price_usd)
            s.add_loop_event(loop_id, "run", chat_id=cid, db_path=conn)
    card["state"] = "approved"
    return card["run_id"]


def read_label(count, again):
    if not again:
        return "Read now"
    return "Try again" if count == 1 else "Retry both" if count == 2 else f"Retry all {count}"


def read_choices(loop, app_ids, again=False):
    """Buttons that read some of a loop's apps, or don't. `again` when they were tried before."""
    limits = loop.get("limits") or review_window()
    price = price_of(len(app_ids), limits)
    read = dict(choice("run", read_label(len(app_ids), again), price), loop_id=loop["id"], app_ids=app_ids,
                asked_ids=app_ids, offered_at=runs.now_utc().isoformat())
    return [read, choice("dismiss", "Not now")]


def offer_read(conn, loop_id, app_ids):
    loop, date = runs.require_loop(conn, loop_id), _next_date(conn, loop_id)
    text = "Added. Do you want me to read " + ("its" if len(app_ids) == 1 else "their") + " reviews now?"
    if date:
        text += f" The next scheduled run is on {date}."
    return assistant(text, choices=read_choices(loop, app_ids))


def still_read(conn, card):
    """What to say when a run going now still reads an app this card removed."""
    live = s.get_current_run(conn, card["loop_id"])
    going = {a["app_id"] for a in runs.app_rows(conn, live["run_id"])} if live and live["state"] in runs.LIVE else ()
    names = [a["name"] for a in card["remove"] if a["id"] in going]
    if names:
        return f"The run going now still includes {' and '.join(names)}. The next one won’t."


def _next_date(conn, loop_id):
    loop, = with_next_run([runs.require_loop(conn, loop_id)], conn)
    if loop["next_run_at"]:
        at = datetime.fromisoformat(loop["next_run_at"]).astimezone()
        return f"{at:%b} {at.day}"


REPEATS = {"weekly": "weekly runs", "biweekly": "runs every 2 weeks", "monthly": "monthly runs"}


def confirmation(conn, card):
    """What a card changed, for one that doesn't start a run. Added apps have a message of their own."""
    one, several = [], []
    if card["remove"]:
        names = [a["name"] for a in card["remove"]]
        names = (", ".join(names[:-1]) + " and " if names[1:] else "") + names[-1]
        one.append(f"Removed {names}")
        several.append(f"removed {names}")
    if card["new_name"]:
        one.append(f"Renamed to {card['new_name']}")
        several.append(f"renamed the watchlist to {card['new_name']}")
    if card["new_category"]:
        one.append(f"The category is now {card['new_category']}")
        several.append(f"changed the category to {card['new_category']}")
    if card["limits"]:
        cap, days = card["limits"]["max_reviews_per_app"], card["limits"]["max_age_days"]
        reads = f"{f'up to {cap}' if cap else 'all'} reviews per app from {f'the last {days} days' if days else 'any date'}"
        if countries_of(card["limits"]) != DEFAULT:
            reads += f", in {names_of(card['limits'])}"
        one.append(f"Saved. The next run reads {reads}")
        several.append(f"set the next run to read {reads}")
    if card["schedule"]:
        runs_ = REPEATS.get(card["schedule"])
        one.append(f"{runs_[0].upper()}{runs_[1:]} are on" if runs_ else "Scheduled runs are off")
        several.append(f"turned on {runs_}" if runs_ else "turned off scheduled runs")
    if not one:
        return ""
    text = one[0] if len(one) == 1 else ", ".join(several[:-1]) + " and " + several[-1]
    text = text[0].upper() + text[1:] + "."
    # The offer to read added apps names the date itself.
    date = card["schedule"] in REPEATS and not card["add"] and _next_date(conn, card["loop_id"])
    return text + (f" The next is on {date}." if date else "")


def use_choice(conn, chat, turn, item, price_usd):
    how = dict(trigger="chat", chat_id=chat["id"], card_id=item["action_id"], price_usd=price_usd)
    if item["kind"] in ("retry", "regroup"):
        parent = runs.row_for(conn, turn["run_id"])
        return runs.reserve(conn, parent["loop_id"], app_ids=item.get("app_ids"), retry_of=parent["run_id"],
                            regroup=item["kind"] == "regroup", **how)
    if item["kind"] == "run":
        return runs.reserve(conn, item["loop_id"], app_ids=item["app_ids"], **how)


def perform(conn, chat, i, item, action_id, payload):
    turn = chat["turns"][i]
    turns_on = starts_schedule(item) and schedule(runs.require_loop(conn, item["loop_id"])) == "off"
    price_usd = runs.shown_price(payload.get("price_usd")) if starts_run(item) or turns_on else None
    run_id = followup = None
    if "card_id" in item:
        if item["state"] == "loop_deleted":
            raise runs.Refused("loop_deleted", item["loop_id"])
        if item["state"] != "open":
            raise runs.Refused("card_not_open", item["loop_id"])
        if "limits" in payload:
            edit_limits(turn, item, payload["limits"])
        if turns_on and item["schedule_estimate_usd"] > price_usd:
            raise runs.Refused("price_changed", item["loop_id"], price_usd=item["schedule_estimate_usd"])
        settled_at = runs.now_utc().isoformat()
        run_id = approve(conn, chat, turn, item, price_usd)
        if item["state"] == "outdated":
            return None, False
        if item["kind"] == "change":
            if item["add"] and not run_id:
                followup = offer_read(conn, item["loop_id"], [a["id"] for a in item["add"]])
            said = [None if run_id else confirmation(conn, item), item["remove"] and still_read(conn, item)]
            if any(said):
                followup = followup or assistant("")
                followup["text"] = " ".join(filter(None, [*said, followup["text"]]))
        label = approve_label(item)
        for edit in turn.get("edits", []):
            if edit["loop_id"] == item["loop_id"]:
                edit["settled"] = {"as": "done", "at": settled_at}
    else:
        run_id = use_choice(conn, chat, turn, item, price_usd)
        for c in turn["choices"]:
            if c is item or turn["role"] != "result":
                c["used"] = c["clicked"] = True
        label = item["label"]
    chat["turns"].append(dict(kind="user", role="user", text=label, action_id=action_id))
    if run_id:
        chat["turns"].append(dict(role="run", run_id=run_id))
    if followup:
        chat["turns"].append(followup)
    s.save_chat(chat, True, conn)
    return run_id, item["kind"] == "reply"
