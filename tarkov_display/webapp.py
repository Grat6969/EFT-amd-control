"""The app: display control and hotkeys from ``App``, tarkov.dev data, your
progress, and the window (a local web page shown in an Edge app window)."""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from collections import deque
from dataclasses import asdict
from typing import List, Optional

from . import (APP_NAME, __version__, advisor, cloudsync, gamelogs, keyrooms, kits, loadoutshot, newquests, playerprofile, questmap,
               screenshots, secretstore, sounds, staticapi, story)
from .app import App
from .datasets import DATASETS, DataStore
from .hover import GameFocus
from .linking import GameLink
from .markers import Markers
from .ocr import available_engine
from .prices import PriceDB, rub
from .pricewatch import FETCHES_NOW, FETCHES_PER_CHECK, PriceWatch
from .profiles import BUILTIN_PROFILES, Profile, load_config
from .progress import ID as _ID, Progress


def progress_id(value: str) -> bool:
    return bool(_ID.match(value))
from .server import Raw, Server, find_running
from .updater import DEFAULT_BRANCH, Updater
from .window import open_window

log = logging.getLogger(__name__)

NEED_TYPES = ("giveItem", "plantItem", "mark")
CLOSE_GRACE = 8.0          # seconds after the last window closes before quitting
REOPEN_AFTER = 40.0        # open a window if none connected this long after start
HOVER_POPUP_SECONDS = 60   # a hover price stays until you move the mouse away, or this long
UPDATE_CHECK_EVERY = 6 * 3600
RAID_REFRESH_GAP = 120     # a burst of "raid over" messages refreshes once
AFTER_RAID = ("traders",)  # besides prices: trader restock timers
# tarkov.dev only fetches a new copy of your profile when your page is opened
# on its site. After a PMC raid RaidReady reads it straight away; if it's
# still the copy from before the raid, it reminds you to open the page and
# looks again at these times (seconds after the raid), in case you open it
# later or on your phone.
# While you're in a PMC raid: look for a copy of your profile taken during it
# (seconds after loading in; a raid lasts up to about 45 minutes).
KIT_RECHECKS = (60, 180, 300, 480, 720, 1020, 1380, 1800, 2400, 3000)
PAGE_RECHECKS = (30, 90, 180)   # after RaidReady opens your page for you
KIT_NOTE = "Log your kit: open tarkov.dev (phone, or Ctrl+Alt+K) before the raid ends"
WEAPON_KINDS_RETRY = 600
SYNC_KIT_SAMPLES = 300     # kit snapshots sent to GitHub per game mode (the average uses all of them)
WATCH_FRESH = 30 * 60      # the price watch announces deals only from a price list this new
LEVEL_GAP = 5              # a saved level at least this far above your profile's was misread, not typed in


def _clamp(value, lo, hi, kind=float):
    try:
        return max(lo, min(hi, kind(value)))
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"not a number: {value!r}") from None


def _opt(value, lo, hi):
    return None if value is None else _clamp(value, lo, hi, int)


class WebApp:
    def __init__(self, open_on_start: bool = True, restarted: bool = False, port: Optional[int] = None) -> None:
        self.app = App()
        cfg = self.app.config
        self.cfg_dir = self.app.config_path.parent
        self.store = self._make_store(cfg.game_mode)
        self.progress = Progress(self.cfg_dir / f"progress_{cfg.game_mode}.json")
        self.markers = Markers(self.cfg_dir / "markers.json")
        self.drawings = questmap.Drawings(self.cfg_dir, lambda url: self.store.client.get_bytes(url))
        self.updater = Updater(cfg.update_branch or DEFAULT_BRANCH)
        self.stop_event = threading.Event()
        self.scans: deque = deque(maxlen=25)
        self.update_status = {"running": False, "message": "", "error": None, "done": False}
        self.open_on_start = open_on_start
        self._lock = threading.Lock()
        self._clients = 0
        self._ever_connected = False
        self._last_left: Optional[float] = None
        self._started = time.time()
        self._displays = self._display_names()
        self._ocr_engine = available_engine()
        self.popup = None
        self._hover_item: Optional[str] = None  # the item a showing hover popup is for
        self._hover_lock = threading.Lock()
        self.app.on_hover_result = self._hover_result
        self.app.on_hover_leave = self._hover_leave
        self.app.on_hover_toggled = self._hover_toggled
        self.app.popup_rect = self._popup_rect
        self.app.hide_popup = lambda: self.popup.hide_soon() if self.popup else None
        self._raid_refreshed = 0.0
        self.watch = self._make_watch(cfg.game_mode, self.app.prices, self.store)
        self._watched_prices = 0.0  # the price list the price watch last checked
        self._watch_version = 0     # goes up whenever a check starts or ends (see pricewatch_state)
        self.link = GameLink(self)
        self.profiles = playerprofile.ProfileStore(self.cfg_dir)
        self.position: Optional[dict] = None  # from your last in-raid screenshot (see screenshots.py)
        self.profile_status: dict = {"running": False, "error": None}
        self._kits: dict = {}  # game mode -> KitHistory (see kits.py)
        self._kits_lock = threading.Lock()
        self._weapon_kinds: dict = {}  # game mode -> {item id: "bolt" | "pistol" | "gun"}
        self._weapon_kinds_tried: dict = {}
        self._kit_check = 0  # goes up with each raid, so older re-checks stop
        self.shots = kits.LoadoutShots(self.cfg_dir / "loadouts", cfg.sync.keep_shots)
        self.syncer = cloudsync.Syncer(self._sync_ready, self._sync_run, self._sync_status)
        self.app.on_loadout = self.loadout_shot
        self.app.on_profile_page = self.profile_page_hotkey
        self._game_focus = GameFocus(lambda: self.app.config.process_names)
        self.server = self._bind(port or cfg.port, restarted)

    # -- setup ----------------------------------------------------------

    def _make_store(self, mode: str) -> DataStore:
        return DataStore(self.cfg_dir, mode, on_update=self._on_data)

    def _make_watch(self, mode: str, prices: PriceDB, store: DataStore) -> PriceWatch:
        client = store.client
        return PriceWatch(lambda: prices.items, lambda item_id: staticapi.price_history(client, item_id),
                          self.cfg_dir / f"pricewatch_{mode}.json", offers=lambda: staticapi.offer_counts(client))

    def _display_names(self) -> List[str]:
        try:
            ctl = self.app.controller
            return [d.name for d in ctl.color.displays()] if ctl.color else []
        except Exception:
            return []

    def _bind(self, port: int, restarted: bool) -> Server:
        if restarted:  # the previous copy is still shutting down
            for _ in range(80):
                if not find_running(port, 0.5):
                    break
                time.sleep(0.25)
        try:
            return Server(self, port)
        except OSError:
            log.info("Port %d is busy; using a random one", port)
            return Server(self, 0)

    # -- events ---------------------------------------------------------

    def publish(self, event: str, data) -> None:
        self.server.events.publish(event, data)

    def _on_data(self, name: str) -> None:
        if hasattr(self, "server"):
            snap = self.store.snapshot(name)
            if name == "tasks":
                moved = newquests.handover(snap["data"])
                if moved and self.progress.rename(moved):
                    self.publish("progress", self.progress.snapshot())
            self.publish("data", {"name": name, "updated": snap["updated"], "error": snap["error"]})

    def on_clients(self, count: int) -> None:
        with self._lock:
            self._clients = count
            if count:
                self._ever_connected = True
                self._last_left = None
            elif self._last_left is None:
                self._last_left = time.time()

    # -- state ----------------------------------------------------------

    def state(self) -> dict:
        app, cfg = self.app, self.app.config
        w, adj, prices = app.watcher, app.watcher.adjuster, app.prices
        last = self.updater.last_check or {}
        return {
            "watcher": w.status,
            "paused": w.paused,
            "preview": w.force,
            "profile": cfg.active_profile,
            "auto": {
                "enabled": cfg.auto.enabled,
                "scene": None if adj.scene is None else round(adj.scene, 3),
                "boost": adj.applied,
            },
            "prices": {"count": len(prices.items), "updated": prices.updated, "error": prices.error},
            "hover": {
                "enabled": cfg.scan.hover,
                "status": app.hover.status if app.hover else ("unavailable on this PC" if cfg.scan.hover else "off"),
            },
            "gameMode": cfg.game_mode,
            "raid": self.link.raid_state() if hasattr(self, "link") else None,
            "scav": self.link.scav_state() if hasattr(self, "link") else None,
            "recaps": list(self.link.recaps) if hasattr(self, "link") else [],
            "update": {"available": bool(last.get("available")), "latest": last.get("latest")},
            "updating": dict(self.update_status),
        }

    def bootstrap(self) -> dict:
        cfg = self.app.config
        return {
            "appName": APP_NAME,
            "version": __version__,
            "platform": sys.platform,
            "settings": {"gameMode": cfg.game_mode, "keepRunning": cfg.keep_running},
            "progress": self.progress.snapshot(),
            "markers": self.markers.snapshot(),
            "display": self.display_state(),
            "pricewatch": self.pricewatch_state(),
            "update": self.updater.last_check or None,
            "state": self.state(),
        }

    def items_payload(self) -> dict:
        prices = self.app.prices
        return {
            "updated": prices.updated,
            "error": prices.error,
            "items": [
                {
                    "id": i.id, "name": i.name, "short": i.short_name, "icon": i.icon,
                    "avg": i.avg24h, "low": i.last_low, "change": i.change48h, "base": i.base_price,
                    "slots": i.slots, "size": i.size, "trader": i.best_trader, "traderPrice": i.best_trader_price,
                    "banned": i.flea_banned, "tags": i.tags, "link": i.link, "wiki": i.wiki,
                }
                for i in prices.items
            ],
        }

    def item_detail(self, item_id: str) -> dict:
        try:
            return self.store.item(item_id)
        except ValueError:
            raise
        except Exception as exc:
            return {"item": None, "history": [], "error": str(exc)}

    def dataset(self, name: str, wait: float) -> dict:
        if name not in DATASETS:
            raise KeyError(f"unknown dataset {name}")
        return self.store.get(name, wait)

    def quest_map(self, name: str) -> dict:
        """Quest markers for one map, placed on tarkov.dev's drawing of it,
        plus extracts, transits, doors, spawns and where you last were."""
        data = {n: self.store.get(n, 30)["data"] for n in ("maps", "tasks", "mapimages")}
        done = set(self.progress.snapshot()["tasks"])
        exits = {o.get("exitName") for t in data["tasks"] or [] if t.get("id") not in done
                 for o in t.get("objectives") or [] if o.get("type") == "extract" and o.get("exitName")}
        # Extract objectives that name an exit only in the text ("... through Bridge V-Ex").
        for t in data["tasks"] or []:
            if t.get("id") in done:
                continue
            for o in t.get("objectives") or []:
                text = o.get("description") or ""
                if o.get("type") == "extract" and " through " in text:
                    exits.add(text.split(" through ", 1)[1].strip().rstrip("."))
        pos = self.position if self.position and self.position.get("map") == name else None
        return questmap.build(data["maps"], data["tasks"], data["mapimages"], name, self.drawings, exits, pos)

    def map_drawing(self, key: str) -> Raw:
        entry = questmap.find_drawing(self.store.get("mapimages", 30)["data"], key)
        if not entry:
            raise KeyError(f"no map drawing called {key}")
        svg, _view = self.drawings.get(entry["svg"], entry.get("svgLayer"))
        return Raw(svg, "image/svg+xml", {
            "Cache-Control": "private, max-age=3600",
            # Opened on its own (not as an image), nothing in it may run.
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox",
        })

    def refresh_dataset(self, name: str) -> dict:
        if name == "prices":
            threading.Thread(target=self.app.prices.refresh, daemon=True).start()
            return {"name": "prices"}
        if name not in DATASETS:
            raise KeyError(f"unknown dataset {name}")
        self.store.refresh_async(name)
        return self.store.snapshot(name)

    def refresh_after_raid(self) -> bool:
        """Fresh prices (and trader restock timers) from tarkov.dev when a raid
        ends, so what you brought out shows today's prices. Runs in the
        background; False if it already ran in the last couple of minutes."""
        now = time.time()
        if now - self._raid_refreshed < RAID_REFRESH_GAP:
            return False
        self._raid_refreshed = now
        log.info("Raid over: refreshing prices from tarkov.dev")
        self._in_background(lambda: self.app.prices.refresh(fresh=True))
        for name in AFTER_RAID:
            self.store.refresh_async(name)
        return True

    # -- the kit you bring into a raid (see kits.py) ------------------------

    def _profile_key(self, mode: str):
        """What tells one copy of your profile from the next."""
        p = (self.profiles.cached(mode) or {}).get("profile") or {}
        return (p.get("updated"), (p.get("pmc") or {}).get("raids"))

    def _kit_on(self) -> bool:
        return bool(self.app.config.logs.profile)

    def raid_queued(self, popup_shown: bool = False) -> None:
        """You pressed Ready: the kit you're bringing is locked in. Opens a raid
        window and, unless the pack check already said so, reminds you to open
        your tarkov.dev page while you're queued or in the raid."""
        if not self._kit_on():
            return
        self._kit_check += 1  # older re-checks stop
        self.kits_for(self.app.config.game_mode).queued()
        if self.app.config.logs.kit_reminder and not popup_shown:
            self.kit_reminder()

    def raid_loaded(self, scav: bool = False) -> None:
        """You loaded in. For a PMC raid, look every few minutes for a copy of
        your profile taken in this raid (you opened your page, on your phone
        say), until there is one or the raid ends."""
        if not self._kit_on():
            return
        mode = self.app.config.game_mode
        history = self.kits_for(mode)
        history.loaded(scav)
        if scav or history.logged_this_raid():
            return
        self._kit_check += 1
        self._recheck(self._kit_check, mode, KIT_RECHECKS)

    def after_raid(self, scav: bool = False) -> None:
        """A raid ended: close its window and read your profile (level, raids,
        achievements). The kit you came out with isn't counted."""
        if not self._kit_on():
            return
        self._kit_check += 1
        logged = self.kits_for(self.app.config.game_mode).ended()
        if not scav and not logged and self.app.config.logs.kit_reminder:
            payload = {"kind": "kit_missed", "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.link.events.appendleft(payload)
            self.publish("gamelog", payload)
        self._in_background(lambda: self.profile_refresh(force=True, quiet=True))

    def _recheck(self, check: int, mode: str, delays) -> None:
        """Read the profile again after each delay, until the kit for this
        raid is logged, the raid ends or the game mode changes."""
        start = time.time()

        def run():
            for delay in delays:
                time.sleep(max(0.0, start + delay - time.time()))
                if check != self._kit_check or mode != self.app.config.game_mode:
                    return
                history = self.kits_for(mode)
                if not history.in_raid() or history.logged_this_raid():
                    return
                self.profile_refresh(force=True, quiet=True)

        threading.Thread(target=run, name="KitRecheck", daemon=True).start()

    def game_focused(self) -> bool:
        """Is Tarkov the window in front? (Yes where there's no telling.)"""
        try:
            return self._game_focus()
        except Exception:
            return True

    def sound_test(self, body) -> dict:
        name = body.get("name") if isinstance(body, dict) else None
        if name not in sounds.SOUNDS:
            raise ValueError("unknown sound")
        return {"played": sounds.play(name)}

    def spot_note(self, done, unsure) -> None:
        """A screenshot ticked quest parts: say so in the corner of the screen."""
        if not self.popup:
            return
        from .popup import ACCENT, MUTED

        lines = [(f"{h.after}/{h.target}" if h.target > 1 else "✓", h.text, ACCENT) for h in done]
        if unsure:
            lines += [("?", h.text, MUTED) for h in unsure]
        title = "Quest part done" if done else "Which one did you do?"
        names = list(dict.fromkeys(h.name for h in (done or unsure)))
        self.popup.show(title, " · ".join(names[:3]), [], lines[:4],
                        "Pick it in RaidReady" if unsure else "", self._cursor(), 5, corner=True)

    @staticmethod
    def _cursor():
        try:
            from .screen import ScreenSampler

            return ScreenSampler().cursor_pos()
        except Exception:
            return 0, 0

    def kit_reminder(self) -> None:
        """Ask you (in game and in the window) to open your tarkov.dev page during this raid."""
        from .popup import ACCENT, MUTED

        if self.popup:
            try:
                from .screen import ScreenSampler

                cursor = ScreenSampler().cursor_pos()
            except Exception:
                cursor = (0, 0)
            self.popup.show("Log the kit you're bringing", "Open your tarkov.dev page any time before this raid ends", [],
                            [("", KIT_NOTE, ACCENT),
                             ("", "Your phone works best; RaidReady keeps checking until the raid ends", MUTED)],
                            "", cursor, 12)
        payload = {"kind": "kit_reminder", "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.link.events.appendleft(payload)
        self.publish("gamelog", payload)

    @staticmethod
    def _in_background(fn) -> None:
        threading.Thread(target=fn, name="RaidRefresh", daemon=True).start()

    # -- price watch (the lists themselves are worked out in pricewatch.py) --

    def pricewatch_state(self, check: bool = False) -> dict:
        """Both lists and the settings. ``check``: if the prices changed since
        the last check, check again (in the background; the result is sent as
        a "pricewatch" event). ``version`` tells the window which of two
        states is newer: a quick check's event can overtake this answer."""
        cfg, prices, watch = self.app.config.watch, self.app.prices, self.watch
        if check and prices.items and prices.updated != self._watched_prices:
            self._watch_now(quiet=True)
        result = watch.result
        state = {k: result.get(k) for k in ("cheap", "high", "checked", "compared", "waiting", "error")}
        state.update(running=watch.running, pricesUpdated=prices.updated, version=self._watch_version,
                     settings={"enabled": cfg.enabled, "threshold": cfg.threshold, "minPrice": cfg.min_price})
        return state

    def _next_watch_version(self) -> None:
        with self._lock:
            self._watch_version += 1

    def pricewatch_change(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("bad request")
        cfg = self.app.config.watch
        if "enabled" in body:
            cfg.enabled = bool(body["enabled"])
        if "threshold" in body:
            cfg.threshold = round(_clamp(body["threshold"], 0.1, 0.9), 2)
        if "minPrice" in body:
            cfg.min_price = _clamp(body["minPrice"], 0, 100_000_000, int)
        self.app.save()
        if self.app.prices.items:
            self._watch_now(quiet=True)  # you're looking at the lists: no need to announce what's on them
        return self.pricewatch_state()

    def pricewatch_check(self) -> dict:
        if not self.app.prices.items:
            raise ValueError("Prices haven't been downloaded yet.")
        self._watch_now(quiet=True, budget=FETCHES_NOW)
        return self.pricewatch_state()

    def _watch_now(self, quiet: bool, budget: int = FETCHES_PER_CHECK) -> None:
        cfg, watch = self.app.config.watch, self.watch
        self._watched_prices = self.app.prices.updated

        def done(result: dict) -> None:
            if watch is self.watch:  # not a check of the other game mode's prices, finished after a switch
                self._next_watch_version()
                self.publish("pricewatch", dict(self.pricewatch_state(), new=result.get("new")))

        self._next_watch_version()
        watch.request(done, threshold=cfg.threshold, min_price=cfg.min_price, budget=budget, quiet=quiet)

    def _watch_after_update(self) -> None:
        """With the price watch on: a check after every price update. Not on
        an old price list kept from last time (it would announce deals that
        are long gone): the app downloads a new one first thing."""
        prices = self.app.prices
        if (self.app.config.watch.enabled and prices.items and prices.updated != self._watched_prices
                and prices.age < WATCH_FRESH):
            self._watch_now(quiet=False)

    def data_status(self) -> dict:
        prices = self.app.prices
        return {
            "datasets": self.store.status(),
            "prices": {"updated": prices.updated, "error": prices.error, "count": len(prices.items)},
        }

    def progress_snapshot(self) -> dict:
        return self.progress.snapshot()

    def progress_change(self, op) -> dict:
        snap = self.progress.apply(op)
        self.publish("progress", snap)
        return snap

    def markers_snapshot(self) -> dict:
        return self.markers.snapshot()

    def markers_change(self, op) -> dict:
        snap = self.markers.apply(op)
        self.publish("markers", snap)
        return snap

    def recent_scans(self) -> list:
        return list(self.scans)

    # -- story chapters (see story.py) ----------------------------------

    def story_data(self) -> dict:
        return story.payload()

    def pack_check(self, map_id: str) -> Optional[dict]:
        """When you queue for a map: what your raid plan needs you to bring.
        Shown next to the mouse (the game is still in the menus) and in the window."""
        tasks = self.store.snapshot("tasks")["data"]
        if not tasks or not self.app.config.logs.pack_check:
            return None
        kit = advisor.raid_kit(tasks, self.progress.snapshot(), map_id, self.store.snapshot("traders")["data"])
        lines = advisor.kit_lines(kit)
        if self.popup and (kit["bring"] or kit["quests"]):
            from .popup import ACCENT, MUTED

            try:
                from .screen import ScreenSampler

                cursor = ScreenSampler().cursor_pos()
            except Exception:
                cursor = (0, 0)
            name = next((m.get("name") for m in self.store.snapshot("maps")["data"] or [] if m.get("id") == map_id), "this map")
            what = "pinned" if kit["source"] == "pinned" else "accepted"
            notes = [("", line, ACCENT if "not ticked" in line else "") for line in lines] or [("", "Nothing special to bring.", MUTED)]
            if self.app.config.logs.profile and self.app.config.logs.kit_reminder:
                notes.append(("", KIT_NOTE, MUTED))
            self.popup.show(f"Pack check: {name}", f"{len(kit['quests'])} {what} quest{'s' if len(kit['quests']) != 1 else ''} here",
                            [], notes, "Back out of matching if you forgot something", cursor, 14)
        return dict(kit, lines=lines, shown=bool(self.popup and (kit["bring"] or kit["quests"])))

    # -- public profile from tarkov.dev (see playerprofile.py) ------------

    def _account_id(self) -> Optional[str]:
        return playerprofile.account_id(self._logs_folder())

    def profile_state(self) -> dict:
        mode = self.app.config.game_mode
        return {"enabled": self.app.config.logs.profile, "accountId": self._account_id(),
                "cached": self.profiles.cached(mode), **self.profile_status}

    def profile_change(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("bad request")
        if "enabled" in body:
            self.app.config.logs.profile = bool(body["enabled"])
            self.app.save()
        return self.profile_state()

    def profile_refresh(self, force: bool = False, quiet: bool = False) -> dict:
        """Fetch your profile and bring level, faction, achievements and the
        Hideout Management skill up to date (never lowers anything)."""
        mode = self.app.config.game_mode
        self.profile_status.update(running=True, error=None)
        try:
            aid = self._account_id()
            if not aid:
                raise ValueError("Couldn't find your account id in Tarkov's logs. Turn on the game log reader and start the game once.")
            result = self.profiles.fetch(aid, mode, self._item_names(), force=force)
            self._put_level_right_quietly()  # before the new one is applied, which only ever raises it
            self._apply_profile(mode, result.get("profile") or {})
            try:
                if self.kits_for(mode).record(result, self._flea_prices(), self.weapon_kinds(mode)):
                    log.info("Logged the kit you brought into this raid")
                    self.syncer.request("new kit snapshot", 15)
                    payload = {"kind": "kit_updated", "time": time.strftime("%Y-%m-%d %H:%M:%S")}
                    self.link.events.appendleft(payload)
                    self.publish("gamelog", payload)
            except Exception:
                log.exception("Couldn't save the kit snapshot")
            self.profile_status.update(running=False, error=None)
            self.publish("profile", self.profile_state())
            return self.profile_state()
        except Exception as exc:
            self.profile_status.update(running=False, error=str(exc))
            log.info("Profile from tarkov.dev failed: %s", exc)
            if quiet:
                return self.profile_state()
            raise ValueError(str(exc)) from None

    def put_level_right(self) -> None:
        """Versions before 1.20 misread the level in your profile, far too high.
        If that's the level RaidReady has, set the right one. Looked at once:
        after that, a level above your profile's (which can be days old) is one
        you set yourself."""
        mode, logs = self.app.config.game_mode, self.app.config.logs
        experience = ((self.profiles.cached(mode) or {}).get("profile") or {}).get("experience")
        if mode in logs.levels_checked or not experience:
            return
        levels = self.profiles.levels(self.profiles.client_for(mode))
        if not levels:
            return  # not downloaded: next time
        level, misread = playerprofile.level_for(experience, levels), playerprofile.misread_level(experience, levels)
        with self.link.lock:
            if mode != self.app.config.game_mode or mode in logs.levels_checked:
                return
            have = self.progress.snapshot()["player_level"]
            wrong = level + LEVEL_GAP <= have <= misread
            if wrong:
                self.publish("progress", self.progress.apply({"op": "profile", "player_level": level}))
            logs.levels_checked.append(mode)
        self.app.save()
        if wrong:
            log.info("Level put right: %d, not %d", level, have)
            payload = {"kind": "level_fixed", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "level": level, "was": have}
            self.link.events.appendleft(payload)
            self.publish("gamelog", payload)

    def _put_level_right_quietly(self) -> None:
        try:
            self.put_level_right()
        except Exception:
            log.info("Couldn't check the level read by older versions", exc_info=True)

    def _apply_profile(self, mode: str, p: dict) -> None:
        with self.link.lock:
            if mode != self.app.config.game_mode:
                return
            snap = self.progress.snapshot()
            change: dict = {"op": "profile"}
            if isinstance(p.get("level"), (int, float)) and p["level"] > snap["player_level"]:
                change["player_level"] = int(p["level"])
            side = str(p.get("side") or "").upper()
            if side in ("USEC", "BEAR") and side != snap["faction"]:
                change["faction"] = side
            hm = next((s["level"] for s in p.get("skills") or [] if s.get("id") == "HideoutManagement"), None)
            if isinstance(hm, int) and hm > snap["hideout_management"]:
                change["hideout_management"] = hm
            if len(change) > 1:
                snap = self.progress.apply(change)
            known = {a.get("id") for a in self.store.snapshot("achievements")["data"] or [] if isinstance(a, dict)}
            new = [a for a in p.get("achievements") or [] if (not known or a in known) and a not in snap["achievements"]
                   and isinstance(a, str) and progress_id(a)]
            if new:
                snap = self.progress.apply({"op": "achievements", "ids": new, "done": True})
            self.publish("progress", snap)

    # -- Claude Desktop (see mcp.py) --------------------------------------

    def claude_desktop_state(self) -> dict:
        from . import mcp

        return mcp.claude_desktop_status()

    def claude_desktop_install(self) -> dict:
        from . import mcp

        result = mcp.install_claude_desktop()
        log.info("Added RaidReady to Claude Desktop's config at %s", ", ".join(result["paths"]))
        return dict(mcp.claude_desktop_status(), installedNow=True)

    def claude_desktop_test(self) -> dict:
        from . import mcp

        result = mcp.self_test()
        log.info("Claude Desktop tool self-test: %s", result)
        return result

    # -- keys page: reading keys off a screenshot ----------------------------

    def _key_engine(self):
        """The OCR engine for reading keys (made the first time it's needed)."""
        with self._lock:
            if getattr(self, "_key_ocr", None) is None:
                from .ocr import create_ocr

                self._key_ocr = create_ocr()
            return self._key_ocr

    def keys_ocr_info(self) -> dict:
        try:
            engine = self._key_engine()
        except Exception as exc:
            return {"engine": None, "error": str(exc)}
        return {"engine": type(engine).__name__, "maxDimension": int(getattr(engine, "max_dimension", 2600))}

    def _key_matcher(self) -> keyrooms.KeyMatcher:
        items = self.app.prices.items
        if getattr(self, "_key_matcher_for", None) is not items:
            self._key_matcher_cache = keyrooms.KeyMatcher([i for i in items if "keys" in (i.tags or [])])
            self._key_matcher_for = items
        return self._key_matcher_cache

    def keys_read(self, gray: bytes, w: int, h: int, x: float = 0, y: float = 0, scale: float = 1) -> dict:
        """Keys read off a piece of a screenshot: ``gray`` is ``w`` x ``h`` grey
        pixels, the piece at (x, y) in the screenshot, enlarged ``scale`` times."""
        if not isinstance(gray, (bytes, bytearray)) or w <= 0 or h <= 0 or w * h != len(gray):
            raise ValueError("the picture's size doesn't match its pixels")
        if not 0.25 <= scale <= 8:
            raise ValueError("bad scale")
        engine = self._key_engine()
        limit = int(getattr(engine, "max_dimension", 2600))
        if max(w, h) > limit:
            raise ValueError(f"piece too big for the text reader ({limit} pixels at most)")
        if not self.app.prices.items:
            raise ValueError("Prices aren't downloaded yet, so RaidReady doesn't know the keys. Try again in a moment.")
        lines = engine.read(keyrooms.gray_to_bgra(bytes(gray)), w, h)
        matcher = self._key_matcher()
        found = []
        for hit in matcher.match(lines, (x, y), scale):
            key = matcher.keys[hit["id"]]
            found.append(dict(hit, name=key.name, shortName=key.short_name, icon=key.icon))
        return {"lines": [l.text for l in lines], "found": found}

    def keys_screenshot(self) -> Raw:
        """Your newest Tarkov screenshot (Documents\\Escape From Tarkov\\Screenshots)."""
        import os
        from urllib.parse import quote

        folder = screenshots.default_folder()
        best, when = None, 0.0
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    if entry.is_file() and entry.name.lower().endswith((".png", ".jpg", ".jpeg")):
                        t = entry.stat().st_mtime
                        if t > when:
                            best, when = entry, t
        except OSError:
            pass
        if best is None:
            raise ValueError(f"No Tarkov screenshots in {folder}. Press your screenshot key in game "
                             "(Print Screen by default) with your keys on screen, then try again.")
        with open(best.path, "rb") as fh:
            body = fh.read()
        ctype = "image/png" if best.name.lower().endswith(".png") else "image/jpeg"
        return Raw(body, ctype, {"Cache-Control": "no-store", "X-Shot-Name": quote(best.name), "X-Shot-Time": str(int(when))})

    def lightkeeper_state(self) -> dict:
        return {"checklist": advisor.lightkeeper_checklist(self.store.get("tasks", 20)["data"],
                                                           self.store.get("traders", 20)["data"],
                                                           self.progress.snapshot())}

    # -- "Ask Claude" export (see advisor.py) ----------------------------

    def _item_names(self) -> dict:
        names = {i.id: i.name for i in self.app.prices.items}
        for task in self.store.snapshot("tasks")["data"] or []:
            for o in task.get("objectives") or []:
                for ref in (o.get("items") or []) + [o.get("questItem"), o.get("markerItem"), o.get("item")]:
                    if isinstance(ref, dict) and ref.get("id") and ref.get("name"):
                        names.setdefault(ref["id"], ref["name"])
        return names

    def advisor_state(self) -> dict:
        """Keys your open quests need (to tick off), and your kit settings."""
        tasks = self.store.get("tasks", 30)["data"]
        maps = self.store.get("maps", 20)["data"]
        prog = self.progress.snapshot()
        found = advisor.open_quests(tasks or [], prog, maps or [], self.store.snapshot("traders")["data"])
        return {
            "settings": prog.get("advisor") or {},
            "keys": found["keys"],
            "available": found["available"],
            "maps": [{"name": name, "count": len(entries)} for name, entries in found["groups"].items()],
            "tasksLoaded": tasks is not None,
            "folder": str(advisor.export_folder()),
            "logs": str(self._logs_folder() or "") or None,
        }

    def _logs_folder(self):
        return self.link.folder or gamelogs.default_folder(self.app.config.logs.path)

    def advisor_text(self) -> str:
        history = advisor.history_for(self._logs_folder())
        for sale in (history.get("sales") or [])[:10]:  # sold something still needed?
            try:
                needs = self.item_needs(sale.get("itemId") or "", limit=2) if sale.get("mode") in (None, self.app.config.game_mode) else None
            except Exception:
                needs = None
            if needs:
                sale["needed"] = [text for _label, text in needs]
        prices = {i.id: {"flea": i.last_low or i.avg24h, "banned": i.flea_banned} for i in self.app.prices.items}
        return advisor.build(
            progress=self.progress.snapshot(),
            tasks=self.store.get("tasks", 30)["data"],
            stations=self.store.get("hideout", 20)["data"],
            maps=self.store.get("maps", 20)["data"],
            history=history,
            item_names=self._item_names(),
            game_mode=self.app.config.game_mode,
            app_version=__version__,
            traders=self.store.get("traders", 20)["data"],
            prices=prices,
            profile=self.profiles.cached(self.app.config.game_mode),
            kit=self.kit_lines(),
        )

    # -- your usual kit and loadout screenshots (see kits.py) ------------

    def kits_for(self, mode: str) -> kits.KitHistory:
        mode = mode if mode in ("regular", "pve") else "regular"
        with self._kits_lock:
            if mode not in self._kits:
                self._kits[mode] = kits.KitHistory(self.cfg_dir / f"kits_{mode}.json")
            return self._kits[mode]

    def weapon_kinds(self, mode: Optional[str] = None) -> dict:
        """Which guns are bolt-actions and pistols, from tarkov.dev's item
        categories. Loaded in the background the first time it's asked for
        (until then kits.py goes by the gun's name)."""
        mode = mode if mode in ("regular", "pve") else self.app.config.game_mode
        kinds = self._weapon_kinds.get(mode)
        if kinds:
            return kinds
        if time.time() - self._weapon_kinds_tried.get(mode, 0) > WEAPON_KINDS_RETRY:
            self._weapon_kinds_tried[mode] = time.time()

            client = self.store.client if mode == self.app.config.game_mode else None

            def load():
                try:
                    if client is None:
                        from .client import TarkovClient

                        self._weapon_kinds[mode] = staticapi.weapon_kinds(TarkovClient(mode))
                    else:
                        self._weapon_kinds[mode] = staticapi.weapon_kinds(client)
                    log.info("Weapon kinds from tarkov.dev: %d guns", len(self._weapon_kinds[mode]))
                except Exception as exc:
                    log.info("Couldn't get weapon kinds from tarkov.dev: %s", exc)

            self._in_background(load)
        return {}

    def _flea_prices(self) -> dict:
        return {i.id: (i.last_low or i.avg24h) for i in self.app.prices.items}

    def kit_lines(self, mode: Optional[str] = None) -> List[str]:
        mode = mode or self.app.config.game_mode
        shots = [e for e in self.shots.snapshot() if e.get("mode") in (None, mode)]
        return kits.export_lines(self.kits_for(mode).snapshot(), shots, self.weapon_kinds(mode))

    def kits_state(self) -> dict:
        mode = self.app.config.game_mode
        samples = self.kits_for(mode).snapshot()
        return {"average": kits.average(samples, self.weapon_kinds(mode)), "snapshots": len(samples),
                "latest": samples[-1] if samples else None,
                "shots": [{k: v for k, v in e.items() if k != "synced"} for e in self.shots.snapshot()[-12:]],
                "shotCount": len(self.shots.snapshot()), "lines": self.kit_lines(mode)}

    def loadout_shot(self) -> Optional[dict]:
        """Ctrl+Alt+L: save a picture of the Tarkov window (your gear screen)."""
        from .popup import ACCENT, BAD, MUTED

        cfg = self.app.config
        try:
            from .screen import ScreenSampler

            cursor = ScreenSampler().cursor_pos()
        except Exception:
            cursor = (0, 0)
        try:
            self.app._clear_popup()  # not in the picture
            bgra, w, h = loadoutshot.capture_game(cfg.process_names)
            data, ext = loadoutshot.encode(bgra, w, h)
            del bgra
            entry = self.shots.add(data, ext, cfg.game_mode, w, h)
            raid = self.link.raid_state()
            if raid:  # pressed in a raid: it's this raid's kit
                self.shots.attach_raid(raid.get("name") or raid.get("map"), raid.get("raidId"), cfg.game_mode)
            queued = self.syncer.request("loadout screenshot", 10)
        except Exception as exc:
            log.warning("Loadout screenshot failed: %s", exc)
            if self.popup:
                self.popup.show("Loadout screenshot failed", "", [], [("", str(exc), BAD)], "", cursor, 8)
            self.publish("gamelog", {"kind": "loadout_error", "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                                     "message": str(exc)})
            return None
        size = f"{len(data) / 1024:,.0f} KB"
        note = ("Sending it to your GitHub sync in a few seconds." if queued else
                "Saved on this PC. Turn on GitHub sync in Settings so Claude can see it.")
        if self.popup:
            self.popup.show("Loadout saved", f"{w}×{h} {ext.upper()} · {size}", [],
                            [("", note, MUTED if queued else ACCENT)], "", cursor, 5)
        payload = {"kind": "loadout", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "file": entry["file"],
                   "size": len(data), "synced": queued}
        self.link.events.appendleft(payload)
        self.publish("gamelog", payload)
        log.info("Saved loadout screenshot %s (%s)", entry["file"], size)
        return entry

    def shot_file(self, name: str):
        path = self.shots.path(name)
        if not path:
            raise KeyError("no such screenshot")
        ctype = "image/jpeg" if path.suffix == ".jpg" else "image/png"
        return Raw(path.read_bytes(), ctype, {"Cache-Control": "no-store"})

    # -- sync to a private GitHub repository (see cloudsync.py) ----------

    def _sync_token(self) -> str:
        try:
            return secretstore.unprotect(self.app.config.sync.token)
        except Exception as exc:
            log.warning("Couldn't read the saved GitHub token: %s", exc)
            return ""

    def _sync_ready(self) -> bool:
        s = self.app.config.sync
        return bool(s.enabled and s.repo and s.token)

    def _sync_files(self, reason: str):
        cfg = self.app.config
        files = {
            "README.md": cloudsync.REPO_README.encode("utf-8"),
            "raidready.md": self.advisor_text().encode("utf-8"),
        }
        history = {m: self.kits_for(m).snapshot()[-SYNC_KIT_SAMPLES:] for m in ("regular", "pve")}
        history = {m: s for m, s in history.items() if s}
        files["kit-history.json"] = json.dumps({"current": cfg.game_mode, "modes": history}, indent=1).encode("utf-8")
        entries = self.shots.snapshot()
        files[cloudsync.SHOTS_DIR + "index.json"] = json.dumps(
            [{k: v for k, v in e.items() if k != "synced"} for e in entries], indent=1).encode("utf-8")
        keep, new = set(), []
        for e in entries:
            path = cloudsync.SHOTS_DIR + e["file"]
            keep.add(path)
            if not e.get("synced"):
                try:
                    files[path] = (self.shots.folder / e["file"]).read_bytes()
                    new.append(e["file"])
                except OSError:
                    keep.discard(path)
        return files, keep, new

    def _sync_run(self, reason: str) -> Optional[dict]:
        s = self.app.config.sync
        token = self._sync_token()
        if not s.repo or not token:
            raise cloudsync.SyncError("Set the repository and token first.")
        gh = cloudsync.GitHub(s.repo, token)
        files, keep, new = self._sync_files(reason)
        result = gh.push(files, prune_dir=cloudsync.SHOTS_DIR, keep=keep, message=f"RaidReady: {reason}")
        del files
        self.shots.mark_synced(new)
        return result

    def _sync_status(self, status: dict) -> None:
        if not status.get("running"):
            self.app.config.sync.last = {k: status.get(k) for k in ("ok", "message", "time", "commit", "reason")}
            try:
                self.app.save()
            except OSError as exc:  # e.g. the file is busy for a moment; the next save catches up
                log.info("Couldn't save the sync result: %s", exc)
        self.publish("sync", self.sync_state())

    def sync_state(self) -> dict:
        s = self.app.config.sync
        repo = s.repo
        return {
            "enabled": s.enabled, "repo": repo, "token": secretstore.mask(self._sync_token()) or None,
            "keepShots": s.keep_shots, "running": bool(self.syncer.status.get("running")),
            "last": s.last or None, "url": f"https://github.com/{repo}" if repo else None,
            "shots": len(self.shots.snapshot()),
        }

    def sync_change(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("bad request")
        s = self.app.config.sync
        try:
            if "repo" in body:
                text = str(body["repo"] or "").strip()
                s.repo = cloudsync.parse_repo(text) if text else ""
            if "token" in body:
                value = str(body["token"] or "").strip()
                s.token = secretstore.protect(cloudsync.check_token(value)) if value else ""
        except cloudsync.SyncError as exc:
            raise ValueError(str(exc)) from None
        if "keepShots" in body:
            s.keep_shots = int(_clamp(body["keepShots"], 10, 2000, int))
            self.shots.set_keep(s.keep_shots)
        if "enabled" in body:
            s.enabled = bool(body["enabled"])
        self.app.save()
        if s.enabled and ("enabled" in body or "repo" in body or "token" in body):
            self.syncer.request("sync turned on", 3)
        return self.sync_state()

    def sync_now(self) -> dict:
        s = self.app.config.sync
        if not s.repo or not self._sync_token():
            raise ValueError("Set the repository and token first.")
        status = self.syncer.sync_now("sync now")
        if not status.get("ok"):
            raise ValueError(status.get("message") or "Sync failed")
        return self.sync_state()

    def sync_test(self) -> dict:
        s = self.app.config.sync
        token = self._sync_token()
        if not s.repo or not token:
            raise ValueError("Set the repository and token first.")
        try:
            info = cloudsync.GitHub(s.repo, token).info()
        except cloudsync.SyncError as exc:
            raise ValueError(str(exc)) from None
        if not info.get("private"):
            raise ValueError(f"{s.repo} is public. Make it private on GitHub first; RaidReady only syncs to private repositories.")
        if isinstance(info.get("permissions"), dict) and info["permissions"].get("push") is False:
            raise ValueError("The token can read this repository but not write to it. Give it Contents: Read and write.")
        return {"ok": True, "message": f"Connected to {info.get('full_name') or s.repo} (private)."}

    def profile_page(self) -> dict:
        """Open your profile on tarkov.dev in the browser: the site fetches a
        fresh copy from BSG (after its browser check), which RaidReady can
        then read. The window asks RaidReady to read it a little later."""
        import webbrowser

        aid = self._account_id()
        if not aid:
            raise ValueError("Couldn't find your account id in Tarkov's logs. Turn on the game log reader and start the game once.")
        mode = "pve" if self.app.config.game_mode == "pve" else "regular"
        url = f"https://tarkov.dev/players/{mode}/{aid}"
        webbrowser.open(url)
        if self.app.config.logs.profile:  # read the fresh copy once the page has had time to load
            mode = self.app.config.game_mode
            self._in_background(lambda: self._read_page_copy(mode))
        return {"url": url, "readIn": PAGE_RECHECKS[0]}

    def _read_page_copy(self, mode: str) -> None:
        """After opening your page: read the new copy a few times, until it shows up."""
        before, start = self._profile_key(mode), time.time()
        for delay in PAGE_RECHECKS:
            time.sleep(max(0.0, start + delay - time.time()))
            if mode != self.app.config.game_mode:
                return
            self.profile_refresh(force=True, quiet=True)
            if self._profile_key(mode) != before:
                return

    def profile_page_hotkey(self) -> None:
        """Ctrl+Alt+K: open your tarkov.dev page so it fetches a fresh profile."""
        try:
            self.profile_page()
        except Exception as exc:
            log.info("Ctrl+Alt+K: %s", exc)
            if self.popup:
                from .popup import BAD

                self.popup.show("Couldn't open your tarkov.dev page", "", [], [("", str(exc), BAD)], "", (0, 0), 8)

    def advisor_export(self) -> dict:
        text = self.advisor_text()
        path = advisor.save(text)
        log.info("Saved the Ask Claude export to %s", path)
        return {"path": str(path), "name": path.name, "folder": str(path.parent), "text": text,
                "bytes": len(text.encode("utf-8"))}

    def advisor_open_folder(self) -> dict:
        folder = advisor.export_folder()
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            import os

            os.startfile(str(folder))  # noqa: S606 - our own folder, opened in Explorer
        return {"folder": str(folder)}

    # -- display --------------------------------------------------------

    def display_state(self) -> dict:
        app, cfg = self.app, self.app.config
        ctl = app.controller
        return {
            "profiles": {name: p.to_dict() for name, p in cfg.profiles.items()},
            "active": cfg.active_profile,
            "builtin": list(BUILTIN_PROFILES),
            "foregroundOnly": cfg.foreground_only,
            "auto": asdict(cfg.auto),
            "scan": asdict(cfg.scan),
            "paused": app.watcher.paused,
            "preview": app.watcher.force,
            "status": app.watcher.status,
            "amd": bool(ctl.color),
            "gamma": bool(ctl.gamma),
            "displays": self._displays,
            "hotkeys": cfg.hotkeys,
            "hotkeysTaken": list(app.hotkeys.failed) if app.hotkeys else [],
            "ocr": self._ocr_engine,
        }

    def display_change(self, op) -> dict:
        if not isinstance(op, dict):
            raise ValueError("bad request")
        app, cfg, kind = self.app, self.app.config, op.get("op")
        name = op.get("name")
        if kind == "select":
            if name not in cfg.profiles:
                raise KeyError(f"no profile {name}")
            app.select_profile(name)
        elif kind == "save_profile":
            if name not in cfg.profiles:
                raise KeyError(f"no profile {name}")
            v = op.get("profile") or {}
            cfg.profiles[name] = Profile(
                brightness=_opt(v.get("brightness"), -100, 100),
                contrast=_opt(v.get("contrast"), 0, 200),
                saturation=_opt(v.get("saturation"), 0, 200),
                hue=_opt(v.get("hue"), -180, 180),
                temperature=_opt(v.get("temperature"), 1000, 12000),
                gamma=round(_clamp(v.get("gamma", 1.0), 0.3, 3.0), 2),
            )
            app.save()
            app.watcher.refresh()
        elif kind == "new_profile":
            name = (name or "").strip()
            if not name or len(name) > 30:
                raise ValueError("profile name must be 1-30 characters")
            if name in cfg.profiles:
                raise ValueError(f"'{name}' already exists")
            base = cfg.profiles.get(op.get("copy_of")) or cfg.profile
            cfg.profiles[name] = Profile.from_dict(base.to_dict())
            app.select_profile(name)
        elif kind == "delete_profile":
            if name not in cfg.profiles or len(cfg.profiles) <= 1:
                raise ValueError("can't delete that profile")
            del cfg.profiles[name]
            if cfg.active_profile == name:
                cfg.active_profile = next(iter(cfg.profiles))
            app.save()
            app.watcher.refresh()
        elif kind == "reset_profile":
            if name not in BUILTIN_PROFILES:
                raise ValueError("only built-in profiles can be reset")
            cfg.profiles[name] = Profile.from_dict(BUILTIN_PROFILES[name].to_dict())
            app.save()
            app.watcher.refresh()
        elif kind == "preview":
            app.watcher.force = bool(op.get("on"))
            app.watcher.refresh()
        elif kind == "pause":
            app.watcher.paused = bool(op.get("on"))
            app.watcher.refresh()
        elif kind == "foreground_only":
            cfg.foreground_only = bool(op.get("on"))
            app.save()
            app.watcher.refresh()
        elif kind == "auto":
            s, a = op.get("settings") or {}, cfg.auto
            if "enabled" in s:
                a.enabled = bool(s["enabled"])
            for key, lo, hi, kind_ in (("dark_level", 0, 1, float), ("bright_level", 0, 1, float),
                                       ("gamma_boost", 0, 1.5, float), ("brightness_boost", 0, 60, int),
                                       ("response_seconds", 0.2, 10, float)):
                if key in s:
                    setattr(a, key, _clamp(s[key], lo, hi, kind_))
            app.save()
            app.watcher.refresh()
        elif kind == "scan":
            s, sc = op.get("settings") or {}, cfg.scan
            if "debug" in s:
                sc.debug = bool(s["debug"])
            if "popup_seconds" in s:
                sc.popup_seconds = _clamp(s["popup_seconds"], 2, 30)
            if "popup_scale" in s:
                sc.popup_scale = round(_clamp(s["popup_scale"], 0.7, 2.0), 2)
                self._popup_sample()
            if "hover" in s:
                sc.hover = bool(s["hover"])
            if "hover_delay" in s:
                sc.hover_delay = round(_clamp(s["hover_delay"], 0.15, 2.0), 2)
            app.save()
        else:
            raise ValueError(f"unknown display change {kind!r}")
        state = self.display_state()
        self.publish("display", state)
        return state

    # -- settings -------------------------------------------------------

    def settings_change(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("bad request")
        cfg = self.app.config
        if "keepRunning" in body:
            cfg.keep_running = bool(body["keepRunning"])
            self.app.save()
        if "gameMode" in body:
            if body["gameMode"] not in ("regular", "pve"):
                raise ValueError("game mode must be regular or pve")
            self.set_game_mode(body["gameMode"])
        return self.bootstrap()

    def set_game_mode(self, mode: str) -> None:
        app, cfg = self.app, self.app.config
        if mode == cfg.game_mode:
            return
        prices = PriceDB(self.cfg_dir / f"prices_{mode}.json", mode)
        store, progress = self._make_store(mode), Progress(self.cfg_dir / f"progress_{mode}.json")
        watch = self._make_watch(mode, prices, store)
        # All at once, so a quest read from the game logs meanwhile can't be
        # saved into the other mode's progress.
        with self.link.lock:
            cfg.game_mode = mode
            old, app.prices = app.prices, prices
            self.store, self.progress = store, progress
            self.watch, self._watched_prices = watch, 0.0
            app.scanner = None
        app.save()
        old.stop()
        prices.start()
        log.info("Game mode -> %s", mode)
        self.publish("reload", {"gameMode": mode})

    # -- updates --------------------------------------------------------

    def update_check(self, force: bool = False) -> dict:
        last = self.updater.last_check
        if force or not last or time.time() - last.get("checked", 0) > 3600:
            last = self.updater.check()
        return last

    def update_apply(self) -> dict:
        if self.update_status["running"]:
            return dict(self.update_status)

        def say(message: str, **extra) -> None:
            self.update_status.update(message=message, **extra)
            self.publish("update", dict(self.update_status))

        def run() -> None:
            self.update_status.update(running=True, error=None, done=False)
            try:
                self.updater.apply(say)
                say("Update installed. Restarting...", done=True)
                time.sleep(1.0)
                self.restart()
            except Exception as exc:
                log.warning("Update failed: %s", exc)
                say("Update failed.", error=str(exc), running=False)

        threading.Thread(target=run, name="Update", daemon=True).start()
        return {"running": True, "message": "Starting update..."}

    def restart(self) -> None:
        self.publish("restarting", {})
        self.updater.restart(["gui", "--restarted", "--no-window", "--port", str(self.server.port)])
        self.stop_event.set()

    def quit(self) -> None:
        threading.Timer(0.3, self.stop_event.set).start()

    # -- price checks ---------------------------------------------------

    def item_needs(self, item_id: str, limit: int = 6) -> Optional[List[tuple]]:
        """Open quests and unbuilt hideout levels that still need an item;
        None when the quest/hideout data hasn't been downloaded."""
        tasks = self.store.snapshot("tasks")["data"]
        stations = self.store.snapshot("hideout")["data"]
        if tasks is None and stations is None:
            return None
        prog = self.progress.snapshot()
        done, faction = set(prog["tasks"]), prog["faction"]
        out = []
        for task in tasks or []:
            if task["id"] in done or task.get("factionName") not in (None, "Any", faction):
                continue
            count, fir = 0, False
            for obj in task.get("objectives") or []:
                if obj.get("type") not in NEED_TYPES:
                    continue
                ids = [i["id"] for i in obj.get("items") or [] if i] + (
                    [obj["markerItem"]["id"]] if obj.get("markerItem") else [])
                if item_id in ids:
                    count = max(count, obj.get("count") or 1)
                    fir = fir or bool(obj.get("foundInRaid"))
            if count:
                trader = (task.get("trader") or {}).get("name", "")
                out.append(("QUEST", f"{task['name']} x{count}{' FiR' if fir else ''}  ({trader})"))
        for station in stations or []:
            built = prog["hideout"].get(station["id"], 0)
            for level in station.get("levels") or []:
                if level["level"] <= built:
                    continue
                for req in level.get("itemRequirements") or []:
                    if (req.get("item") or {}).get("id") == item_id:
                        out.append(("HIDEOUT", f"{station['name']} {level['level']} x{req.get('count', 1)}"))
        if len(out) > limit:
            out = out[:limit] + [("", f"+{len(out) - limit} more")]
        return out

    def _scan_entry(self, result) -> dict:
        entry = {"time": time.time(), "lines": result.lines, "error": result.error, "item": None}
        if result.match:
            item = result.match.item
            entry.update(item={"id": item.id, "name": item.name, "short": item.short_name},
                         score=result.match.score, text=result.match.text, guess=bool(getattr(result.match, "guess", False)))
        if result.debug_file:
            entry["debugFile"] = str(result.debug_file)
        return entry

    def _popup_sample(self) -> None:
        """The popup size changed: show one that size next to the mouse."""
        if not self.popup:
            return
        from .popup import ACCENT, GOOD, MUTED

        self.popup.scale = self.app.config.scan.popup_scale
        try:
            from .screen import ScreenSampler

            cursor = ScreenSampler().cursor_pos()
        except Exception:
            cursor = (0, 0)
        self.popup.show("Popup size", "What a price check looks like in game", [
            ("Flea", f"{rub(452000)}   lowest {rub(431000)}", ACCENT), ("Trader", f"Mechanic  {rub(186000)}", ""),
            ("Per slot", rub(226000), ""), ("Sell to", "Flea Market", GOOD),
        ], [("", "An example, not a real price", MUTED)], "", cursor, 3)

    def _popup(self, result, seconds: Optional[float] = None) -> None:
        if not self.popup:
            return
        seconds = seconds or self.app.config.scan.popup_seconds
        from .popup import ACCENT, BAD, GOOD, MUTED

        if result.match:
            item = result.match.item
            size = item.size or (f"{item.slots} slots" if item.slots > 1 else "1 slot")
            rows = []
            if item.flea_banned:
                rows.append(("Flea", "Can't be sold on flea", MUTED))
            else:
                low = f"   lowest {rub(item.last_low)}" if item.last_low else ""
                rows.append(("Flea", f"{rub(item.flea_price)}{low}", ACCENT))
            if item.best_trader:
                rows.append(("Trader", f"{item.best_trader}  {rub(item.best_trader_price)}", ""))
            rows.append(("Per slot", rub(item.per_slot), ""))
            rows.append(("Sell to", item.best_place, GOOD))
            needs = self.item_needs(item.id)
            if needs is None:  # quest data not downloaded: use the price list's notes
                notes = [("QUEST", q, ACCENT) for q in item.quests[:4]] + [("HIDEOUT", h, ACCENT) for h in item.hideout[:3]]
            else:
                notes = [(label, text, ACCENT) for label, text in needs] or [
                    ("", "Not needed for your open quests or hideout", MUTED)]
            footer = f"Read “{result.match.text}” · {result.match.score:.0%} sure"
            if getattr(result.match, "guess", False):
                footer += " · best guess, check the name"
            self.popup.show(item.name, f"{item.short_name}  ·  {size}", rows, notes, footer, result.cursor, seconds)
        elif result.error:
            self.popup.show("Price check failed", "", [], [("", result.error, BAD)], "", result.cursor, seconds)
        else:
            read = ", ".join(result.lines[:3])[:90] or "nothing"
            notes = [("", result.hint, MUTED)] if getattr(result, "hint", "") else []
            self.popup.show("Couldn't identify the item", "", [], notes + [
                ("", f"Read: {read}", MUTED),
                ("", "Rest the mouse on the item until its name pops up, then press Ctrl+Alt+P again.", MUTED),
            ], "", result.cursor, seconds)

    # -- background loops -----------------------------------------------

    def _scan_loop(self) -> None:
        import queue

        while not self.stop_event.is_set():
            try:
                result = self.app.scan_results.get(timeout=0.5)
            except queue.Empty:
                continue
            entry = self._scan_entry(result)
            self.scans.appendleft(entry)
            self.publish("scan", entry)
            with self._hover_lock:
                self._hover_item = None  # this popup replaces a hover one; moving the mouse mustn't hide it
            try:
                self._popup(result)
            except Exception:
                log.exception("popup failed")

    # -- hover price check (the watcher itself is in hover.py) -----------

    def _hover_result(self, result) -> None:
        """A hover check read an item's tooltip: show its price and note it."""
        item = result.match.item
        with self._hover_lock:
            showing = self._hover_item == item.id and self.popup is not None and self.popup.rect is not None
            self._hover_item = item.id
        if not showing:  # moving a little over the same item mustn't make the popup flicker
            try:
                self._popup(result, HOVER_POPUP_SECONDS)
            except Exception:
                log.exception("popup failed")
        last = self.scans[0] if self.scans else {}
        if not (last.get("auto") and (last.get("item") or {}).get("id") == item.id):
            entry = self._scan_entry(result)
            entry["auto"] = True
            self.scans.appendleft(entry)
            self.publish("scan", entry)

    def _hover_leave(self) -> None:
        with self._hover_lock:
            had, self._hover_item = self._hover_item, None
        if had and self.popup:
            self.popup.hide_soon()

    def _hover_toggled(self, on: bool) -> None:
        """Ctrl+Alt+H: say so next to the mouse, and update the app window."""
        with self._hover_lock:
            self._hover_item = None
        if self.popup:
            from .popup import MUTED

            try:
                from .screen import ScreenSampler

                cursor = ScreenSampler().cursor_pos()
            except Exception:
                cursor = (0, 0)
            note = "Rest the mouse on an item to see what it's worth." if on else "Ctrl+Alt+P still checks the item under the mouse."
            self.popup.show(f"Hover price check {'on' if on else 'off'}", "", [], [("", note, MUTED)],
                            f"Ctrl+Alt+H turns it {'off' if on else 'on'}", cursor, 2.5)
        self.publish("display", self.display_state())

    def _popup_rect(self):
        """Our popup's place on screen (a little larger), to leave out of captures."""
        rect = self.popup.rect if self.popup else None
        if not rect:
            return None
        x, y, w, h = rect
        return x - 4, y - 4, w + 8, h + 8

    def _monitor_loop(self) -> None:
        last_state, reopened, last_check = None, False, 0.0
        while not self.stop_event.wait(0.5):
            state = self.state()
            if state != last_state:
                self.publish("state", state)
                last_state = state
            self._watch_after_update()
            try:
                self.link.check_scav()
                self.link.note_read()
            except Exception:  # this loop also notices when the window closes: it has to go on
                log.exception("a background check failed")
            now = time.time()
            with self._lock:
                clients, ever, left = self._clients, self._ever_connected, self._last_left
            if not clients:
                if ever and left and now - left > CLOSE_GRACE and not self.app.config.keep_running:
                    log.info("Window closed; quitting")
                    self.stop_event.set()
                elif not ever and not reopened and now - self._started > REOPEN_AFTER:
                    reopened = True
                    open_window(self.server.url)
            if now - last_check > UPDATE_CHECK_EVERY and now - self._started > 5:
                last_check = now
                threading.Thread(target=self.update_check, kwargs={"force": True}, daemon=True).start()

    def run(self) -> None:
        self.app.start()
        self.server.start()
        for target, name in ((self._scan_loop, "ScanResults"), (self._monitor_loop, "Monitor")):
            threading.Thread(target=target, name=name, daemon=True).start()
        self.link.start_logs()
        threading.Thread(target=self.link.auto_import, name="TrackerImport", daemon=True).start()
        self.syncer.start()
        self.syncer.request("app started", 90)
        if self.app.config.logs.profile:
            threading.Thread(target=lambda: self.profile_refresh(quiet=True), name="Profile", daemon=True).start()
        threading.Thread(target=self._put_level_right_quietly, name="Level", daemon=True).start()
        if self.open_on_start:
            log.info("Opened %s", open_window(self.server.url))
        from .popup import create_host

        self.popup = create_host()
        try:
            if self.popup:
                self.popup.scale = self.app.config.scan.popup_scale
                self.popup.run(self.stop_event)
            else:
                while not self.stop_event.wait(0.5):
                    pass
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        self.stop_event.set()
        self.syncer.stop()
        self.link.stop_logs()
        # Release the hotkeys and put the display back before freeing the port:
        # a restarted copy starts as soon as the port is free, and must find
        # the hotkeys available and not have its display settings undone.
        try:
            self.app.shutdown()
        finally:
            try:
                self.server.stop()
            except Exception:
                pass


def main(open_on_start: bool = True, restarted: bool = False, port: Optional[int] = None) -> int:
    port = port or load_config().port
    if not restarted:
        running = find_running(port)
        if running:  # already open: just show another window
            log.info("Already running (version %s); opening a window", running.get("version"))
            open_window(f"http://127.0.0.1:{port}/")
            return 0
    WebApp(open_on_start=open_on_start, restarted=restarted, port=port).run()
    return 0
