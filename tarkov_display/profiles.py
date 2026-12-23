"""Display profiles and the JSON config file that stores them."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)


def _fits(value, default, optional: bool) -> bool:
    """Is ``value`` the same kind of setting as ``default``?"""
    if value is None:
        return optional or default is None
    if default is None:  # an optional number that is off by default
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))


def _from_dict(cls, data):
    """Settings from the config file. Unknown keys, and values of the wrong
    kind (say, after editing the file by hand), fall back to the defaults."""
    default = cls()
    if not isinstance(data, dict):
        return default
    return cls(**{
        f.name: data[f.name] for f in fields(cls)
        if f.name in data and _fits(data[f.name], getattr(default, f.name), "Optional" in str(f.type))
    })


@dataclass
class Profile:
    """One set of display settings.

    The colour values use the same units as the "Display Color" page in
    AMD Software: Adrenalin Edition. ``None`` means "use the driver default".
    Values outside what your driver reports as valid are clamped.
    """

    brightness: Optional[int] = 0      # typically -100 .. 100, default 0
    contrast: Optional[int] = 100      # typically 0 .. 200, default 100
    saturation: Optional[int] = 100    # typically 0 .. 200, default 100
    hue: Optional[int] = None          # leave alone unless you know you want it
    temperature: Optional[int] = None  # colour temperature in Kelvin, default 6500
    gamma: float = 1.0                 # Windows gamma ramp; >1 lifts shadows

    @classmethod
    def from_dict(cls, data: dict) -> "Profile":
        return _from_dict(cls, data)

    def to_dict(self) -> dict:
        return asdict(self)


# Starting points tuned for Tarkov. Saturation is the big one: it makes
# player kits stand out from grass, rocks and concrete. Gamma lifts dark
# corners and night raids without washing out the sky as much as raw
# brightness does.
BUILTIN_PROFILES: Dict[str, Profile] = {
    "balanced": Profile(brightness=10, contrast=110, saturation=135, gamma=1.15),
    "day": Profile(brightness=5, contrast=112, saturation=140, gamma=1.05),
    "interiors": Profile(brightness=15, contrast=115, saturation=135, gamma=1.30),
    "night": Profile(brightness=25, contrast=105, saturation=125, gamma=1.50),
}

DEFAULT_PROCESS_NAMES = ["EscapeFromTarkov.exe", "EscapeFromTarkovArena.exe"]


@dataclass
class AutoConfig:
    """Automatic boost for dark scenes, driven by screen brightness."""

    enabled: bool = False
    # Scene brightness (0..1) at or below which the boost is at full strength,
    # and at or above which there is no boost.
    dark_level: float = 0.08
    bright_level: float = 0.30
    # Added on top of the active profile at full boost.
    gamma_boost: float = 0.40
    brightness_boost: int = 15
    # Roughly how many seconds it takes to settle after the scene changes.
    response_seconds: float = 1.5
    sample_interval: float = 0.25

    @classmethod
    def from_dict(cls, data: dict) -> "AutoConfig":
        return _from_dict(cls, data)


@dataclass
class ScanConfig:
    """Price check of the item under the mouse (Ctrl+Alt+P, or on hover)."""

    # Area captured around the cursor, in pixels on a 1080p screen (scaled
    # for other resolutions). Covers Tarkov's name tooltip and the short
    # name printed on the item's own grid cell. (A bigger area doesn't help:
    # OCR reads small text less well among more of it. The item's corner
    # label, when it's needed, is read on its own: see scanner.LABEL_AREA.)
    left: int = 160
    right: int = 520
    up: int = 90
    down: int = 90
    scale: int = 2           # enlarge before OCR; small text reads better
    popup_seconds: float = 8.0
    popup_scale: float = 1.0  # size of the popups shown in game (1 = normal)
    debug: bool = False      # save each capture and what was read
    # Hover price check (off unless you turn it on): check the item the mouse
    # rests on in Tarkov, after it has been still this many seconds.
    hover: bool = False
    hover_delay: float = 0.35

    @classmethod
    def from_dict(cls, data: dict) -> "ScanConfig":
        return _from_dict(cls, data)


@dataclass
class LogsConfig:
    """Reading the game's own log files (off unless you turn it on)."""

    enabled: bool = False
    path: str = ""          # custom Logs folder; "" = find it automatically
    auto_map: bool = True   # show the map page when you load into a raid
    refresh_after_raid: bool = True  # fresh prices from tarkov.dev when a raid ends
    pack_check: bool = True  # when you queue for a map, show what your raid plan needs you to bring
    profile: bool = False    # get your public profile from tarkov.dev (sends your account id there)
    kit_reminder: bool = True  # when you queue, remind you to open your tarkov.dev page during the raid (logs the kit you bring)
    screenshots: bool = False  # dot on the map from your own in-raid screenshots' file names
    spot_ticks: bool = True  # ... and tick the quest part done where the screenshot was taken (see spots.py)
    recap: bool = True       # after a PMC raid, list the quest parts of that map to tick
    sound_raid: bool = True  # a sound when a raid is about to start and Tarkov isn't the window in front
    sound_scav: bool = True  # ... and when your Scav is ready
    levels_checked: List[str] = field(default_factory=list)  # game modes whose level versions before 1.20 could have misread, looked at
    read_at: float = 0.0     # when RaidReady last followed the logs; it catches up from there
    scav_minutes: int = 0    # your Scav cooldown as the game shows it (0 = no timer)
    scav_started: float = 0.0  # when your last Scav raid started (from the logs)

    @classmethod
    def from_dict(cls, data: dict) -> "LogsConfig":
        return _from_dict(cls, data)


@dataclass
class WatchConfig:
    """Price watch: items whose lowest flea offer is far from their weekly average."""

    enabled: bool = True     # check after every price update and say when an item joins a list
    threshold: float = 0.5   # how far from the weekly average counts (0.5 = 50% below or above)
    min_price: int = 10000   # leave out items whose weekly average is below this (roubles)

    @classmethod
    def from_dict(cls, data: dict) -> "WatchConfig":
        return _from_dict(cls, data)


@dataclass
class TrackerConfig:
    """TarkovTracker account link. Tokens are stored encrypted (see secretstore)."""

    domain: str = "tarkovtracker.org"
    tokens: Dict[str, str] = field(default_factory=dict)  # game mode -> protected token
    auto_import: bool = False   # import when the app starts
    push: bool = False          # send quests finished in game (from the logs) to TarkovTracker
    last: Dict[str, dict] = field(default_factory=dict)  # game mode -> last import result

    @classmethod
    def from_dict(cls, data: dict) -> "TrackerConfig":
        return _from_dict(cls, data)


@dataclass
class SyncConfig:
    """Sync to a private GitHub repository for Claude (see cloudsync.py)."""

    enabled: bool = False    # sync after raids, finished quests and loadout screenshots
    repo: str = ""           # "owner/name"
    token: str = ""          # protected (see secretstore)
    keep_shots: int = 200    # loadout screenshots kept (older ones are deleted, here and on GitHub)
    last: Dict[str, Any] = field(default_factory=dict)  # result of the last sync

    @classmethod
    def from_dict(cls, data: dict) -> "SyncConfig":
        cfg = _from_dict(cls, data)
        cfg.keep_shots = max(10, min(2000, int(cfg.keep_shots)))
        return cfg


def default_config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "TarkovDisplay"


@dataclass
class Config:
    active_profile: str = "balanced"
    profiles: Dict[str, Profile] = field(
        default_factory=lambda: {k: Profile(**asdict(v)) for k, v in BUILTIN_PROFILES.items()}
    )
    process_names: List[str] = field(default_factory=lambda: list(DEFAULT_PROCESS_NAMES))
    # Only apply while the game window is focused, so alt-tabbing to a
    # browser or Discord gives you your normal desktop back.
    foreground_only: bool = True
    hotkeys: bool = True
    poll_seconds: float = 1.0
    auto: AutoConfig = field(default_factory=AutoConfig)
    scan: ScanConfig = field(default_factory=ScanConfig)
    game_mode: str = "regular"  # or "pve" for PvE flea prices
    keep_running: bool = False  # keep hotkeys/display running after the window closes
    update_branch: str = ""     # GitHub branch to update from; "" = the default
    port: int = 47821           # local port for the app window
    logs: LogsConfig = field(default_factory=LogsConfig)
    tracker: TrackerConfig = field(default_factory=TrackerConfig)
    watch: WatchConfig = field(default_factory=WatchConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)

    @property
    def profile(self) -> Profile:
        return self.profiles.get(self.active_profile) or BUILTIN_PROFILES["balanced"]

    def profile_names(self) -> List[str]:
        return list(self.profiles)

    def to_dict(self) -> dict:
        return {
            "active_profile": self.active_profile,
            "profiles": {k: v.to_dict() for k, v in self.profiles.items()},
            "process_names": self.process_names,
            "foreground_only": self.foreground_only,
            "hotkeys": self.hotkeys,
            "poll_seconds": self.poll_seconds,
            "auto": asdict(self.auto),
            "scan": asdict(self.scan),
            "game_mode": self.game_mode,
            "keep_running": self.keep_running,
            "update_branch": self.update_branch,
            "port": self.port,
            "logs": asdict(self.logs),
            "tracker": asdict(self.tracker),
            "watch": asdict(self.watch),
            "sync": asdict(self.sync),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        cfg = cls()
        if not isinstance(data, dict):
            return cfg
        if isinstance(data.get("profiles"), dict) and data["profiles"]:
            cfg.profiles = {k: Profile.from_dict(v) for k, v in data["profiles"].items()}
        for key in ("active_profile", "process_names", "foreground_only", "hotkeys", "poll_seconds",
                    "keep_running", "update_branch", "port"):
            if key in data and _fits(data[key], getattr(cfg, key), False):
                setattr(cfg, key, data[key])
        if isinstance(data.get("auto"), dict):
            cfg.auto = AutoConfig.from_dict(data["auto"])
        if isinstance(data.get("scan"), dict):
            cfg.scan = ScanConfig.from_dict(data["scan"])
        if isinstance(data.get("logs"), dict):
            cfg.logs = LogsConfig.from_dict(data["logs"])
        if isinstance(data.get("tracker"), dict):
            cfg.tracker = TrackerConfig.from_dict(data["tracker"])
        if isinstance(data.get("watch"), dict):
            cfg.watch = WatchConfig.from_dict(data["watch"])
        if isinstance(data.get("sync"), dict):
            cfg.sync = SyncConfig.from_dict(data["sync"])
        if data.get("game_mode") in ("regular", "pve"):
            cfg.game_mode = data["game_mode"]
        if cfg.active_profile not in cfg.profiles:
            cfg.active_profile = next(iter(cfg.profiles))
        return cfg


def load_config(path: Optional[Path] = None) -> Config:
    path = path or default_config_dir() / "config.json"
    if not path.exists():
        cfg = Config()
        save_config(cfg, path)
        return cfg
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return Config.from_dict(json.load(fh))
    except ValueError as exc:  # damaged file: keep a copy and start with defaults
        bad = path.with_name(path.name + ".bad")
        log.warning("Settings file %s is unreadable (%s); saved it as %s and started fresh", path, exc, bad.name)
        os.replace(path, bad)
        cfg = Config()
        save_config(cfg, path)
        return cfg


def save_config(cfg: Config, path: Optional[Path] = None) -> Path:
    path = path or default_config_dir() / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg.to_dict(), fh, indent=2)
    os.replace(tmp, path)
    return path
