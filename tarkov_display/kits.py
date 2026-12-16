"""Your usual kit, worked out over many raids.

Two sources feed it:

* **Profile snapshots of the kit you brought in.** tarkov.dev only fetches a
  fresh copy of your public profile when someone opens your page on its
  site, and each copy is stamped with when it was taken (``updated``). The
  game locks your kit when you press Ready and only writes the raid's
  results when it ends, so a copy taken between queueing and the end of a
  PMC raid shows exactly what you brought, whether you survive or die. Only
  those copies are kept: one per raid (see ``RaidWindows``). Copies taken
  in your stash show what you came out with (loot included, nothing after a
  death), so they're ignored. A kit only counts once you've brought it two
  raids in a row, and each snapshot counts as one raid (see ``weights``).
* **Loadout screenshots** (Ctrl+Alt+L): a picture of your gear screen, kept
  as a JPEG with the time and, once you load in, the raid's map. RaidReady
  doesn't read the pictures; Claude does, when you ask (see cloudsync.py).

Snapshots are sorted into kinds of kit (full, light, bolt-action, pistol,
melee) from what's on the PMC, and averaged separately, so a run of
bolt-action raids for a quest doesn't become "your usual kit".

Everything stays in RaidReady's settings folder; the newest screenshots are
kept and older ones deleted (Settings decides how many).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Dict, Iterable, List, Optional

from .playerprofile import SLOT_NAMES

log = logging.getLogger(__name__)

MAX_SAMPLES = 1000      # about 2 MB of history at most
MAX_WINDOWS = 50        # recent queues and raids kept to sort profile copies by
# Samples saved before v1.18 were read after raids (the kit you came out
# with), so they're kept in the file but not counted.
IN_RAID = "raid"
SHOT_RAID_WINDOW = 45 * 60  # a screenshot this long before loading in belongs to that raid
SHOT_NAME = re.compile(r"^loadout_\d{4}-\d{2}-\d{2}_\d{6}(?:_\d+)?\.(?:jpg|png)$")


def _atomic_write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _signature(kit: dict) -> tuple:
    ids = []
    for group in ("weapons", "gear"):
        for e in kit.get(group) or []:
            ids.append(str(e.get("id")))
            ids += sorted(str(p.get("id")) for p in e.get("parts") or [])
            if e.get("ammo"):
                ids.append(str(e["ammo"].get("id")))
    return tuple(ids)


def kit_value(kit: dict, prices: Optional[Dict[str, float]]) -> Optional[int]:
    """Flea value of the weapons, attachments and gear (ammo left out)."""
    if not prices:
        return None
    total, known = 0, 0
    for group in ("weapons", "gear"):
        for e in kit.get(group) or []:
            for it in [e, *(e.get("parts") or [])]:
                price = prices.get(it.get("id"))
                if isinstance(price, (int, float)) and price > 0:
                    total += price
                    known += 1
    return int(total) if known else None


def _seconds(stamp) -> Optional[float]:
    """tarkov.dev's ``updated`` stamp in seconds (it may come in milliseconds)."""
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or stamp <= 0:
        return None
    return stamp / 1000.0 if stamp > 1e11 else float(stamp)


class KitHistory:
    """Snapshots of the kit you brought into PMC raids, one file per game mode.

    It also keeps your recent raid windows: each opens when you queue (press
    Ready), is confirmed as a PMC raid when you load in (or dropped if it's
    a Scav raid or you backed out) and closes when the raid ends. A profile
    copy counts only if tarkov.dev took it inside a PMC raid's window."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        data = _read(path, {})
        samples = data.get("samples") if isinstance(data, dict) else None
        windows = data.get("windows") if isinstance(data, dict) else None
        self.samples: List[dict] = [s for s in samples or [] if isinstance(s, dict) and isinstance(s.get("loadout"), dict)]
        self.windows: List[dict] = [w for w in windows or [] if isinstance(w, dict) and isinstance(w.get("start"), (int, float))]

    # -- raid windows ------------------------------------------------------

    def queued(self, now: Optional[float] = None) -> None:
        """You pressed Ready: a new window. An earlier one never loaded into
        (you backed out) is dropped, with any copy taken in it."""
        now = time.time() if now is None else now
        with self.lock:
            self._drop_unconfirmed()
            self.windows.append({"start": now, "end": None, "pmc": None})
            del self.windows[:-MAX_WINDOWS]
            self._save()

    def loaded(self, scav: bool, now: Optional[float] = None) -> None:
        """You loaded into a raid. A Scav raid drops the window; a PMC raid
        confirms it (or opens one now, if RaidReady missed the queue)."""
        now = time.time() if now is None else now
        with self.lock:
            w = self._open()
            if scav:
                if w:
                    self._drop(w)
                self._save()
                return
            if not w:
                w = {"start": now, "end": None, "pmc": None}
                self.windows.append(w)
                del self.windows[:-MAX_WINDOWS]
            w["pmc"] = True
            for s in self.samples:
                if s.get("phase") == "pending" and s.get("window") == w["start"]:
                    s["phase"] = IN_RAID
            self._save()

    def ended(self, now: Optional[float] = None) -> bool:
        """The raid ended. True if the kit for it was logged."""
        now = time.time() if now is None else now
        with self.lock:
            w = self._open()
            if not w:
                return False
            if not w.get("pmc"):
                self._drop(w)
                self._save()
                return False
            w["end"] = now
            self._save()
            return any(s.get("window") == w["start"] and s.get("phase") == IN_RAID for s in self.samples)

    def in_raid(self) -> bool:
        """Queued for or in a PMC raid (one not known to be a Scav raid)."""
        with self.lock:
            return self._open() is not None

    def logged_this_raid(self) -> bool:
        with self.lock:
            w = self._open()
            return bool(w) and any(s.get("window") == w["start"] for s in self.samples)

    def _open(self) -> Optional[dict]:
        w = self.windows[-1] if self.windows else None
        return w if w and w.get("end") is None else None

    def _drop(self, w: dict) -> None:
        self.windows = [x for x in self.windows if x is not w]
        self.samples = [s for s in self.samples if not (s.get("phase") == "pending" and s.get("window") == w["start"])]

    def _drop_unconfirmed(self) -> None:
        w = self._open()
        if w and not w.get("pmc"):
            self._drop(w)
        elif w:  # a PMC raid whose end RaidReady missed (the game crashed, say)
            w["end"] = w["start"] + 3 * 3600

    def window_for(self, taken: Optional[float]) -> Optional[dict]:
        """The raid window tarkov.dev's copy was taken in, if any."""
        if taken is None:
            return None
        for w in reversed(self.windows):
            end = w.get("end")
            if w["start"] <= taken and (end is None or taken <= end):
                return w
        return None

    # -- snapshots ---------------------------------------------------------

    def record(self, cached: Optional[dict], prices: Optional[Dict[str, float]] = None,
               kinds: Optional[Dict[str, str]] = None) -> bool:
        """Keep the kit from a profile fetch (``ProfileStore.fetch``'s result)
        if tarkov.dev took that copy while you were queued for or in a PMC
        raid, and it's the first one for that raid. True when it was kept."""
        p = (cached or {}).get("profile") or {}
        kit = p.get("loadout") or {}
        if not kit.get("weapons") and not kit.get("gear"):
            return False
        taken = _seconds(p.get("updated"))
        raids = (p.get("pmc") or {}).get("raids")
        with self.lock:
            w = self.window_for(taken)
            if not w or any(s.get("window") == w["start"] for s in self.samples):
                return False
            for wp in kit.get("weapons") or []:  # kept, so the kind of kit is known even without tarkov.dev's data
                if (kinds or {}).get(str(wp.get("id"))):
                    wp["kind"] = kinds[str(wp["id"])]
            self.samples.append({
                "time": taken,
                "updated": p.get("updated"),
                "window": w["start"],
                "phase": IN_RAID if w.get("pmc") else "pending",
                "raids": raids if isinstance(raids, int) else None,
                "loadout": kit,
                "value": kit_value(kit, prices),
                "type": kit_type(kit, kinds),
            })
            del self.samples[:-MAX_SAMPLES]
            self._save()
        return True

    def _save(self) -> None:
        _atomic_write(self.path, {"version": 2, "samples": self.samples, "windows": self.windows})

    def snapshot(self) -> List[dict]:
        """The kits you brought into PMC raids (older after-raid samples left out)."""
        with self.lock:
            return [s for s in self.samples if s.get("phase") == IN_RAID]


def _core(kit: dict, kinds: Optional[Dict[str, str]] = None) -> tuple:
    """What makes a kit "the same kit": its kind, main weapon and body armor.
    Swapping ammo, a scope or a backpack doesn't make it a different kit."""
    main = _main_weapon(kit)
    gear = {g.get("slot"): g for g in kit.get("gear") or []}
    armor = gear.get("ArmorVest")
    rig = gear.get("TacticalVest")
    if not armor and rig and any(PLATE_SLOT.search(str(p.get("slot") or "")) for p in rig.get("parts") or []):
        armor = rig
    return (kit_type(kit, kinds), main.get("id") if main else None, armor.get("id") if armor else None)


def _back_to_back(a: dict, b: dict, kinds: Optional[Dict[str, str]]) -> bool:
    """The same kit in two raids in a row (raid counts one apart; when a
    count is missing, two snapshots in a row)."""
    if _core(a.get("loadout") or {}, kinds) != _core(b.get("loadout") or {}, kinds):
        return False
    ra, rb = a.get("raids"), b.get("raids")
    return rb - ra == 1 if isinstance(ra, int) and isinstance(rb, int) else True


def weights(samples: List[dict], kinds: Optional[Dict[str, str]] = None) -> List[int]:
    """1 for a snapshot that counts, 0 for one that doesn't. A kit counts
    only once you've worn it two raids in a row: a snapshot counts when the
    one before or after it is the same kit, one raid apart. Each counts as
    one raid, however many raids went by without tarkov.dev being updated,
    so a forgotten update is never counted several times."""
    n = len(samples)
    pair = [_back_to_back(samples[i], samples[i + 1], kinds) for i in range(n - 1)]
    return [1 if (i > 0 and pair[i - 1]) or (i < n - 1 and pair[i]) else 0 for i in range(n)]


def _share(counter: Counter, total: int, top: int = 3) -> List[dict]:
    return [{"name": name, "share": round(n / total, 2)} for name, n in counter.most_common(top)] if total else []


# -- kinds of kit ------------------------------------------------------------------------
#
# A pistol run, a bolt-action run for a quest like Shooter Born in Heaven and
# a full kit are different raids; one average over all of them would say
# you usually bring something you only took once for a quest. So each
# snapshot is sorted by what's on it, with nothing for you to tag:
#
# * bolt:   a bolt-action rifle in either primary slot (quest runs, mostly)
# * pistol: no primary, just a pistol
# * full:   a primary that isn't a bolt-action, and armor (a vest, or plates in the rig)
# * light:  a primary but no armor
# * other:  nothing to shoot with (melee runs)

KIT_TYPES = ("full", "light", "bolt", "pistol", "other")
KIT_LABELS = {"full": "Full kit", "light": "Light kit (gun, no armor)", "bolt": "Bolt-action runs",
              "pistol": "Pistol runs", "other": "Melee or no weapon"}
PRIMARY_SLOTS = ("FirstPrimaryWeapon", "SecondPrimaryWeapon")
PLATE_SLOT = re.compile(r"plate", re.IGNORECASE)
# Used only until tarkov.dev's item categories are loaded (see
# staticapi.weapon_kinds), or for a gun they don't know.
BOLT_NAMES = re.compile(r"mosin|sv-98|\bm700\b|t-5000|dvl-10|axmc|vpo-215|mk-18 mj|sako trg|\bm24\b", re.IGNORECASE)


def weapon_kind(weapon: dict, kinds: Optional[Dict[str, str]] = None) -> str:
    """"bolt", "pistol" or "gun"."""
    kind = (kinds or {}).get(str(weapon.get("id"))) or weapon.get("kind")
    if kind in ("bolt", "pistol", "gun"):
        return kind
    if weapon.get("slot") == "Holster":
        return "pistol"
    return "bolt" if BOLT_NAMES.search(str(weapon.get("name") or "")) else "gun"


def kit_type(kit: dict, kinds: Optional[Dict[str, str]] = None) -> str:
    weapons = kit.get("weapons") or []
    primaries = [w for w in weapons if w.get("slot") in PRIMARY_SLOTS]
    if any(weapon_kind(w, kinds) == "bolt" for w in primaries):
        return "bolt"
    if not primaries:
        return "pistol" if any(w.get("slot") == "Holster" for w in weapons) else "other"
    gear = kit.get("gear") or []
    armored = any(g.get("slot") == "ArmorVest" for g in gear) or any(
        PLATE_SLOT.search(str(p.get("slot") or "")) for g in gear for p in g.get("parts") or [])
    return "full" if armored else "light"


def _main_weapon(kit: dict) -> Optional[dict]:
    weapons = kit.get("weapons") or []
    return next((x for x in weapons if x.get("slot") == "FirstPrimaryWeapon"), None) \
        or next((x for x in weapons if x.get("slot") == "SecondPrimaryWeapon"), None) \
        or next(iter(weapons), None)


def _summary(pairs: List[tuple], total: int) -> dict:
    """The usual weapons, gear and value over (snapshot, weight) pairs."""
    primary: Counter = Counter()
    builds: Dict[str, Counter] = {}
    ammo: Dict[str, Counter] = {}
    slots: Dict[str, Counter] = {}
    values: List[int] = []
    for s, w in pairs:
        kit = s.get("loadout") or {}
        main = _main_weapon(kit)
        name = main.get("name") if main else "No weapon"
        primary[name] += w
        if main:
            parts = tuple(str(p.get("name")) for p in main.get("parts") or [])
            builds.setdefault(name, Counter())[parts] += w
            if main.get("ammo"):
                ammo.setdefault(name, Counter())[main["ammo"].get("name")] += w
        worn = {g.get("slot"): g.get("name") for g in kit.get("gear") or []}
        for slot in ("ArmorVest", "TacticalVest", "Headwear", "Earpiece", "Backpack"):
            slots.setdefault(slot, Counter())[worn.get(slot) or "none"] += w
        if isinstance(s.get("value"), (int, float)):
            values.extend([int(s["value"])] * w)
    weapons = []
    for name, n in primary.most_common(3):
        build = builds.get(name)
        parts, used = (build.most_common(1)[0] if build else ((), 0))
        weapons.append({
            "name": name, "share": round(n / total, 2),
            "build": list(parts), "buildShare": round(used / n, 2) if n else 0,
            "ammo": _share(ammo.get(name, Counter()), sum(ammo.get(name, Counter()).values()), 2),
        })
    return {
        "weapons": weapons,
        "gear": {slot: _share(c, total, 2) for slot, c in slots.items()},
        "value": {"median": int(median(values)), "low": min(values), "high": max(values)} if values else None,
    }


def average(samples: List[dict], kinds: Optional[Dict[str, str]] = None) -> Optional[dict]:
    """Your usual kit across the snapshots, weighted by raids, for each kind
    of kit (``types``, most raids first). The top-level weapons, gear and
    value are your full kit's (or, with no full-kit raids yet, all of them)."""
    if not samples:
        return None
    ws = weights(samples, kinds)
    total = sum(ws)
    pending = len(samples) - total
    if not total:
        return {"snapshots": len(samples), "raids": 0, "pending": pending,
                "first": samples[0].get("time"), "last": samples[-1].get("time"),
                "usualType": None, "weapons": [], "gear": {}, "value": None, "types": []}
    groups: Dict[str, List[tuple]] = {}
    for s, w in zip(samples, ws):
        if not w:
            continue
        groups.setdefault(kit_type(s.get("loadout") or {}, kinds), []).append((s, w))
    types = []
    for t in KIT_TYPES:
        pairs = groups.get(t)
        if not pairs:
            continue
        raids = sum(w for _, w in pairs)
        types.append({"type": t, "label": KIT_LABELS[t], "snapshots": len(pairs), "raids": raids,
                      "share": round(raids / total, 2), **_summary(pairs, raids)})
    types.sort(key=lambda x: (x["type"] != "full", -x["raids"]))
    usual = next((x for x in types if x["type"] == "full"), None)
    base = usual or _summary([(s, w) for s, w in zip(samples, ws) if w], total)
    return {
        "snapshots": len(samples), "raids": total, "pending": pending,
        "first": samples[0].get("time"), "last": samples[-1].get("time"),
        "usualType": "full" if usual else None,
        "weapons": base["weapons"], "gear": base["gear"], "value": base["value"],
        "types": types,
    }


def _rub(n) -> str:
    return f"₽{n:,.0f}"


def _date(t) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(t)) if isinstance(t, (int, float)) and t > 0 else "?"


def _weapon_lines(group: dict, detail: bool) -> List[str]:
    out = []
    for i, w in enumerate(group["weapons"] if detail else group["weapons"][:2]):
        head = "Main weapon" if i == 0 else "Also"
        text = f"- {head}: {w['name']} ({round(w['share'] * 100)}% of these raids)"
        if w["ammo"]:
            text += "; ammo " + ", ".join(f"{a['name']} ({round(a['share'] * 100)}%)" for a in w["ammo"])
        out.append(text)
        if detail and w["build"]:
            out.append(f"  - Usual build ({round(w['buildShare'] * 100)}% of the time): " + ", ".join(w["build"]))
    return out


def export_lines(samples: List[dict], shots: Optional[List[dict]] = None,
                 kinds: Optional[Dict[str, str]] = None) -> List[str]:
    """The "My usual kit" section of the Ask Claude export and the sync."""
    avg = average(samples, kinds)
    shots = shots or []
    if not avg and not shots:
        return []
    out = ["## My usual kit", ""]
    if avg:
        out.append(f"_From {avg['raids']} raid{'s' if avg['raids'] != 1 else ''} ({_date(avg['first'])} to {_date(avg['last'])}). "
                   "Each raid is the kit I brought in, read from a copy of my profile that tarkov.dev took while I was queued "
                   "or in that raid, so deaths count the same as extracts and loot I picked up doesn't. Raids where I didn't "
                   "open tarkov.dev aren't in it. A kit only counts once I've brought it two raids in a row (same main weapon "
                   "and armor)"
                   + (f"; {avg['pending']} snapshot{'s' if avg['pending'] != 1 else ''} not counted yet (worn once, or not back to back)" if avg.get("pending") else "")
                   + ". Raids are split by kind of kit (sorted automatically from what's on my PMC). When you suggest what "
                   "to bring, go by my Full kit. Bolt-action and pistol runs are usually for a quest that needs them, "
                   "so don't treat them as what I like to run, and don't suggest a bolt-action unless a quest needs one._")
        for t in avg["types"]:
            full = t["type"] == "full"
            out += ["", f"### {t['label']}: {round(t['share'] * 100)}% of raids ({t['raids']})", ""]
            out += _weapon_lines(t, detail=full or len(avg["types"]) == 1)
            if full or t["type"] == "light":
                for slot, top in t["gear"].items():
                    if top and not (len(top) == 1 and top[0]["name"] == "none"):
                        out.append(f"- {SLOT_NAMES.get(slot, slot)}: " + ", ".join(f"{g['name']} ({round(g['share'] * 100)}%)" for g in top))
            if t["value"]:
                v = t["value"]
                out.append(f"- Kit value (flea, without ammo): usually {_rub(v['median'])}, from {_rub(v['low'])} to {_rub(v['high'])}")
    if shots:
        newest = shots[-1]
        where = f", before a raid on {newest['map']}" if newest.get("map") else ""
        out += ["", f"- Loadout screenshots: {len(shots)} (newest {time.strftime('%Y-%m-%d %H:%M', time.localtime(newest.get('time') or 0))}{where}). "
                "They're in the `loadouts/` folder next to this file; `loadouts/index.json` lists them with time and map."]
    return out + [""]


# -- loadout screenshots ------------------------------------------------------------------

class LoadoutShots:
    """The pictures saved with Ctrl+Alt+L and a small index of them."""

    def __init__(self, folder: Path, keep: int = 200) -> None:
        self.folder = folder
        self.keep = keep
        self.lock = threading.Lock()
        self.index_path = folder / "index.json"
        entries = _read(self.index_path, [])
        self.entries: List[dict] = [e for e in entries if isinstance(e, dict) and SHOT_NAME.match(str(e.get("file", "")))
                                    and (folder / e["file"]).is_file()]

    def _save(self) -> None:
        _atomic_write(self.index_path, self.entries)

    def add(self, data: bytes, ext: str, mode: str, width: int = 0, height: int = 0, now: Optional[float] = None) -> dict:
        now = now or time.time()
        stamp = time.strftime("%Y-%m-%d_%H%M%S", time.localtime(now))
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            name, n = f"loadout_{stamp}.{ext}", 1
            while (self.folder / name).exists():
                name, n = f"loadout_{stamp}_{n}.{ext}", n + 1
            tmp = self.folder / (name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, self.folder / name)
            entry = {"file": name, "time": now, "mode": mode, "map": None, "raidId": None,
                     "width": width, "height": height, "bytes": len(data)}
            self.entries.append(entry)
            self._prune()
            self._save()
            return dict(entry)

    def _prune(self) -> None:
        extra = len(self.entries) - max(1, self.keep)
        for e in self.entries[:max(0, extra)]:
            try:
                (self.folder / e["file"]).unlink()
            except OSError:
                pass
        if extra > 0:
            del self.entries[:extra]

    def set_keep(self, keep: int) -> None:
        with self.lock:
            self.keep = keep
            self._prune()
            self._save()

    def attach_raid(self, map_name: Optional[str], raid_id: Optional[str], mode: Optional[str], now: Optional[float] = None) -> int:
        """You loaded into a raid: screenshots taken shortly before (and not
        yet tied to a raid) were of the kit you took in."""
        now = now or time.time()
        changed = 0
        with self.lock:
            for e in reversed(self.entries):
                if now - (e.get("time") or 0) > SHOT_RAID_WINDOW:
                    break
                if e.get("map") or (mode and e.get("mode") not in (None, mode)):
                    continue
                e["map"], e["raidId"] = map_name, raid_id
                changed += 1
            if changed:
                self._save()
        return changed

    def mark_synced(self, names: Iterable[str]) -> None:
        names = set(names)
        if not names:
            return
        with self.lock:
            for e in self.entries:
                if e["file"] in names:
                    e["synced"] = True
            self._save()

    def snapshot(self) -> List[dict]:
        with self.lock:
            return [dict(e) for e in self.entries]

    def path(self, name: str) -> Optional[Path]:
        if not SHOT_NAME.match(name or ""):
            return None
        p = self.folder / name
        return p if p.is_file() else None

    def files(self) -> Iterable[Path]:
        return [self.folder / e["file"] for e in self.snapshot()]
