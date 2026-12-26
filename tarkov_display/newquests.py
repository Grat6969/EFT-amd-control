"""Quests the game has that tarkov.dev doesn't list yet.

After a patch it can take tarkov.dev days to add new quests. The ones here are
typed in from the game's own quest screen, and join tarkov.dev's list with the
same shape. Each one steps aside as soon as tarkov.dev has a quest of the same
name; what you'd ticked off then moves to their entry (see ``handover``).

Only what the quest screen shows is written down. Things it didn't show (a
kill count, rewards, requirements) are left out rather than guessed.

Traders, maps, extracts and items are named the way tarkov.dev names them and
looked up in its files, so spots and icons are theirs.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

PREFIX = "new-"  # ids of quests from here; the game's own are 24 hex digits
MS2000 = "5991b51486f77447b112d44f"

QUESTS = [
    {   # Update 1.4.0.0 (26 December 2026)
        "id": "new-no-one-walks-away",
        "name": "No One Walks Away from This Business",
        "trader": "ragman",
        "objectives": [
            {"type": "mark", "description": "Mark the Trailer Park extract with an MS2000 Marker on Customs",
             "map": "customs", "extract": "Trailer Park", "markerItem": MS2000},
            {"type": "mark", "description": "Mark the Road to Customs extract with an MS2000 Marker on Shoreline",
             "map": "shoreline", "extract": "Road to Customs", "markerItem": MS2000},
            # Ragman says the thieves are hiding near Sanitar, so Shoreline.
            {"type": "findQuestItem", "description": "Locate and obtain Ragman's case marked by the GPS",
             "map": "shoreline", "questItem": "Ragman's case"},
            {"type": "giveQuestItem", "description": "Hand over the case", "questItem": "Ragman's case"},
            {"type": "shoot", "description": "Eliminate Scavs at the cottage village and Health Resort on Shoreline",
             "map": "shoreline", "targetNames": ["Scav"], "shotType": "kill"},
        ],
    },
]


def _plain(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _objective_id(quest: dict, index: int) -> str:
    return f"{quest['id']}-{index + 1}"


def _named(records: dict, normalized: str) -> Optional[str]:
    return next((k for k, r in records.items() if isinstance(r, dict) and r.get("normalizedName") == normalized), None)


def _extract_zone(src, map_id: str, name: str) -> Optional[dict]:
    """An extract's spot, as an objective's zone."""
    for x in (src.map_index.get(map_id) or {}).get("extracts") or []:
        if isinstance(x, dict) and _plain(x.get("name")) == _plain(name) and isinstance(x.get("position"), dict):
            return {"id": x.get("id"), "map": map_id, "name": x.get("name"), "position": x["position"]}
    return None


def raw_tasks(src, quests: Iterable[dict] = None) -> List[dict]:
    """The quests tarkov.dev is missing, laid out like its task file (ids for
    traders, maps and items). ``src`` is a staticapi.Source."""
    listed = {_plain(t.get("name")) for t in src.task_index.values() if isinstance(t, dict)}
    out = []
    for q in QUESTS if quests is None else quests:
        trader = _named(src.traders, q["trader"])
        if _plain(q["name"]) in listed or not trader:
            continue
        objectives = []
        for i, o in enumerate(q["objectives"]):
            raw = {k: v for k, v in o.items() if k not in ("map", "extract", "questItem")}
            raw["id"] = _objective_id(q, i)
            map_id = _named(src.map_index, o["map"]) if o.get("map") else None
            raw["maps"] = [map_id] if map_id else []
            zone = _extract_zone(src, map_id, o["extract"]) if map_id and o.get("extract") else None
            if zone:
                raw["zones"] = [zone]
            objectives.append(raw)
        out.append({"id": q["id"], "name": q["name"], "normalizedName": _plain(q["name"]).replace(" ", "-"),
                    "trader": trader, "minPlayerLevel": q.get("minPlayerLevel"), "kappaRequired": False,
                    "lightkeeperRequired": False, "factionName": "Any", "objectives": objectives})
    return out


def quest_items(quests: Iterable[dict] = None) -> Dict[str, dict]:
    """Objective id -> its quest item, which tarkov.dev has no entry for either."""
    return {_objective_id(q, i): {"id": PREFIX + _plain(o["questItem"]).replace(" ", "-"), "name": o["questItem"],
                                  "shortName": o["questItem"], "iconLink": None}
            for q in (QUESTS if quests is None else quests) for i, o in enumerate(q["objectives"]) if o.get("questItem")}


def handover(tasks: Iterable[dict], quests: Iterable[dict] = None) -> Dict[str, str]:
    """Ids from here -> tarkov.dev's, for quests and quest parts it now has."""
    theirs = {_plain(t.get("name")): t for t in tasks or []
              if isinstance(t, dict) and t.get("id") and not str(t["id"]).startswith(PREFIX)}
    out = {}
    for q in QUESTS if quests is None else quests:
        task = theirs.get(_plain(q["name"]))
        if not task:
            continue
        out[q["id"]] = task["id"]
        parts = {_plain(o.get("description")): o["id"] for o in task.get("objectives") or []
                 if isinstance(o, dict) and o.get("id")}
        for i, o in enumerate(q["objectives"]):
            if _plain(o["description"]) in parts:
                out[_objective_id(q, i)] = parts[_plain(o["description"])]
    return out
