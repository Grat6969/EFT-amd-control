"""Which part of a quest you just did, from where you took a screenshot.

Tarkov's logs say when you start, fail or finish a quest, and nothing when you
finish one part of it. But every screenshot's file name holds your position
(see screenshots.py), and tarkov.dev knows where each part is done: a
screenshot taken on the spot says which one you've just done.

Only quests you're on count, and only parts done by being somewhere: going to
a place, marking or placing something, picking up a quest item, using an item.
Kills, finds and hand-ins can't be told from where you stand.

When two quests have a part right where you are, it doesn't guess: those come
back as unsure, for you to pick.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Optional, Set, Tuple

AT_A_PLACE = {"visit", "mark", "plantItem", "plantQuestItem", "findQuestItem", "useItem"}
REACH = 3.0        # metres outside a spot's area (or from it, when it has none) that still count as being there
STEP = 1.0         # ... for a place you only have to go to: the game counts you as soon as you're inside
CLIMB = 2.0        # metres above or below a spot; the next floor is further than that
AREA_CLIMB = 1.5   # ... above or below an area whose top and bottom are known
WIDE = 40.0        # being somewhere in an area wider than this doesn't say you've done something there (firing a flare)
APART = 1.5        # to be the one you mean, a spot has to be this much nearer than the next one
SAME_PLACE = 1.0   # spots this close together are one place
ONE_RAID = re.compile(r"\bin (?:one|a single) raid\b", re.IGNORECASE)


@dataclass(frozen=True)
class Hit:
    """One part of a quest with a spot where you are."""
    quest: str        # quest id
    name: str         # quest name
    part: str         # objective id
    text: str
    kind: str         # objective type
    distance: float   # metres from you to the spot (0 = inside its area)
    place: Tuple[float, float]  # the spot's x and z, which also tells one spot of a part from another
    have: int         # how far along the part was
    after: int        # ... and is now
    target: int

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "place"}


def quests_on(progress: dict) -> Set[str]:
    """Quests you've taken in game (from the logs) or pinned for the next raid."""
    on = set(progress.get("accepted") or []) | set(progress.get("pinned") or [])
    return on - set(progress.get("tasks") or []) - set(progress.get("failed") or [])


def _base(normalized_name: Optional[str]) -> str:
    name = normalized_name or ""
    name = name[len("night-"):] if name.startswith("night-") else name
    return name[:-len("-21")] if name.endswith("-21") else name


def same_ground(maps: Iterable[dict], map_id: Optional[str]) -> Set[str]:
    """The map's id, and those of its other versions: Factory at night and
    Ground Zero for level 21+ are the same places."""
    maps = [m for m in maps or [] if isinstance(m, dict) and m.get("id")]
    here = next((m for m in maps if m["id"] == map_id), None)
    if not here:
        return {map_id} if map_id else set()
    return {m["id"] for m in maps if _base(m.get("normalizedName")) == _base(here.get("normalizedName"))}


# -- geometry (x and z are the ground, y is height; metres) -------------------------------------

def _inside(x: float, z: float, outline: List[dict]) -> bool:
    inside = False
    for a, b in zip(outline, outline[1:] + outline[:1]):
        if (a["z"] > z) != (b["z"] > z) and x < (b["x"] - a["x"]) * (z - a["z"]) / (b["z"] - a["z"]) + a["x"]:
            inside = not inside
    return inside


def _to_edge(x: float, z: float, outline: List[dict]) -> float:
    best = math.inf
    for a, b in zip(outline, outline[1:] + outline[:1]):
        dx, dz = b["x"] - a["x"], b["z"] - a["z"]
        length = dx * dx + dz * dz
        t = 0.0 if not length else max(0.0, min(1.0, ((x - a["x"]) * dx + (z - a["z"]) * dz) / length))
        best = min(best, math.hypot(x - a["x"] - t * dx, z - a["z"] - t * dz))
    return best


def _across(outline: List[dict]) -> float:
    return max((math.hypot(a["x"] - b["x"], a["z"] - b["z"]) for a in outline for b in outline), default=0.0)


def _off(spot: dict, pos: dict) -> Tuple[float, float, bool]:
    """How far you are outside a spot: over the ground, and up or down. The
    last value says whether the spot is an area with a known top and bottom."""
    at = spot["position"]
    outline = [p for p in spot.get("outline") or [] if "x" in p and "z" in p]
    if len(outline) >= 3:
        flat = 0.0 if _inside(pos["x"], pos["z"], outline) else _to_edge(pos["x"], pos["z"], outline)
    else:
        flat = math.hypot(pos["x"] - at["x"], pos["z"] - at["z"])
    low, high = spot.get("bottom"), spot.get("top")
    area = low is not None and high is not None and high > low
    if not area:
        low = high = at.get("y", pos["y"])
    return flat, max(low - pos["y"], pos["y"] - high, 0.0), area


def _spots(objective: dict, map_ids: Optional[Set[str]] = None) -> List[dict]:
    """An objective's places: its zones, and where its quest item can be."""
    def here(entry: dict) -> bool:
        return map_ids is None or _map(entry) in map_ids

    zones = [z for z in objective.get("zones") or [] if isinstance(z, dict) and z.get("position") and here(z)]
    items = [{"map": loc.get("map"), "position": p} for loc in objective.get("possibleLocations") or []
             if isinstance(loc, dict) and here(loc) for p in loc.get("positions") or [] if isinstance(p, dict)]
    return [s for s in zones + items if "x" in s["position"] and "z" in s["position"]]


def _map(spot: dict) -> Optional[str]:
    return (spot.get("map") or {}).get("id")


def _place(spot: dict) -> Tuple[float, float]:
    return round(spot["position"]["x"], 1), round(spot["position"]["z"], 1)


# -- which part it was ----------------------------------------------------------------------------

def _hit(task: dict, o: dict, map_ids: Set[str], pos: dict, have: int, used: List[tuple]) -> Optional[Hit]:
    """The nearest of an objective's spots you're standing on, if any."""
    target = max(1, int(o.get("count") or 1))
    best = None
    for spot in _spots(o, map_ids):
        if _place(spot) in used or (o["type"] != "visit" and _across(spot.get("outline") or []) > WIDE):
            continue
        flat, climb, area = _off(spot, pos)
        if flat > (STEP if o["type"] == "visit" and spot.get("outline") else REACH) or climb > (AREA_CLIMB if area else CLIMB):
            continue
        middle = math.hypot(pos["x"] - spot["position"]["x"], pos["z"] - spot["position"]["z"])
        order = (math.hypot(flat, climb), middle)
        if best is None or order < best[0]:
            best = (order, spot)
    if best is None:
        return None
    # "Mark 3 of these", with several places to do it: one for each. One place: all of them.
    after = have + 1 if target > 1 and len({_place(s) for s in _spots(o)}) > 1 else target
    return Hit(task["id"], task.get("name") or "", o["id"], o.get("description") or "", o["type"], round(best[0][0], 1),
               _place(best[1]), have, after, target)


def unfinished_in_one_raid(tasks: Iterable[dict], progress: dict) -> Dict[str, List[str]]:
    """{quest id: objective ids} where some, but not all, of a quest's "(in one
    raid)" parts are ticked. A new raid starts those from nothing."""
    counts, finished = progress.get("objectives") or {}, set(progress.get("tasks") or [])
    out = {}
    for task in tasks or []:
        if not isinstance(task, dict) or task.get("id") in finished:
            continue
        parts = [o for o in task.get("objectives") or [] if isinstance(o, dict) and o.get("id")
                 and not o.get("optional") and ONE_RAID.search(o.get("description") or "")]
        begun = [o["id"] for o in parts if counts.get(o["id"])]
        if begun and any((counts.get(o["id"]) or 0) < max(1, int(o.get("count") or 1)) for o in parts):
            out[task["id"]] = begun
    return out


def _far(a: Hit, b: Hit) -> float:
    return math.hypot(a.place[0] - b.place[0], a.place[1] - b.place[1])


def check(tasks: Iterable[dict], progress: dict, map_ids: Set[str], pos: dict,
          used: Optional[Dict[str, List[tuple]]] = None) -> Tuple[List[Hit], List[Hit]]:
    """(done, unsure) for a screenshot taken at ``pos`` on one of ``map_ids``.
    ``used``: the places of each objective that already counted."""
    on, counts = quests_on(progress), progress.get("objectives") or {}
    hits: List[Hit] = []
    for task in tasks or []:
        if not isinstance(task, dict) or task.get("id") not in on:
            continue
        for o in task.get("objectives") or []:
            if not isinstance(o, dict) or not o.get("id") or o.get("type") not in AT_A_PLACE:
                continue
            have = int(counts.get(o["id"]) or 0)
            if have < max(1, int(o.get("count") or 1)):
                hit = _hit(task, o, map_ids, pos, have, (used or {}).get(o["id"]) or [])
                if hit:
                    hits.append(hit)
    # Going somewhere is done by being there, whatever else is there.
    done = [h for h in hits if h.kind == "visit"]
    rest = sorted((h for h in hits if h.kind != "visit"),
                  key=lambda h: (h.distance, math.hypot(pos["x"] - h.place[0], pos["z"] - h.place[1])))
    if not rest:
        return done, []
    first = rest[0]
    near = [h for h in rest if h.distance - first.distance < APART]
    if any(h.quest != first.quest for h in near):
        return done, near
    # One quest's parts: all that are done at this very place, and the nearest
    # of each other kind (pick something up, then place something next to it).
    kinds: Set[str] = {first.kind}
    for h in near:
        if _far(h, first) <= SAME_PLACE or h.kind not in kinds:
            done.append(h)
            kinds.add(h.kind)
    return done, []
