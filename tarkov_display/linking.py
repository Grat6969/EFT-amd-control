"""Links the app to your game: the game-log reader and TarkovTracker.

Both feed the same progress store the Quests and Hideout pages use. Nothing
here ever removes progress; it only adds finished quests and raises levels.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from pathlib import Path
from typing import List, Optional

from . import gamelogs, screenshots, secretstore, sounds, spots
from .datasets import DataStore
from .progress import Progress
from .tracker import DOMAINS, TrackerClient, TrackerError, check_token, merge_progress

log = logging.getLogger(__name__)

GAME_MODES = ("regular", "pve")
MODE_NAMES = {"regular": "PvP", "pve": "PvE", "seasonal": "seasonal"}
RAID_MAX = 2 * 3600  # seconds after loading in that a raid counts as over even if the logs never said so
OVERTIME = 10 * 60   # ... or this long after its clock ran out, when it's known when it started
RECAPS = 3           # raids whose quest parts can wait to be ticked
READ_NOTE_EVERY = 300  # seconds between notes of how far the logs have been followed
END_GAP = 180        # a raid's end shows up twice (connection closed, then UserMatchOver): count it once


def prerequisite_ids(task_id: str, tasks: Optional[List[dict]]) -> List[str]:
    """Quests that must be finished before ``task_id`` (all the way back).
    Not ones that could have been failed instead."""
    by_id = {t["id"]: t for t in tasks or []}
    out, stack, seen = [], [task_id], {task_id}
    while stack:
        task = by_id.get(stack.pop())
        for req in (task or {}).get("taskRequirements") or []:
            rid = (req.get("task") or {}).get("id")
            status = req.get("status") or []
            if rid and rid not in seen and "complete" in status and "failed" not in status:
                seen.add(rid)
                out.append(rid)
                stack.append(rid)
    return out


class GameLink:
    def __init__(self, web) -> None:
        self.web = web
        self.follower: Optional[gamelogs.LogFollower] = None
        self.folder: Optional[Path] = None
        self.events: deque = deque(maxlen=40)
        self.history_quests = 0
        self.game_mode: Optional[str] = None  # mode Tarkov is in, from its logs
        self.scan_result: Optional[dict] = None
        self.tracker_status: dict = {}
        self.lock = threading.Lock()  # held while progress is written and while the app switches mode
        self._stores: dict = {}  # tarkov.dev data for the mode the app isn't showing
        self.raid: Optional[dict] = None  # the raid you're in, from the logs (see raid_state)
        self._last_end: Optional[str] = None  # log time of the last raid end reported
        self._raid_id: Optional[str] = None  # the last raid loaded into (a crash can bring you back to it)
        self._starts: dict = {}  # raid id -> when it started, so loading back in keeps its clock
        self.recaps: List[dict] = []  # raids that ended, newest first, until you've gone through their quest parts
        self._ticked: List[str] = []  # objectives ticked from screenshots this raid
        self._unsure: List[str] = []  # ... and those it couldn't tell apart
        self._used: dict = {}  # objective -> places that counted, for "mark 3 of these"
        self._scav_due: Optional[float] = None  # when the Scav cooldown being counted down runs out
        self.pmc_id: Optional[str] = None  # your PMC's profile id, from the logs
        self.shots: Optional[screenshots.ScreenshotWatcher] = None

    @property
    def cfg(self):
        return self.web.app.config

    # -- per-mode data --------------------------------------------------------

    def progress_for(self, mode: str) -> Progress:
        if mode == self.cfg.game_mode:
            return self.web.progress
        return Progress(self.web.cfg_dir / f"progress_{mode}.json")

    def data_for(self, mode: str, name: str, fetch: bool = False):
        """A tarkov.dev dataset for a game mode; with ``fetch``, downloads it
        (waiting a little) if the app hasn't loaded it yet."""
        mode = mode if mode in GAME_MODES else "regular"  # tarkov.dev has PvP and PvE data only
        if mode == self.cfg.game_mode:
            store = self.web.store
        else:
            store = self._stores.get(mode) or self._stores.setdefault(mode, DataStore(self.web.cfg_dir, mode))
        data = store.snapshot(name)["data"]
        if data is None and fetch:
            data = store.get(name, wait=20)["data"]
        return data

    def finish_quests(self, mode: str, ids: List[str]) -> List[str]:
        """Mark quests (and everything before them) done; returns what's new."""
        tasks = self.data_for(mode, "tasks", fetch=True)
        wanted = []
        for qid in ids:
            for x in [qid, *prerequisite_ids(qid, tasks)]:
                if x not in wanted:
                    wanted.append(x)
        return self._mark_done(mode, wanted)

    def set_quest_status(self, mode: str, ids: List[str], status: str) -> List[str]:
        """Accepted or failed in game, per the logs (finished quests are left
        alone). A quest you took means the ones it needed finished are done:
        those are marked done (returned), so they stop showing as available
        even when you finished them before the logs on disk begin."""
        if status in ("accepted", "failed"):
            tasks = self.data_for(mode, "tasks", fetch=True)
            before = [p for qid in ids for p in prerequisite_ids(qid, tasks)]
            implied = self._mark_done(mode, list(dict.fromkeys(before))) if before else []
        else:
            implied = []
        self._set_status(mode, ids, status)
        return implied

    def _mark_done(self, mode: str, ids: List[str]) -> List[str]:
        with self.lock:
            progress = self.progress_for(mode)
            done = set(progress.snapshot()["tasks"])
            new = [x for x in ids if x not in done]
            if new:
                snap = progress.apply({"op": "tasks", "ids": new, "done": True})
                if mode == self.cfg.game_mode:
                    self.web.publish("progress", snap)
        return new

    def _set_status(self, mode: str, ids: List[str], status: str) -> None:
        with self.lock:
            progress = self.progress_for(mode)
            snap = progress.snapshot()
            ids = [i for i in ids if i not in snap["tasks"]]
            key = status if status in ("accepted", "failed") else None
            if not ids or (key and all(i in snap.get(key, []) for i in ids)):
                return
            snap = progress.apply({"op": "quest_status", "ids": ids, "status": status})
            if mode == self.cfg.game_mode:
                self.web.publish("progress", snap)

    # -- game logs --------------------------------------------------------------

    def start_logs(self) -> None:
        self.stop_logs()
        if not self.cfg.logs.enabled:
            return
        self.folder = gamelogs.default_folder(self.cfg.logs.path)
        if not self.folder:
            log.info("Game log reader: Tarkov's Logs folder wasn't found")
            return
        self.follower = gamelogs.LogFollower(self.folder, self._on_event)
        threading.Thread(target=self._catch_up_and_follow, args=(self.follower, self.folder), name="CatchUp", daemon=True).start()
        if self.cfg.logs.screenshots:
            self.shots = screenshots.ScreenshotWatcher(screenshots.default_folder(), self._on_position)
            self.shots.start()

    def _catch_up_and_follow(self, follower: gamelogs.LogFollower, folder: Path) -> None:
        """The older sessions first: a quest failed in one of them and taken
        again in the newest is one you're on. (A follower stopped meanwhile
        doesn't start.)"""
        now, since = time.time(), self.cfg.logs.read_at
        if since:  # 0: the first time with a version that keeps track
            self._catch_up(folder, since)
        self.cfg.logs.read_at = now
        follower.start()

    def _catch_up(self, folder: Path, since: float) -> None:
        """Quests from the time RaidReady wasn't open: game sessions it never
        saw, or closed in the middle of."""
        try:
            events = [ev for ev in gamelogs.quests_since(folder, since) if ev.mode in GAME_MODES]
            modes = {ev.mode for ev in events}
            before = {mode: self.progress_for(mode).snapshot() for mode in modes}
            for ev in events:
                quest, status = ev.data["questId"], ev.data["status"]
                if status == "finished":
                    new = self.finish_quests(ev.mode, [quest])
                else:
                    new = self.set_quest_status(ev.mode, [quest], "accepted" if status == "started" else "failed")
                if new:
                    self.push_completed(ev.mode, new)
            count = {"finished": 0, "started": 0, "failed": 0}
            for mode in modes:
                after = self.progress_for(mode).snapshot()
                for key, what in (("tasks", "finished"), ("accepted", "started"), ("failed", "failed")):
                    count[what] += len(set(after[key]) - set(before[mode][key]))
        except Exception:
            log.exception("couldn't catch up on the game's logs")
            return
        if any(count.values()):
            log.info("Caught up on the game's logs since RaidReady was last open: %s", count)
            payload = {"kind": "caught_up", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **count}
            self.events.appendleft(payload)
            self.web.publish("gamelog", payload)

    def note_read(self, save: bool = False) -> None:
        """Remember how far the logs have been followed."""
        if self.follower and self.follower.session and (save or time.time() - self.cfg.logs.read_at > READ_NOTE_EVERY):
            self.cfg.logs.read_at = time.time()
            try:
                self.web.app.save()
            except OSError as exc:  # e.g. the file is busy for a moment; the next save catches up
                log.info("Couldn't note how far the logs were read: %s", exc)

    def stop_logs(self) -> None:
        if self.follower:
            self.follower.stop()
            self.note_read(save=True)
            self.follower = None
        if self.shots:
            self.shots.stop()
            self.shots = None

    def _on_position(self, pos: dict) -> None:
        """A new screenshot during a raid: you're there, on the raid's map."""
        raid = self.raid_state()
        if not raid or not raid.get("normalizedName"):
            return
        self.web.position = dict(pos, map=raid["normalizedName"])
        self.web.publish("position", {"map": raid["normalizedName"], "time": pos.get("time")})
        if self.cfg.logs.spot_ticks and not raid.get("scav"):  # quests are your PMC's
            try:
                self._tick_spot(raid, pos)
            except Exception:
                log.exception("couldn't check the screenshot against your quests")

    def _tick_spot(self, raid: dict, pos: dict) -> None:
        """Tick the part of a quest done where the screenshot was taken."""
        mode = raid.get("mode") or self.cfg.game_mode
        tasks, maps = self.data_for(mode, "tasks", fetch=True), self.data_for(mode, "maps", fetch=True)
        with self.lock:
            progress = self.progress_for(mode)
            snap = progress.snapshot()
            for part, places in self._used.items():  # unticked since: those places count again
                del places[snap["objectives"].get(part, 0):]
            done, unsure = spots.check(tasks, snap, spots.same_ground(maps, raid.get("mapId")), pos, self._used)
            for hit in done:
                self._used.setdefault(hit.part, []).append(hit.place)
                snap = progress.apply({"op": "objective", "id": hit.part, "count": hit.after})
            if done and mode == self.cfg.game_mode:
                self.web.publish("progress", snap)
        if not done and not unsure:
            return
        self._ticked += [h.part for h in done if h.part not in self._ticked]
        self._unsure += [h.part for h in unsure if h.part not in self._unsure]
        payload = {"kind": "spot", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": mode, "map": raid.get("name"),
                   "done": [h.to_dict() for h in done], "unsure": [h.to_dict() for h in unsure]}
        log.info("Screenshot on the spot: ticked %s%s", [h.text for h in done] or "nothing",
                 f", not sure about {[h.text for h in unsure]}" if unsure else "")
        self.events.appendleft(payload)
        self.web.publish("gamelog", payload)
        self.web.spot_note(done, unsure)

    def _start_over(self, mode: str) -> None:
        """A new PMC raid: quest parts that only count when all of them are
        done in one raid, and weren't, start from nothing again."""
        tasks = self.data_for(mode, "tasks", fetch=True)
        with self.lock:
            progress = self.progress_for(mode)
            left = spots.unfinished_in_one_raid(tasks, progress.snapshot())
            snap = None
            for part in (p for parts in left.values() for p in parts):
                self._used.pop(part, None)
                snap = progress.apply({"op": "objective", "id": part, "count": 0})
            if snap and mode == self.cfg.game_mode:
                self.web.publish("progress", snap)
        if left:
            names = [t.get("name") for t in tasks or [] if t.get("id") in left]
            payload = {"kind": "one_raid", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": mode, "quests": names}
            self.events.appendleft(payload)
            self.web.publish("gamelog", payload)

    def logs_state(self) -> dict:
        logs = self.cfg.logs
        found = self.folder or (gamelogs.default_folder(logs.path) if logs.enabled else None)
        f = self.follower
        return {
            "enabled": logs.enabled, "path": logs.path, "autoMap": logs.auto_map,
            "refreshAfterRaid": logs.refresh_after_raid, "packCheck": logs.pack_check,
            "kitReminder": logs.kit_reminder, "spotTicks": logs.spot_ticks, "recap": logs.recap,
            "soundRaid": logs.sound_raid, "soundScav": logs.sound_scav,
            "scavMinutes": logs.scav_minutes, "scavStarted": logs.scav_started or None,
            "screenshots": logs.screenshots, "screenshotFolder": str(screenshots.default_folder()),
            "folder": str(found) if found else None,
            "detected": str(gamelogs.find_logs_folder() or "") or None,
            "session": f.session.name if f and f.session else None,
            "gameMode": self.game_mode,
            "error": f.error if f else None,
            "running": bool(f),
            "historyQuests": self.history_quests,
            "events": list(self.events),
        }

    def logs_change(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("bad request")
        logs = self.cfg.logs
        restart = False
        if "path" in body:
            path = str(body["path"] or "").strip()
            if path and not gamelogs.custom_folder(path).is_dir():
                raise ValueError("That folder doesn't exist.")
            logs.path, restart = path, True
        if "enabled" in body:
            logs.enabled, restart = bool(body["enabled"]), True
        if "autoMap" in body:
            logs.auto_map = bool(body["autoMap"])
        if "refreshAfterRaid" in body:
            logs.refresh_after_raid = bool(body["refreshAfterRaid"])
        if "packCheck" in body:
            logs.pack_check = bool(body["packCheck"])
        if "kitReminder" in body:
            logs.kit_reminder = bool(body["kitReminder"])
        if "spotTicks" in body:
            logs.spot_ticks = bool(body["spotTicks"])
        if "recap" in body:
            logs.recap = bool(body["recap"])
            if not logs.recap:
                self.recaps = []
        if "soundRaid" in body:
            logs.sound_raid = bool(body["soundRaid"])
        if "soundScav" in body:
            logs.sound_scav = bool(body["soundScav"])
        if "screenshots" in body:
            logs.screenshots, restart = bool(body["screenshots"]), True
        if "scavMinutes" in body:
            try:
                logs.scav_minutes = max(0, min(120, int(body["scavMinutes"] or 0)))
            except (TypeError, ValueError):
                raise ValueError("Scav cooldown must be a number of minutes") from None
        self.web.app.save()
        if restart:
            self.start_logs()
        return self.logs_state()

    def _quest_name(self, qid: str, mode: Optional[str]):
        for t in self.data_for(mode or self.cfg.game_mode, "tasks", fetch=True) or []:
            if t["id"] == qid:
                return t["name"], (t.get("trader") or {}).get("name")
        return None, None

    def _on_event(self, ev: gamelogs.Event, history: bool) -> None:
        try:
            self._handle(ev, history)
        except Exception:
            log.exception("game log event failed")

    def _handle(self, ev: gamelogs.Event, history: bool) -> None:
        payload = ev.to_dict()
        repeat = False
        if ev.kind == "account":
            self.pmc_id = ev.data.get("profileId")
            return
        if ev.kind == "raid" and self.pmc_id and ev.data.get("profileId"):
            payload["scav"] = ev.data["profileId"] != self.pmc_id
            if payload["scav"]:
                started = gamelogs._when(ev.time)
                if started and started.timestamp() > self.cfg.logs.scav_started:
                    self.cfg.logs.scav_started = started.timestamp()
                    self.web.app.save()
        if ev.kind == "mode":
            self.game_mode = ev.mode
            if history:
                return
            payload["appMode"] = self.cfg.game_mode
        elif ev.kind == "quest":
            mode = ev.mode or self.cfg.game_mode
            name, trader = self._quest_name(ev.data["questId"], mode)
            payload.update(name=name, trader=trader)
            if ev.data["status"] in ("started", "failed") and mode in GAME_MODES:
                implied = self.set_quest_status(mode, [ev.data["questId"]], "accepted" if ev.data["status"] == "started" else "failed")
                if history:
                    self.history_quests += len(implied)
                elif implied:
                    self.push_completed(mode, implied)
            if ev.data["status"] == "finished" and mode in GAME_MODES:
                new = self.finish_quests(mode, [ev.data["questId"]])
                payload["added"] = len(new)
                if history:
                    self.history_quests += len(new)
                elif new:
                    self.push_completed(mode, new)
                    self._sync("quest finished", 20)
            if history:
                return
        elif ev.kind == "matching":
            if history:
                return
            mode = ev.mode or self.cfg.game_mode
            the_map = next((m for m in self.data_for(mode, "maps", fetch=True) or []
                            if (m.get("nameId") or "").lower() == (ev.data.get("map") or "").lower()), None)
            shown = False
            if the_map:
                payload.update(name=the_map.get("name"), normalizedName=the_map.get("normalizedName"), mapId=the_map.get("id"))
                if mode == self.cfg.game_mode:
                    try:
                        kit = self.web.pack_check(the_map["id"])
                    except Exception:
                        log.debug("pack check failed", exc_info=True)
                        kit = None
                    if kit and (kit["bring"] or kit["quests"]):
                        payload["kit"] = kit
                        shown = bool(kit.get("shown"))
            if mode == self.cfg.game_mode:
                try:
                    self.web.raid_queued(popup_shown=shown)  # the kit you're bringing is locked in now
                except Exception:
                    log.debug("raid window failed", exc_info=True)
            self.web.publish("gamelog", payload)
            return  # not worth a line in the event list
        elif ev.kind in ("raid_starting", "raid_started"):
            raid = self.raid
            if not raid:
                return
            if ev.kind == "raid_started" and not raid.get("started"):
                began = gamelogs._when(ev.time)
                raid["started"] = self._starts.setdefault(raid.get("raidId") or ev.time, began.timestamp() if began else time.time())
            if history or raid.get("called"):
                return
            raid["called"] = True  # one sound per raid; a Scav raid has no countdown, so no "starting" line
            if self.cfg.logs.sound_raid and not self.web.game_focused():
                sounds.play("raid")
            self.web.publish("gamelog", dict(payload, name=raid.get("name")))
            return  # not worth a line in the event list
        elif ev.kind in ("raid", "raid_end"):
            if history:
                self._raid_so_far(ev, payload)
                return
            if ev.kind == "raid_end":
                gap = gamelogs._seconds(self._last_end, ev.time) if self._last_end else None
                # The same raid's end read from the other log: still sent to the
                # window, but listed once.
                repeat = gap is not None and gap < END_GAP and self.raid is None
                self._last_end = ev.time
                if not ev.data.get("map") and self.raid:  # the connection log doesn't name the map
                    payload["map"] = self.raid.get("map")
                    ev = gamelogs.Event(ev.kind, ev.time, dict(ev.data, map=payload["map"]), ev.mode)
            payload.update(self._map_named(ev))
            payload["autoMap"] = self.cfg.logs.auto_map
            was = self.raid or {}
            was_scav = bool(was.get("scav"))
            self.raid = self._raid_from(ev, payload) if ev.kind == "raid" else None
            if self.raid is not None:
                payload["started"] = self.raid.get("started")
                again = self.raid["raidId"] is not None and self.raid["raidId"] == self._raid_id
                self._raid_id = self.raid["raidId"]
                if again:  # back in after a crash: this raid isn't over after all
                    self.recaps = [r for r in self.recaps if r["raidId"] != self._raid_id]
                else:
                    self._ticked, self._unsure = [], []
                    if not payload.get("scav") and payload["mode"] in GAME_MODES:
                        self._start_over(payload["mode"])
            elif was and not was_scav:
                self._ask_what_was_done(was, ev)
            if ev.kind == "raid_end" and self.cfg.logs.refresh_after_raid:
                payload["refreshed"] = self.web.refresh_after_raid() or None
            if ev.kind == "raid_end" and not repeat:
                self.web.after_raid(scav=was_scav)  # closes the raid window, then reads your profile
                # Later than the rest: the profile (and its kit) is fetched first.
                self._sync("raid ended", 120)
            if ev.kind == "raid" and (ev.mode or self.cfg.game_mode) == self.cfg.game_mode:
                try:
                    self.web.raid_loaded(scav=bool(payload.get("scav")))
                except Exception:
                    log.debug("raid window failed", exc_info=True)
            if ev.kind == "raid" and not payload.get("scav"):
                shots = getattr(self.web, "shots", None)
                if shots is not None:  # screenshots of your kit just before this raid belong to it
                    shots.attach_raid(payload.get("name") or payload.get("map"), payload.get("raidId"),
                                      ev.mode or self.cfg.game_mode)
        elif ev.kind == "insurance":
            if history:
                return
            payload.update(self._map_named(ev))
        elif ev.kind == "flea":
            if history:
                return
            item = next((i for i in self.web.app.prices.items if i.id == ev.data.get("itemId")), None)
            payload["name"] = item.name if item else None
            # Sold something your quests or hideout still need? Say so.
            try:
                needs = self.web.item_needs(ev.data.get("itemId") or "", limit=3) if ev.mode in (None, self.cfg.game_mode) else None
            except Exception:
                needs = None
            if needs:
                payload["needed"] = [f"{label.title()}: {text}" if label else text for label, text in needs]
        if not repeat:
            self.events.appendleft(payload)
        self.web.publish("gamelog", payload)

    def _map_named(self, ev: gamelogs.Event) -> dict:
        """tarkov.dev's name, id and raid length for the map in an event."""
        name = (ev.data.get("map") or "").lower()
        for m in (self.data_for(ev.mode or self.cfg.game_mode, "maps", fetch=True) or []) if name else []:
            if (m.get("nameId") or "").lower() == name:
                return {"name": m["name"], "normalizedName": m["normalizedName"], "mapId": m.get("id"),
                        "minutes": m.get("raidDuration")}
        return {}

    def _raid_from(self, ev: gamelogs.Event, payload: dict) -> dict:
        payload["mode"] = ev.mode or self.cfg.game_mode
        raid = {k: payload.get(k) for k in ("map", "name", "normalizedName", "mapId", "raidId", "time", "scav", "mode", "minutes")}
        raid["since"] = time.time()
        if raid["raidId"] in self._starts:
            raid["started"] = self._starts[raid["raidId"]]
        return raid

    def _raid_so_far(self, ev: gamelogs.Event, payload: dict) -> None:
        """RaidReady started after Tarkov: pick up the raid you're in, if any.
        (The files are read one after another, so ends come after every start.)"""
        when = gamelogs._when(ev.time)
        since = when.timestamp() if when else 0
        if ev.kind == "raid_end":
            if self.raid and ev.time >= self.raid["time"]:
                self.raid = None
        elif time.time() - since < RAID_MAX:
            payload.update(self._map_named(ev))
            self.raid = dict(self._raid_from(ev, payload), since=since)
            self._raid_id = self.raid["raidId"]

    def _ask_what_was_done(self, raid: dict, ev: gamelogs.Event) -> None:
        """A PMC raid ended: the window lists its map's open quest parts to tick
        (the logs never say which you did). Raids you haven't gone through yet
        wait, one per map: a transit starts the next raid straight away."""
        if not self.cfg.logs.recap or not raid.get("mapId") or raid.get("mode") != self.cfg.game_mode:
            return
        recap = {k: raid.get(k) for k in ("name", "normalizedName", "mapId", "raidId", "time")}
        recap.update(ended=ev.time, ticked=list(self._ticked), unsure=list(self._unsure),
                     screenshots=self.cfg.logs.screenshots and self.cfg.logs.spot_ticks)
        self.recaps = [recap] + [r for r in self.recaps if r["mapId"] != recap["mapId"]][:RECAPS - 1]

    def recaps_done(self) -> dict:
        """You've gone through the list (or closed it)."""
        self.recaps = []
        return {"recaps": []}

    def check_scav(self) -> None:
        """Say when your Scav is ready: once, and not in the middle of a raid."""
        scav = self.scav_state()
        due = scav["readyAt"] if scav else None
        if due and due > time.time():
            self._scav_due = due
        elif self._scav_due and due != self._scav_due:
            self._scav_due = None
        elif self._scav_due and not self.raid_state():
            self._scav_due = None
            payload = {"kind": "scav_ready", "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.events.appendleft(payload)
            self.web.publish("gamelog", payload)
            if self.cfg.logs.sound_scav:
                sounds.play("scav")

    def _sync(self, reason: str, delay: float) -> None:
        syncer = getattr(self.web, "syncer", None)
        if syncer is not None:
            syncer.request(reason, delay)

    def scav_state(self) -> Optional[dict]:
        """When your Scav is ready again: counted from your last Scav raid's
        start (from the logs) plus the cooldown you set."""
        logs = self.cfg.logs
        if not logs.scav_minutes or not logs.scav_started:
            return None
        return {"readyAt": logs.scav_started + logs.scav_minutes * 60, "minutes": logs.scav_minutes}

    def raid_state(self) -> Optional[dict]:
        """The raid you loaded into, until it ends. The logs don't always say
        when a raid ends (the game can crash), so it also ends on its own after
        a while; no raid lasts that long."""
        raid = self.raid
        if raid:
            end = raid["since"] + RAID_MAX
            if raid.get("started") and raid.get("minutes") and not raid.get("scav"):
                end = min(end, raid["started"] + raid["minutes"] * 60 + OVERTIME)
            if time.time() > end:
                self.raid = raid = None
        return dict(raid) if raid else None

    def scan(self) -> dict:
        folder = gamelogs.default_folder(self.cfg.logs.path)
        if not folder:
            raise ValueError("Tarkov's Logs folder wasn't found. Set it in the box above.")
        result = gamelogs.scan_history(folder)
        summary = {"sessions": result["sessions"], "first": result["first"], "last": result["last"], "modes": {}}
        for mode, found in result["modes"].items():
            if mode not in GAME_MODES:
                continue
            done = set(self.progress_for(mode).snapshot()["tasks"])
            tasks = self.data_for(mode, "tasks", fetch=True)
            # Quests you took or failed say the ones before them are finished too.
            taken = [q for q, st in found.get("latest", {}).items() if st in ("started", "failed")]
            implied = {p for q in list(found["finished"]) + taken for p in prerequisite_ids(q, tasks)}
            summary["modes"][mode] = {
                "finished": len(found["finished"]),
                "new": len([q for q in set(found["finished"]) | implied if q not in done]),
                "accepted": len([q for q, st in found.get("latest", {}).items() if st == "started" and q not in done]),
                "failed": len([q for q, st in found.get("latest", {}).items() if st == "failed" and q not in done]),
            }
        self.scan_result = {"folder": str(folder), "result": result, "summary": summary}
        return summary

    def apply_scan(self) -> dict:
        if not self.scan_result:
            raise ValueError("Scan the logs first.")
        added = {}
        for mode, found in self.scan_result["result"]["modes"].items():
            if mode in GAME_MODES and found["finished"]:
                added[mode] = len(self.finish_quests(mode, found["finished"]))
            if mode in GAME_MODES:
                latest = found.get("latest", {})
                for status, key in (("started", "accepted"), ("failed", "failed")):
                    ids = [q for q, st in latest.items() if st == status]
                    if ids:
                        self.set_quest_status(mode, ids, key)
        return {"added": added}

    # -- TarkovTracker -------------------------------------------------------------

    def _token(self, mode: str) -> str:
        stored = self.cfg.tracker.tokens.get(mode, "")
        try:
            return secretstore.unprotect(stored)
        except Exception as exc:
            log.warning("Couldn't read the saved TarkovTracker token: %s", exc)
            return ""

    def client(self, mode: str) -> TrackerClient:
        token = self._token(mode)
        if not token:
            raise ValueError(f"Add your {MODE_NAMES.get(mode, mode)} TarkovTracker token first.")
        return TrackerClient(self.cfg.tracker.domain, token)

    def tracker_state(self) -> dict:
        t = self.cfg.tracker
        return {
            "domain": t.domain, "domains": list(DOMAINS),
            "tokens": {m: secretstore.mask(self._token(m)) or None for m in GAME_MODES},
            "autoImport": t.auto_import, "push": t.push, "last": t.last, "status": self.tracker_status,
        }

    def tracker_change(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("bad request")
        t = self.cfg.tracker
        if "domain" in body:
            if body["domain"] not in DOMAINS:
                raise ValueError("Unknown TarkovTracker site.")
            if body["domain"] != t.domain:
                t.domain, t.tokens = body["domain"], {}  # tokens belong to one site
        if "token" in body:
            mode, value = (body["token"] or {}).get("mode"), str((body["token"] or {}).get("value") or "").strip()
            if mode not in GAME_MODES:
                raise ValueError("bad game mode")
            if value:
                try:
                    check_token(t.domain, value, mode)
                except TrackerError as exc:
                    raise ValueError(str(exc)) from None
                t.tokens[mode] = secretstore.protect(value)
            else:
                t.tokens.pop(mode, None)
            self.tracker_status.pop(mode, None)
        if "autoImport" in body:
            t.auto_import = bool(body["autoImport"])
        if "push" in body:
            t.push = bool(body["push"])
        self.web.app.save()
        return self.tracker_state()

    def tracker_test(self, mode: str) -> dict:
        try:
            info = self.client(mode).token_info()
        except TrackerError as exc:
            self.tracker_status[mode] = {"ok": False, "message": str(exc), "time": time.time()}
            raise ValueError(str(exc)) from None
        perms = info["permissions"]
        message = "Token works." + ("" if "WP" in perms else " It can read progress but not update it.")
        self.tracker_status[mode] = {"ok": True, "message": message, "permissions": perms, "time": time.time()}
        return self.tracker_status[mode]

    def tracker_import(self, mode: str) -> dict:
        if mode not in GAME_MODES:
            raise ValueError("bad game mode")
        try:
            data = self.client(mode).progress()
        except TrackerError as exc:
            self.tracker_status[mode] = {"ok": False, "message": str(exc), "time": time.time()}
            raise ValueError(str(exc)) from None
        stations = self.data_for(mode, "hideout", fetch=True)
        with self.lock:
            progress = self.progress_for(mode)
            summary = merge_progress(progress, data, stations)
            if mode == self.cfg.game_mode:
                self.web.publish("progress", progress.snapshot())
        self.cfg.tracker.last[mode] = {"time": time.time(), "summary": summary}
        self.web.app.save()
        log.info("Imported from TarkovTracker (%s): %s", mode, summary)
        return summary

    def auto_import(self) -> None:
        t = self.cfg.tracker
        if not t.auto_import:
            return
        mode = self.cfg.game_mode
        if mode not in GAME_MODES or not self._token(mode):
            return
        try:
            summary = self.tracker_import(mode)
            if summary["tasks"] or summary["hideout"] or summary["level"]:
                self.web.publish("gamelog", {"kind": "tracker", "mode": mode, **summary})
        except Exception as exc:
            log.warning("TarkovTracker auto-import failed: %s", exc)

    def push_completed(self, mode: str, ids: List[str]) -> None:
        """Send quests finished in game to TarkovTracker (if turned on)."""
        if not self.cfg.tracker.push or not self._token(mode):
            return

        def send():
            try:
                self.client(mode).set_tasks(ids, "completed")
                self.tracker_status[mode] = {"ok": True, "message": f"Sent {len(ids)} quest(s).", "time": time.time()}
            except Exception as exc:
                self.tracker_status[mode] = {"ok": False, "message": str(exc), "time": time.time()}
                self.web.publish("gamelog", {"kind": "tracker_error", "mode": mode, "message": str(exc)})

        threading.Thread(target=send, name="TrackerPush", daemon=True).start()
