"""How a set of graded findings, or grid rows, matches the answer key.

A grades file maps each unit (a finding, or once findings are grouped, an
Opportunity) to a key opportunity ("F1"...), a stay-low item ("FL-privacy"...),
"other" (a real but small request the key doesn't list) or "zero" (should have
been filtered). Free: no Claude calls.

  python -m evals.key_report evals/answer_key/grades_oct2.json [--split dev|holdout|all]

Grades file: {"key_file": "key_v1.json", "unit": "finding" | "opportunity",
  "grades": {unit_id: {"app": name | "apps": [names], "score": n, "maps_to": id,
                       "person_named": bool (key items only, optional)}}}
For opportunities, "score" is the grid's 0-5 display score. The cutoffs mean the same on both
scales (top tier >= 3, key 4s hit >= 4) because display 5 only ever comes from an underlying 4
seen in 2+ apps.
Units scored 0 are hidden in the product, so report() skips them: they count nowhere (not found,
not top tier, not zeros through).
"""
import argparse
import json
import re
from pathlib import Path


def _in_split(apps: list[str], holdout: set[str], split: str) -> list[str]:
    if split == "dev":
        return [a for a in apps if a not in holdout]
    if split == "holdout":
        return [a for a in apps if a in holdout]
    return list(apps)


STAY_LOW = re.compile(r"^[A-Z]L-")


def _validate(key: dict, grades: dict) -> None:
    """Raise one ValueError listing every typo in the grades file, so a bad grade can't move a gate number."""
    names = key.get("app_names", {})
    short = set(names.values())
    problems = []
    for unit_id, g in grades["grades"].items():
        if "apps" in g:
            apps = g["apps"]
            if not isinstance(apps, list) or not apps or not all(isinstance(a, str) for a in apps):
                problems.append(f'{unit_id}: "apps" must be a non-empty list of strings, got {apps!r}')
                apps = []
        elif isinstance(g.get("app"), str):
            apps = [g["app"]]
        else:
            problems.append(f'{unit_id}: needs "app" (a string) or "apps" (a list), got app={g.get("app")!r}')
            apps = []
        if short:
            for a in apps:
                if names.get(a, a) not in short:
                    problems.append(f"{unit_id}: unknown app {a!r}")
        maps_to = g.get("maps_to")
        if not (isinstance(maps_to, str)
                and (maps_to in key["items"] or maps_to in ("other", "zero") or STAY_LOW.match(maps_to))):
            problems.append(f"{unit_id}: maps_to {maps_to!r} is not a key id, other, zero or a stay-low label")
        score = g.get("score")
        if not isinstance(score, int) or isinstance(score, bool):
            problems.append(f"{unit_id}: score must be an int, got {score!r}")
        if "person_named" in g and not isinstance(g["person_named"], bool):
            problems.append(f"{unit_id}: person_named must be true or false, got {g['person_named']!r}")
    if problems:
        raise ValueError("bad grades file:\n  " + "\n  ".join(problems))


def report(key: dict, grades: dict, split: str = "all") -> dict:
    _validate(key, grades)
    holdout = set(key.get("holdout_apps", []))
    short = key.get("app_names", {})
    units = []
    for unit_id, g in grades["grades"].items():
        if g["score"] == 0:
            continue
        apps = [short.get(a, a) for a in (g.get("apps") or [g["app"]])]
        apps = _in_split(apps, holdout, split)
        if apps:
            units.append({"id": unit_id, "apps": apps, "score": g["score"], "maps_to": g["maps_to"],
                          "person_named": g.get("person_named")})
    items = {}
    for key_id, item in key["items"].items():
        apps = _in_split(item["apps"], holdout, split)
        if not apps:
            continue
        mine = [u for u in units if u["maps_to"] == key_id]
        covered = {a for u in mine for a in u["apps"]} & set(apps)
        items[key_id] = {"name": item["name"], "key_score": item["score"], "units": len(mine),
                         "apps_covered": len(covered), "apps_total": len(apps),
                         "best": max((u["score"] for u in mine), default=None)}
    top = [u for u in units if u["score"] >= 3]
    named = [u for u in units if u["maps_to"] in key["items"] and u["person_named"] is not None]
    return {
        "split": split,
        "units": len(units),
        "items": items,
        "one_unit": [k for k, v in items.items() if v["units"] == 1],
        "many_units": [k for k, v in items.items() if v["units"] >= 2],
        "missed": [k for k, v in items.items() if v["units"] == 0],
        "app_coverage": [sum(v["apps_covered"] for v in items.values()),
                         sum(v["apps_total"] for v in items.values())],
        "fours": [k for k, v in items.items() if v["key_score"] == 4],
        "fours_hit": [k for k, v in items.items() if v["key_score"] == 4 and (v["best"] or 0) >= 4],
        "top_tier": len(top),
        "top_tier_wrong": [u["id"] for u in top if u["maps_to"] not in key["items"]],
        "top_tier_items": sorted({u["maps_to"] for u in top if u["maps_to"] in key["items"]}),
        "zeros": [u["id"] for u in units if u["maps_to"] == "zero"],
        "person_named": [sum(1 for u in named if u["person_named"]), len(named)],
    }


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError(f"duplicate key {k!r} in JSON (the later one would silently replace the earlier)")
        seen.add(k)
    return dict(pairs)


def _load_json(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(), object_pairs_hook=_no_duplicate_keys)
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from e


def load_grades(path: Path) -> tuple[dict, dict]:
    grades = _load_json(path)
    key = _load_json(Path(path).parent / grades["key_file"])
    return key, grades


def print_report(r: dict) -> None:
    n = len(r["items"])
    print(f"Split: {r['split']} ({r['units']} graded units, {n} key opportunities)")
    print(f"  One unit:       {len(r['one_unit'])} of {n}  {r['one_unit']}")
    print(f"  Split (2+):     {len(r['many_units'])} of {n}  {r['many_units']}")
    print(f"  Missed:         {len(r['missed'])} of {n}  {r['missed']}")
    print(f"  App coverage:   {r['app_coverage'][0]} of {r['app_coverage'][1]}")
    print(f"  Key 4s at 4+:   {len(r['fours_hit'])} of {len(r['fours'])}  {r['fours_hit']}")
    print(f"  Top tier (3+):  {r['top_tier']} units covering {len(r['top_tier_items'])} key opportunities; "
          f"{len(r['top_tier_wrong'])} wrong {r['top_tier_wrong']}")
    print(f"  Zeros through:  {len(r['zeros'])} {r['zeros']}")
    print(f"  Named after the person: {r['person_named'][0]} of {r['person_named'][1]}")
    for k, v in r["items"].items():
        print(f"    {k} (key {v['key_score']}): {v['units']} units, "
              f"apps {v['apps_covered']}/{v['apps_total']}, best {v['best']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("grades")
    parser.add_argument("--split", choices=["dev", "holdout", "all"], default="all")
    args = parser.parse_args()
    key, grades = load_grades(Path(args.grades))
    print_report(report(key, grades, args.split))
