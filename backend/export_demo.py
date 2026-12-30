"""Save the watchlists in ideas.db as the files the demo shows.

    python -m backend.export_demo

The demo (NEXT_PUBLIC_DEMO=1) has no server: frontend/lib/demo/server.ts answers
from these files. Everything is read through the API, so a file holds exactly
what the app would get. Reads only: nothing is run, and no key is needed.
"""
import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api import app

OUT = Path(__file__).parent.parent / "frontend" / "public" / "demo"

# The order the demo lists them in. One that isn't here goes last.
ORDER = ["Counting calories", "Home cooking", "Plant care", "Weather", "Budgeting"]

# Reviews are public, but people sometimes leave their contact details in one.
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
DATE = r"\d{1,4}[./-]\d{1,2}[./-]\d{2,4}(?!\d)"
PHONE = re.compile(r"(?<![\w.])(?!" + DATE + r")\+?\d[\d\s().-]{8,}\d(?!\w)")
# "Kind regards, First Last" at the end of a review.
SIGNED = re.compile(r"((?i:regards|\bgr|groet|groeten|grüße|grüßen|cordialement|saludos)[,.!]?\s+)[A-Z][\w'-]+(?: [A-Z][\w'-]+){0,2}[.!]?\s*$")
WRITTEN_BY_PEOPLE = {"title", "body", "text", "named"}


def without_contacts(value, key=None):
    """`value` with email addresses, phone numbers and signatures in reviews taken out."""
    if isinstance(value, dict):
        return {k: without_contacts(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [without_contacts(v, key) for v in value]
    if isinstance(value, str) and key in WRITTEN_BY_PEOPLE:
        return SIGNED.sub(r"\1[name]", PHONE.sub("[phone number]", EMAIL.sub("[email address]", value)))
    return value


def renamed(chat: dict) -> dict:
    """Older chats say "loop", which the app has called a watchlist since."""
    def fix(text):
        return re.sub(r"\bloop\b", "watchlist", text)
    turns = [{**t, "text": fix(t["text"])} if t.get("text") else t for t in chat["turns"]]
    return {**chat, "title": fix(chat["title"]), "turns": turns, "unread": False}


def in_order(loops: list[dict]) -> list[dict]:
    return sorted(loops, key=lambda l: ORDER.index(l["name"]) if l["name"] in ORDER else len(ORDER))


# What the server keeps in a turn for itself.
PRIVATE_TURN = {"kind", "turn_id", "checked", "plan", "edits"}


def without_app_checks(activity):
    """Why a suggested app wasn't queued is a note for whoever runs the agent."""
    for run in activity["runs"]:
        run["log_lines"] = [line for line in run["log_lines"] if not line.startswith("Didn't queue")]
    return activity


def main() -> None:
    client = TestClient(app)  # Not as a context manager, so the scheduler stays off.

    def get(path):
        res = client.get(f"/api{path}")
        res.raise_for_status()
        return res.json()

    def save(name, data):
        path = OUT / f"{name}.json"
        path.write_text(json.dumps(without_contacts(data), ensure_ascii=False, separators=(",", ":")) + "\n")
        print(f"{path.name}: {path.stat().st_size // 1000} kB")

    if get("/runs/live")["run"]:
        raise SystemExit("A run is going. Export once it's over.")

    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    loops = in_order(get("/loops"))
    for loop in loops:
        i = loop["id"]
        save(str(i), {
            # A visitor sees them all as read: nothing is new to someone who just arrived.
            "findings": [{**f, "is_new": False} for f in get(f"/people?loop_id={i}")],
            "charts": get(f"/charts?loop_id={i}"),
            "activity": without_app_checks(get(f"/activity?loop_id={i}")),
            "runs": get(f"/loops/{i}/runs")["runs"],
            "grouping": get(f"/grouping?loop_id={i}"),
            "apps": get(f"/apps/status?loop_id={i}"),
            "suggested": get(f"/apps/suggested?loop_id={i}"),
        })
        # The rest of it is the agent's own notes.
        loop["agent_state"] = {k: v for k, v in loop["agent_state"].items() if k == "apps_to_try_next"}
        loop["unread"] = False
    chats = [renamed(c) for c in get("/chats")]
    for chat in chats:
        chat["turns"] = [{k: v for k, v in t.items() if k not in PRIVATE_TURN} for t in chat["turns"]]
    save("base", {"loops": loops, "chats": chats, "defaults": get("/loops/defaults")})


if __name__ == "__main__":
    main()
