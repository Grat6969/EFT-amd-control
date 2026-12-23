"""Reads Escape from Tarkov's own log files (read-only).

The game writes plain-text logs to <install folder>/Logs, one folder per
game session. This module finds that folder, follows the current session's
logs as they grow, and turns a few kinds of lines into events:

  * session mode (PvP / PvE)
  * quest started / failed / finished
  * loading into a raid (which map), the raid starting, and leaving it
  * a flea market item sold
  * insurance coming back

There's no line for one part of a quest being done, for surviving a raid, or
for hideout builds.

It can also read every session still on disk for a short raid history
(map, time, queue, length, ping) for the "Ask Claude" export.

It only ever opens the log files for reading. It never touches the game's
memory, process or other files.
"""

from __future__ import annotations

import codecs
import json
import logging
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

log = logging.getLogger(__name__)

STEAM_APP_ID = "3932890"
UNINSTALL_KEYS = [
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\EscapeFromTarkov",
    rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App {STEAM_APP_ID}",
]
ROUBLES = "5449016a4bdc2d6f028b456f"
FLEA_SOLD_TEMPLATE = "5bdabfb886f7743e152e867e"
QUEST_STATUS = {10: "started", 11: "failed", 12: "finished"}
FLEA_MESSAGE, INSURANCE_MESSAGE = 4, 8
MODES = {"regular": "regular", "pvp": "regular", "pve": "pve", "pvpseason": "seasonal", "seasonal": "seasonal",
         "szn": "seasonal"}

# "2025-11-20 19:45:12.345 +01:00|1.0.0.1.39390|Info|application|Session mode: Regular"
HEADER = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})(?:\.\d+)?(?: [+-]\d{2}:\d{2})?\|(.*)$")
LOG_FILE = re.compile(r"(application|notifications|network-connection)(?:_\d+)?\.log$", re.IGNORECASE)
STATS = re.compile(r"Statistics \(address:\s*([0-9.]+):\d+,\s*rtt:\s*([0-9.]+),\s*lose:\s*(\d+)")
SESSION_FOLDER = re.compile(r"^log_(\d{4})\.(\d{1,2})\.(\d{1,2})_(\d{1,2})-(\d{1,2})-(\d{1,2})")


@dataclass
class Event:
    kind: str                 # "mode" | "account" | "matching" | "quest" | "raid" | "raid_starting" |
    #                           "raid_started" | "raid_end" | "flea" | "insurance"
    time: str                 # "2025-11-20 19:45:12" as written in the log (local time)
    data: Dict = field(default_factory=dict)
    mode: Optional[str] = None  # game mode the event happened in, when known

    def to_dict(self) -> dict:
        return {"kind": self.kind, "time": self.time, "mode": self.mode, **self.data}


# -- finding the logs ---------------------------------------------------------------

def _registry_values(paths: Iterable[str], names: Iterable[str]) -> List[str]:
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            for path in paths:
                try:
                    with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as key:
                        for name in names:
                            try:
                                value, _ = winreg.QueryValueEx(key, name)
                            except OSError:
                                continue
                            value = value.strip().strip('"') if isinstance(value, str) else ""
                            if value and value not in found:
                                found.append(value)
                except OSError:
                    continue
    return found


def _steam_install_dirs() -> List[Path]:
    dirs = []
    for root in _registry_values([r"SOFTWARE\Valve\Steam"], ["SteamPath", "InstallPath"]):
        root_path = Path(root)
        libraries = [root_path]
        vdf = root_path / "steamapps" / "libraryfolders.vdf"
        try:
            for match in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace")):
                libraries.append(Path(match.group(1).replace("\\\\", "\\")))
        except OSError:
            pass
        for lib in libraries:
            manifest = lib / "steamapps" / f"appmanifest_{STEAM_APP_ID}.acf"
            try:
                m = re.search(r'"installdir"\s+"([^"]+)"', manifest.read_text(encoding="utf-8", errors="replace"))
                if m:
                    dirs.append(lib / "steamapps" / "common" / m.group(1))
            except OSError:
                pass
            dirs.append(lib / "steamapps" / "common" / "Escape from Tarkov")
    return dirs


def logs_folder_in(install: Path) -> Optional[Path]:
    for candidate in (install / "Logs", install / "build" / "Logs"):
        if candidate.is_dir():
            return candidate
    return None


def find_logs_folder() -> Optional[Path]:
    """The game's Logs folder, from the launcher or Steam install, if found."""
    if sys.platform != "win32":
        return None
    installs = [Path(p) for p in _registry_values(UNINSTALL_KEYS, ["InstallLocation"])] + _steam_install_dirs()
    for install in installs:
        folder = logs_folder_in(install)
        if folder:
            return folder
    return None


def session_time(folder: Path) -> Optional[tuple]:
    """When a session started, from its folder name ("log_2025.11.20_9-45-12_<version>";
    the hour isn't zero-padded, so names don't sort as text)."""
    m = SESSION_FOLDER.match(folder.name)
    return tuple(int(g) for g in m.groups()) if m else None


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def session_folders(logs: Path) -> List[Path]:
    """Session folders, oldest first, ordered by the time in their names like
    TarkovMonitor does. Other folders are ignored unless no name has a time."""
    try:
        folders = [p for p in logs.iterdir() if p.is_dir()]
    except OSError:
        return []
    named = sorted((session_time(p), p.name, p) for p in folders if session_time(p))
    if named:
        return [p for _, _, p in named]
    return sorted(folders, key=lambda p: (_mtime(p), p.name))


def log_files(session: Path) -> List[Path]:
    try:
        return sorted(p for p in session.iterdir() if p.is_file() and LOG_FILE.search(p.name))
    except OSError:
        return []


# -- parsing ---------------------------------------------------------------------------

def split_entries(text: str) -> List[tuple]:
    """(date time, header text, body) for each entry. The body holds any lines
    after the header, e.g. a JSON block."""
    entries = []
    for line in text.splitlines():
        m = HEADER.match(line.lstrip("﻿"))
        if m:
            entries.append([f"{m.group(1)} {m.group(2)}", m.group(3), []])
        elif entries:
            entries[-1][2].append(line)
    return [(t, header, "\n".join(body).strip()) for t, header, body in entries]


def _json(body: str):
    if not body.startswith("{"):
        return None
    try:
        return json.loads(body)
    except ValueError:
        return None


# The logs aren't a published format and can change with any game patch, so
# every field is checked for the type it should have before it's used.
def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def parse_entry(when: str, header: str, body: str) -> Optional[Event]:
    if "Session mode:" in header:
        m = re.search(r"Session mode:\s*([^\s|]+)", header)
        mode = MODES.get(m.group(1).lower(), "unknown") if m else "unknown"
        return Event("mode", when, {"gameMode": mode}, mode)
    if "scene preset path:" in header:
        # Written a couple of seconds after you press Ready, before the queue:
        # "scene preset path:maps/customs_preset.bundle rcid:bigmap.scenespreset.asset"
        m = re.search(r"rcid:([A-Za-z0-9_-]+)\.scenespreset", header)
        return Event("matching", when, {"map": m.group(1) if m else None})
    if "CompleteSelectedProfile ProfileId:" in header:
        # Your PMC's profile id: a raid on another profile id is a Scav raid.
        m = re.search(r"ProfileId:\s*([0-9a-f]{24})", header)
        return Event("account", when, {"profileId": m.group(1)}) if m else None
    if "TRACE-NetworkGameCreate profileStatus" in header:
        loc = re.search(r"Location:\s*([^,'\s]+)", header)
        raid = re.search(r"shortId:\s*([A-Za-z0-9]+)", header)
        pid = re.search(r"Profileid:\s*([0-9a-f]{24})", header)
        data = {
            "map": loc.group(1) if loc else None,
            "online": "RaidMode: Online" in header,
            "raidId": raid.group(1) if raid else None,
        }
        if pid:
            data["profileId"] = pid.group(1)
        return Event("raid", when, data)
    last = header.rsplit("|", 1)[-1]
    if last.startswith("GameStarting"):  # the countdown before a PMC raid
        return Event("raid_starting", when)
    if last.startswith("GameStarted"):   # you can move: the raid's clock is running
        return Event("raid_started", when)
    if "Got notification | UserMatchOver" in header:
        data = _dict(_json(body))
        return Event("raid_end", when, {"map": data.get("location"), "raidId": data.get("shortId")})
    if "network-connection|" in header and "Statistics (address:" in header:
        # Written once when the game drops its connection to a raid server: the
        # one sign of a raid ending that's there every time (the game often
        # doesn't send UserMatchOver).
        m = STATS.search(header)
        data = {"map": None, "raidId": None}
        if m:
            data.update(ping=round(float(m.group(2))), loss=int(m.group(3)))
        return Event("raid_end", when, data)
    if "Got notification | ChatMessageReceived" in header:
        message = _dict(_dict(_json(body)).get("message"))
        kind = message.get("type")
        template = message.get("templateId")
        template = template if isinstance(template, str) else ""
        if isinstance(kind, int) and kind in QUEST_STATUS and template:
            return Event("quest", when, {"questId": template.split(" ")[0], "status": QUEST_STATUS[kind]})
        if kind == INSURANCE_MESSAGE:
            items = [i for i in _list(_dict(message.get("items")).get("data")) if isinstance(i, dict)]
            inside = {i.get("_id") for i in items}  # attachments and what's in a rig hang off another item
            keep = _count(message.get("maxStorageTime"))
            return Event("insurance", when, {"map": _dict(message.get("systemData")).get("location"),
                                             "count": sum(1 for i in items if i.get("parentId") not in inside),
                                             "hours": round(keep / 3600) or None})
        if kind == FLEA_MESSAGE and template.split(" ")[0] == FLEA_SOLD_TEMPLATE:
            sold = _dict(message.get("systemData"))
            roubles = sum(
                _count(_dict(i.get("upd")).get("StackObjectsCount"))
                for i in _list(_dict(message.get("items")).get("data"))
                if isinstance(i, dict) and i.get("_tpl") == ROUBLES
            )
            return Event("flea", when, {"itemId": sold.get("soldItem"), "count": _count(sold.get("itemCount")) or 1,
                                        "buyer": sold.get("buyerNickname"), "roubles": roubles})
    return None


def parse_text(text: str, mode: Optional[str] = None) -> List[Event]:
    """Events in a block of log text; ``mode`` is the session mode so far."""
    events = []
    for when, header, body in split_entries(text):
        try:
            ev = parse_entry(when, header, body)
        except Exception:  # one odd entry must never lose the others
            log.debug("skipped a log entry at %s: %s", when, header[:120], exc_info=True)
            continue
        if not ev:
            continue
        if ev.kind == "mode":
            mode = ev.mode
        else:
            ev.mode = mode
        events.append(ev)
    return events


def _entry_complete(header: str, body: str) -> bool:
    """Can the last entry in a file be handled yet, or might more of it follow?"""
    if body:
        return _json(body) is not None
    return "Got notification" not in header  # notifications are followed by JSON


# -- following the current session -------------------------------------------------------

class _FileTail:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.offset = 0
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.buffer = ""

    def read_new(self) -> str:
        try:
            size = self.path.stat().st_size
        except OSError:
            return ""
        if size < self.offset:  # file was replaced
            self.offset, self.buffer = 0, ""
            self.decoder.reset()
        if size == self.offset:
            return ""
        with open(self.path, "rb") as fh:  # shared read; the game keeps writing
            fh.seek(self.offset)
            data = fh.read(size - self.offset)
        self.offset += len(data)
        return self.decoder.decode(data)

    def complete_text(self) -> str:
        """New text that forms whole entries; an unfinished last entry waits."""
        self.buffer += self.read_new()
        if not self.buffer:
            return ""
        starts = [m.start() for m in re.finditer(r"(?m)^﻿?\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", self.buffer)]
        if not starts:
            return ""
        last = starts[-1]
        tail = self.buffer[last:]
        entries = split_entries(tail)
        if entries and tail.endswith("\n") and _entry_complete(entries[0][1], entries[0][2]):
            done, self.buffer = self.buffer, ""
        else:
            done, self.buffer = self.buffer[:last], tail
        return done


class LogFollower:
    """Follows the newest session folder and reports events.

    The newest session already on disk is read in full first (``history``
    events); after that only new lines produce live events.
    """

    def __init__(self, folder: Path, on_event: Callable[[Event, bool], None], poll: float = 2.0) -> None:
        self.folder = folder
        self.on_event = on_event
        self.poll = poll
        self.session: Optional[Path] = None
        self.modes: List[tuple] = []  # (time, mode) changes seen in this session
        self.tails: Dict[Path, _FileTail] = {}
        self.last_event: Optional[Event] = None
        self.error: Optional[str] = None
        self._stop = threading.Event()
        self._start_lock = threading.Lock()
        self._check_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Start following, unless it was stopped before it got here."""
        with self._start_lock:
            if self._stop.is_set():
                return
            self._thread = threading.Thread(target=self._run, name="GameLogs", daemon=True)
            self._thread.start()

    def stop(self, wait: bool = True) -> None:
        """Stop following; by default waits for a read in progress to finish
        so a replacement follower can't report the same lines twice."""
        with self._start_lock:
            self._stop.set()
            thread = self._thread
        if wait and thread and thread is not threading.current_thread():
            thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
                self.error = None
            except Exception as exc:  # keep following whatever happens
                self.error = str(exc)
                log.debug("game log reader: %s", exc, exc_info=True)
            self._stop.wait(self.poll)

    @property
    def mode(self) -> Optional[str]:
        """The game mode Tarkov is in now, as far as the logs say."""
        return self.modes[-1][1] if self.modes else None

    def mode_at(self, when: str) -> Optional[str]:
        """Mode in effect at a log time. Files are read one after another, so
        a quest in the notifications log must not pick up a mode switch the
        application log recorded later."""
        earlier = [m for t, m in self.modes if t <= when]
        if earlier:
            return earlier[-1]
        return self.modes[0][1] if self.modes else None

    def check(self) -> None:
        with self._check_lock:
            self._check()

    def _check(self) -> None:
        sessions = session_folders(self.folder)
        if not sessions:
            return
        newest = sessions[-1]
        history = False
        if newest != self.session:
            history = self.session is None  # first look: what's there already is history
            self.session, self.tails, self.modes = newest, {}, []
            log.info("Following game logs in %s", newest.name)
        files = log_files(newest)
        # Application log first: it carries the session mode.
        files.sort(key=lambda p: (0 if "application" in p.name.lower() else 1, p.name))
        for path in files:
            tail = self.tails.setdefault(path, _FileTail(path))
            text = tail.complete_text()
            if not text:
                continue
            for ev in parse_text(text):
                if ev.kind == "mode":
                    self.modes.append((ev.time, ev.mode))
                    self.modes.sort(key=lambda m: m[0])
                else:
                    ev.mode = self.mode_at(ev.time)
                self.last_event = ev
                try:
                    self.on_event(ev, history)
                except Exception:  # the text is already read: don't drop the events after it
                    log.warning("Handling a %s event from the game log failed", ev.kind, exc_info=True)


# -- reading old sessions ------------------------------------------------------------------

APP_LOG_SCAN_BYTES = 4 * 1024 * 1024    # the session mode is near the start
NOTIFICATION_SCAN_BYTES = 64 * 1024 * 1024


def _read_head(path: Path, limit: int) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def session_quests(session: Path) -> Optional[List[Event]]:
    """Quests started, failed and finished in one session, oldest first, each
    with its game mode. None for a session the game didn't get going in."""
    files = log_files(session)
    modes = []  # (time, mode) in the order they were chosen
    for path in (p for p in files if "application" in p.name.lower()):
        modes += [(ev.time, ev.mode) for ev in parse_text(_read_head(path, APP_LOG_SCAN_BYTES)) if ev.kind == "mode"]
    modes.sort()
    quests = []
    for path in (p for p in files if "notifications" in p.name.lower()):
        quests += [ev for ev in parse_text(_read_head(path, NOTIFICATION_SCAN_BYTES)) if ev.kind == "quest"]
    if not quests and not modes:
        return None
    quests.sort(key=lambda e: e.time)
    for ev in quests:
        earlier = [m for t, m in modes if t <= ev.time]
        ev.mode = earlier[-1] if earlier else (modes[0][1] if modes else "regular")
    return quests


def quests_since(folder: Path, since: float) -> List[Event]:
    """Quest events after a moment (seconds since 1970), oldest first, from
    every session but the newest: that one LogFollower reads itself."""
    from datetime import datetime

    after = datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M:%S")
    out = []
    for session in session_folders(folder)[:-1]:
        if max((_mtime(p) for p in log_files(session)), default=0) >= since:
            out += [ev for ev in session_quests(session) or [] if ev.time > after]
    return sorted(out, key=lambda e: e.time)


def scan_history(folder: Path) -> dict:
    """Quests finished in every session still on disk, per game mode."""
    result = {"sessions": 0, "first": None, "last": None, "modes": {}}
    for session in session_folders(folder):
        quests = session_quests(session)
        if quests is None:
            continue
        result["sessions"] += 1
        result["first"] = result["first"] or session.name
        result["last"] = session.name
        for ev in quests:
            bucket = result["modes"].setdefault(ev.mode, {"finished": [], "failed": [], "started": [], "latest": {}})
            if ev.data["questId"] not in bucket[ev.data["status"]]:
                bucket[ev.data["status"]].append(ev.data["questId"])
            # Sessions are read oldest first: the last word on each quest wins.
            bucket["latest"][ev.data["questId"]] = ev.data["status"]
    return result


def custom_folder(custom: str) -> Path:
    return Path(os.path.expandvars(custom.strip())).expanduser()


def default_folder(custom: str = "") -> Optional[Path]:
    """The Logs folder: the one set in the app, else found automatically.
    The game's install folder or a single session folder work too."""
    if custom:
        path = custom_folder(custom)
        if not path.is_dir():
            return None
        if session_time(path):  # one session: its parent holds them all
            return path.parent
        return logs_folder_in(path) or path
    return find_logs_folder()


# -- raid history (for the "Ask Claude" export) ----------------------------------------------

PROFILE_STATUS = "TRACE-NetworkGameCreate profileStatus"
LOCATION = re.compile(r"Location:\s*([^,'\s]+)")
SERVER_IP = re.compile(r"\bIp:\s*([0-9.]+)")
SERVER_ID = re.compile(r"\bSid:\s*([a-z]{2,3}-[a-z]{3}\d{2})", re.IGNORECASE)
HISTORY_SCAN_BYTES = 16 * 1024 * 1024
# Battlestate's raid server names start with a region and city code.
SERVER_CITIES = {
    "ash": "Ashburn", "atl": "Atlanta", "chi": "Chicago", "dal": "Dallas", "den": "Denver", "lax": "Los Angeles",
    "mia": "Miami", "nyc": "New York", "sea": "Seattle", "sjc": "San Jose", "stl": "St. Louis", "phx": "Phoenix",
    "mtl": "Montreal", "tor": "Toronto", "fra": "Frankfurt", "ams": "Amsterdam", "lon": "London", "par": "Paris",
    "waw": "Warsaw", "sto": "Stockholm", "mad": "Madrid", "mil": "Milan", "hel": "Helsinki", "sin": "Singapore",
    "tok": "Tokyo", "syd": "Sydney", "hkg": "Hong Kong", "sao": "Sao Paulo",
}


def server_name(sid: Optional[str]) -> Optional[str]:
    """"us-stl01" -> "St. Louis (us-stl01)"."""
    if not sid:
        return None
    city = SERVER_CITIES.get(sid.split("-")[1][:3].lower()) if "-" in sid else None
    return f"{city} ({sid})" if city else sid


def _when(text: str):
    from datetime import datetime

    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _seconds(start: str, end: str) -> Optional[int]:
    a, b = _when(start), _when(end)
    if not a or not b or b < a:
        return None
    return int((b - a).total_seconds())


def read_session(session: Path) -> dict:
    """Raids, flea sales and quest changes in one session folder."""
    raids: List[dict] = []
    sales: List[dict] = []
    quests: List[dict] = []
    files = log_files(session)
    mode: Optional[str] = None
    modes: List[tuple] = []
    queue_since: Optional[str] = None
    pmc_id: Optional[str] = None
    for path in (p for p in files if "application" in p.name.lower()):
        for when, header, _body in split_entries(_read_head(path, HISTORY_SCAN_BYTES)):
            if "CompleteSelectedProfile ProfileId:" in header:
                m = re.search(r"ProfileId:\s*([0-9a-f]{24})", header)
                pmc_id = m.group(1) if m else pmc_id
            elif "Session mode:" in header:
                ev = parse_entry(when, header, "")
                mode = ev.mode if ev else mode
                modes.append((when, mode))
            elif "Matching with group id" in header:
                queue_since = when
            elif PROFILE_STATUS in header:
                loc, ip, sid = LOCATION.search(header), SERVER_IP.search(header), SERVER_ID.search(header)
                pid = re.search(r"Profileid:\s*([0-9a-f]{24})", header)
                raids.append({
                    "side": ("PMC" if pid.group(1) == pmc_id else "Scav") if pid and pmc_id else None,
                    "time": when, "map": loc.group(1) if loc else None, "mode": mode,
                    "online": "RaidMode: Online" in header,
                    "ip": ip.group(1) if ip else None, "server": server_name(sid.group(1) if sid else None),
                    "queue": _seconds(queue_since, when) if queue_since else None,
                    "started": None, "end": None, "ping": None, "loss": None,
                })
                queue_since = None
            elif header.split("|")[-1].startswith("GameStarted:") and raids and not raids[-1]["started"]:
                raids[-1]["started"] = when
    for path in (p for p in files if "network-connection" in p.name.lower()):
        for when, header, _body in split_entries(_read_head(path, HISTORY_SCAN_BYTES)):
            m = STATS.search(header)
            if not m:
                continue
            for raid in reversed(raids):  # the raid on that server that hasn't ended yet
                if raid["end"] is None and raid["time"] <= when and (raid["ip"] in (None, m.group(1))):
                    raid.update(end=when, ping=round(float(m.group(2))), loss=int(m.group(3)))
                    break
    for path in (p for p in files if "notifications" in p.name.lower()):
        for ev in parse_text(_read_head(path, HISTORY_SCAN_BYTES)):
            earlier = [md for t, md in modes if t <= ev.time]
            ev.mode = earlier[-1] if earlier else mode
            if ev.kind == "raid_end":
                for raid in reversed(raids):
                    if raid["end"] is None and raid["time"] <= ev.time:
                        raid["end"] = ev.time
                        break
            elif ev.kind == "flea":
                sales.append(ev.to_dict())
            elif ev.kind == "quest":
                quests.append(ev.to_dict())
    for raid in raids:
        start = raid["started"] or raid["time"]
        length = _seconds(start, raid["end"]) if raid["end"] else None
        raid["minutes"] = round(length / 60) if length is not None and length < 4 * 3600 else None
        raid.pop("ip", None)
    return {"raids": raids, "sales": sales, "quests": quests}


def recent_history(folder: Path, sessions: int = 15, raids: int = 25) -> dict:
    """Recent raids (newest first), flea sales and quest changes from the
    last few game sessions on disk, plus the game version they were made with."""
    out = {"raids": [], "sales": [], "quests": [], "gameVersion": None, "sessions": 0}
    folders = session_folders(folder)[-sessions:]
    for session in folders:
        try:
            found = read_session(session)
        except Exception:  # one unreadable session mustn't lose the others
            log.debug("couldn't read %s", session, exc_info=True)
            continue
        out["sessions"] += 1
        for key in ("raids", "sales", "quests"):
            out[key].extend(found[key])
    if folders:
        m = re.search(r"_(\d+(?:\.\d+){3,4})$", folders[-1].name)
        out["gameVersion"] = m.group(1) if m else None
    for key in ("raids", "sales", "quests"):
        out[key].sort(key=lambda e: e.get("time") or "", reverse=True)
    out["raids"] = out["raids"][:raids]
    return out
