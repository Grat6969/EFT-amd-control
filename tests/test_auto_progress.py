"""What RaidReady does by itself around a raid: quest parts ticked from
screenshots, the list after a raid, the raid's clock, sounds."""

import time
from datetime import datetime, timedelta

import pytest

from tarkov_display import gamelogs, sounds
from tarkov_display.gamelogs import Event

from test_linking import demo_map, demo_task, web  # noqa: F401  (web is a fixture)

PMC, SCAV = "69ed29e508831aaa8005643a", "69ed29e508831aaa8005643b"
WATCH = {"x": 120.6, "y": 1.9, "z": -100.4}        # Checking: the watch on Customs
WATER = {"x": 200.5, "y": 5.1, "z": 154.0}         # Operation Aquarius: the water stash (dorm room 206)
OFFICE = {"x": 290.0, "y": 1.0, "z": -40.0}        # Delivery from the Past: the Tarcone office


def stamp(back=0.0):
    return (datetime.now() - timedelta(seconds=back)).strftime("%Y-%m-%d %H:%M:%S")


class Raid:
    """Log events, one after another, as the reader hands them over."""

    def __init__(self, web, monkeypatch):
        self.web, self.link = web, web.link
        web.app.config.logs.screenshots = True
        monkeypatch.setattr(web, "refresh_after_raid", lambda: False)
        monkeypatch.setattr(web.app, "save", lambda: None)
        self.played, self.focused = [], True
        monkeypatch.setattr(sounds, "play", lambda name: self.played.append(name))
        monkeypatch.setattr(web, "game_focused", lambda: self.focused)
        self.event("mode", {"gameMode": "regular"})
        self.event("account", {"profileId": PMC})

    def event(self, kind, data=None, back=0.0, history=False, mode="regular"):
        self.link._on_event(Event(kind, stamp(back), dict(data or {}), mode), history)

    def take(self, *names, status="started"):
        for name in names:
            self.event("quest", {"questId": demo_task(name)["id"], "status": status})

    def load(self, where="bigmap", raid="AAAAAA", scav=False, back=0.0, history=False, start=True):
        self.event("raid", {"map": where, "online": True, "raidId": raid, "profileId": SCAV if scav else PMC}, back, history)
        if start:
            if not scav:
                self.event("raid_starting", back=back, history=history)
            self.event("raid_started", back=back, history=history)

    def end(self):
        self.event("raid_end", {"map": None, "raidId": None})

    def shot(self, place):
        self.link._on_position(dict(place, time=time.time()))

    def said(self, kind):
        return [d for e, d in self.web.published if e == "gamelog" and d["kind"] == kind]

    def ticked(self):
        return {k: v for k, v in self.web.progress.snapshot()["objectives"].items()}


@pytest.fixture()
def raid(web, monkeypatch):  # noqa: F811
    return Raid(web, monkeypatch)


def part(quest, n=0):
    return demo_task(quest)["objectives"][n]["id"]


def test_a_screenshot_on_the_spot_ticks_the_part(raid):
    raid.take("Checking", "Operation Aquarius - Part 1")
    raid.shot(WATCH)
    assert raid.ticked() == {}  # not in a raid
    raid.load()
    raid.shot(WATCH)
    assert raid.ticked() == {part("Checking"): 1}
    hit = raid.said("spot")[0]
    assert [(h["name"], h["part"], h["have"], h["after"]) for h in hit["done"]] == [("Checking", part("Checking"), 0, 1)] and hit["unsure"] == []
    assert raid.link.logs_state()["events"][0]["kind"] == "spot"
    raid.shot(WATCH)
    assert len(raid.said("spot")) == 1  # done already: nothing to say
    # Unticked (the Undo button), then back there: it counts again.
    raid.web.progress.apply({"op": "objective", "id": part("Checking"), "count": 0})
    raid.shot(WATCH)
    assert raid.ticked() == {part("Checking"): 1}
    raid.shot({"x": 500.0, "y": 1.0, "z": 0.0})
    assert len(raid.said("spot")) == 2


def test_not_as_a_scav_and_not_when_turned_off(raid):
    raid.take("Checking")
    raid.load(scav=True)
    raid.shot(WATCH)
    assert raid.ticked() == {} and raid.web.position["map"] == "customs"
    raid.end()
    raid.load(raid="BBBBBB")
    raid.link.logs_change({"spotTicks": False})
    raid.shot(WATCH)
    assert raid.ticked() == {}


def test_two_quests_in_one_place_are_asked_about(raid, monkeypatch):
    # A second quest with something to do in the Tarcone office.
    other = dict(demo_task("Shootout Picnic"), objectives=[dict(demo_task("Delivery from the Past")["objectives"][0], id="other-part", type="mark")])
    tasks = [other if t["id"] == other["id"] else t for t in raid.web.store.get("tasks")["data"]]
    monkeypatch.setattr(raid.link, "data_for", lambda mode, name, fetch=False, real=raid.link.data_for: tasks if name == "tasks" else real(mode, name, fetch))
    raid.take("Delivery from the Past", "Shootout Picnic")
    raid.load()
    raid.shot(OFFICE)
    event = raid.said("spot")[0]
    assert event["done"] == [] and sorted(h["part"] for h in event["unsure"]) == sorted(["other-part", part("Delivery from the Past")])
    assert raid.ticked() == {}
    raid.end()
    assert sorted(raid.link.recaps[0]["unsure"]) == sorted(["other-part", part("Delivery from the Past")])


def test_the_list_after_a_raid(raid):
    raid.take("Checking")
    raid.load()
    raid.shot(WATCH)
    assert raid.web.state()["recaps"] == []
    raid.end()
    raid.end()  # the other log says so too
    recap, = raid.web.state()["recaps"]
    assert (recap["name"], recap["mapId"], recap["ticked"], recap["unsure"], recap["screenshots"]) == ("Customs", demo_map("customs")["id"], [part("Checking")], [], True)
    # A Scav raid doesn't ask, and the last one waits until you've been through it.
    raid.load("Woods", "SCAV01", scav=True)
    raid.end()
    assert [r["name"] for r in raid.link.recaps] == ["Customs"]
    raid.load("Woods", "CCCCCC")
    raid.end()
    raid.load("bigmap", "DDDDDD")
    raid.end()
    assert [(r["name"], r["raidId"]) for r in raid.link.recaps] == [("Customs", "DDDDDD"), ("Woods", "CCCCCC")]  # one per map
    assert raid.link.recaps_done() == {"recaps": []} and raid.web.state()["recaps"] == []

    raid.link.logs_change({"recap": False})
    raid.load("Woods", "EEEEEE")
    raid.end()
    assert raid.link.recaps == []


def test_back_into_the_same_raid_after_a_crash(raid):
    raid.take("Checking")
    raid.load(back=600)
    raid.shot(WATCH)
    started = raid.link.raid["started"]
    raid.end()
    assert raid.link.recaps
    raid.load()  # the same raid id: the game reconnected
    assert raid.link.recaps == [] and raid.link.raid["started"] == started  # still the first start
    raid.end()
    assert raid.link.recaps[0]["ticked"] == [part("Checking")]


def test_parts_for_one_raid_start_over_with_the_next(raid, monkeypatch):
    scout = dict(demo_task("Shootout Picnic"), objectives=[
        {"id": "park", "type": "visit", "description": "Scout the park (In one raid)", "optional": False, "maps": [demo_map("customs")]},
        {"id": "cinema", "type": "visit", "description": "Scout the cinema (In one raid)", "optional": False, "maps": [demo_map("customs")]}])
    tasks = [scout if t["id"] == scout["id"] else t for t in raid.web.store.get("tasks")["data"]]
    monkeypatch.setattr(raid.link, "data_for", lambda mode, name, fetch=False, real=raid.link.data_for: tasks if name == "tasks" else real(mode, name, fetch))
    tick = lambda part, n=1: raid.web.progress.apply({"op": "objective", "id": part, "count": n})  # noqa: E731
    tick("park"), tick(part("Checking"))
    raid.load("Woods", "SCAV01", scav=True)
    raid.end()
    assert set(raid.ticked()) == {"park", part("Checking")}  # a Scav raid changes nothing
    raid.load("Woods", "AAAAAA")
    assert set(raid.ticked()) == {part("Checking")}
    assert raid.said("one_raid")[0]["quests"] == ["Shootout Picnic"]
    tick("park")
    raid.end()
    raid.load("Woods", "AAAAAA")  # the same raid again
    assert "park" in raid.ticked()
    tick("cinema")
    raid.end()
    raid.load("Woods", "BBBBBB")
    assert {"park", "cinema"} <= set(raid.ticked())  # both done: they stay


def test_the_raid_clock(raid):
    raid.load(back=300)
    state = raid.web.state()["raid"]
    assert state["minutes"] == 40 and abs(state["started"] - (time.time() - 300)) < 2 and not state["scav"]
    # Its clock ran out a while ago and nobody said it ended (the game crashed): it's over.
    raid.link.raid["started"] -= 40 * 60
    assert raid.link.raid_state()  # five minutes over: could be you're looking at the end screen
    raid.link.raid["started"] -= 6 * 60
    assert raid.link.raid_state() is None
    raid.load(raid="BBBBBB", start=False)
    assert raid.link.raid_state()["raidId"] == "BBBBBB" and raid.link.raid_state().get("started") is None


def test_the_raid_you_are_in_when_raidready_starts(raid):
    # Read from the log as history: no messages, no sounds, but the raid is known.
    raid.load("Woods", "OLD001", back=9000, history=True)
    raid.load("Shoreline", "OLD002", back=2400, history=True)
    raid.load("bigmap", "NOW001", back=600, history=True)
    raid.event("raid_end", {"map": None}, back=1000, history=True)  # Shoreline's end, from the other log
    state = raid.link.raid_state()
    assert (state["name"], state["raidId"]) == ("Customs", "NOW001") and abs(state["started"] - (time.time() - 600)) < 2
    assert not raid.played and not [e for e, d in raid.web.published if e == "gamelog" and d["kind"].startswith("raid")]
    raid.take("Checking")
    raid.shot(WATCH)
    assert raid.ticked() == {part("Checking"): 1}
    raid.event("raid_end", {"map": None}, back=1, history=True)
    assert raid.link.raid_state() is None and raid.link.recaps == []
    raid.load("Woods", "OLD003", back=3 * 3600, history=True)  # no raid lasts three hours
    assert raid.link.raid_state() is None


def test_a_sound_when_the_raid_starts_and_you_are_elsewhere(raid):
    raid.load()
    assert raid.played == []  # you're looking at the game
    raid.end()
    raid.focused = False
    raid.load(raid="BBBBBB")
    assert raid.played == ["raid"]  # once, not again when the countdown ends
    assert [d["kind"] for d in raid.said("raid_starting")] == ["raid_starting"] * 2 and raid.said("raid_started") == []
    raid.end()
    raid.load(raid="CCCCCC", scav=True)  # no countdown for a Scav
    assert raid.played == ["raid", "raid"]
    raid.end()
    raid.link.logs_change({"soundRaid": False})
    raid.load(raid="DDDDDD")
    assert raid.played == ["raid", "raid"]


def test_scav_ready(raid):
    raid.web.app.config.logs.scav_minutes = 20
    raid.web.app.config.logs.scav_started = time.time() - 30 * 60  # ready since before RaidReady started
    raid.link.check_scav()
    assert raid.said("scav_ready") == []
    raid.web.app.config.logs.scav_started = time.time() - 60
    raid.link.check_scav()
    raid.load()
    raid.web.app.config.logs.scav_minutes = 1  # a shorter cooldown than it was counting down
    raid.link.check_scav()
    assert raid.said("scav_ready") == []
    raid.web.app.config.logs.scav_started = time.time() - 59.9
    raid.link.check_scav()
    time.sleep(0.15)
    raid.link.check_scav()
    assert raid.said("scav_ready") == []  # not in the middle of a raid
    raid.end()
    raid.link.check_scav()
    raid.link.check_scav()
    assert len(raid.said("scav_ready")) == 1 and raid.played == ["scav"]


def test_insurance_names_the_map(raid):
    raid.event("insurance", {"map": "bigmap", "count": 6, "hours": 72})
    assert [(e["name"], e["count"], e["hours"]) for e in raid.said("insurance")] == [("Customs", 6, 72)]
    raid.event("insurance", {"map": "bigmap", "count": 6, "hours": 72}, history=True)
    assert len(raid.said("insurance")) == 1


def test_catches_up_on_sessions_it_was_not_open_for(web, tmp_path):  # noqa: F811
    import os

    from test_gamelogs import append, line, make_session, quest

    now = datetime.now()

    def session(name, days, *lines):
        when = now - timedelta(days=days)
        app, notes = make_session(tmp_path / "Logs", name)
        day = when.strftime("%Y-%m-%d")
        append(app, line("10:00:00", "application", "Session mode: Regular", day, ""))
        append(notes, "".join(quest(t, demo_task(q)["id"], status, day) for t, q, status in lines))
        for f in (app, notes):
            os.utime(f, (when.timestamp(), when.timestamp()))

    session("log_2026.12.01_10-00-00_1", 9, ("10:10:00", "Shootout Picnic", 12))  # before RaidReady was last open
    session("log_2026.12.05_10-00-00_1", 4, ("10:10:00", "Bad Rep Evidence", 10), ("10:20:00", "Checking", 10), ("10:50:00", "Bad Rep Evidence", 12))
    session("log_2026.12.06_10-00-00_1", 3, ("10:10:00", "Two-Map Delivery", 10))
    session("log_2026.12.09_10-00-00_1", 0, ("00:00:01", "Unplaced Stashes", 10))  # the newest: read as always

    logs = web.app.config.logs
    logs.path, logs.enabled = str(tmp_path / "Logs"), True
    web.link.start_logs()  # the first time with this version: nothing to catch up on, only from now on
    time.sleep(0.3)
    assert demo_task("Checking")["id"] not in web.progress.snapshot()["accepted"] and logs.read_at > time.time() - 5
    web.link.stop_logs()

    logs.read_at = (now - timedelta(days=6)).timestamp()
    web.link.start_logs()
    for _ in range(100):
        said = [d for e, d in web.published if e == "gamelog" and d["kind"] == "caught_up"]
        if said:
            break
        time.sleep(0.05)
    snap = web.progress.snapshot()
    ids = lambda *names: {demo_task(n)["id"] for n in names}  # noqa: E731
    assert ids("Bad Rep Evidence") <= set(snap["tasks"]) and not ids("Shootout Picnic") & set(snap["tasks"])
    assert ids("Checking", "Two-Map Delivery", "Unplaced Stashes") == set(snap["accepted"])
    # Checking needs Debut finished, so that's one of the two.
    assert (said[0]["finished"], said[0]["started"], said[0]["failed"]) == (2, 2, 0)
    web.link.stop_logs()

    # Nothing new since: nothing said.
    web.published.clear()
    logs.read_at = (now - timedelta(days=6)).timestamp()
    web.link.start_logs()
    time.sleep(0.6)
    assert not [d for e, d in web.published if e == "gamelog"]


def test_catching_up_comes_before_the_newest_session(web, tmp_path):  # noqa: F811
    """Failed in a session RaidReady didn't see, taken again in the one on now."""
    import os

    from test_gamelogs import append, line, make_session, quest

    now, chumming = datetime.now(), demo_task("Bad Rep Evidence")["id"]
    for name, days, status in (("log_2026.12.05_10-00-00_1", 2, 11), ("log_2026.12.09_10-00-00_1", 0, 10)):
        app, notes = make_session(tmp_path / "Logs", name)
        day = (now - timedelta(days=days)).strftime("%Y-%m-%d")
        append(app, line("00:00:01", "application", "Session mode: Regular", day, ""))
        append(notes, quest("00:00:02", chumming, status, day))
        os.utime(notes, ((now - timedelta(days=days)).timestamp(),) * 2)
    logs = web.app.config.logs
    logs.path, logs.enabled, logs.read_at = str(tmp_path / "Logs"), True, (now - timedelta(days=5)).timestamp()
    web.link.start_logs()
    for _ in range(100):
        snap = web.progress.snapshot()
        if chumming in snap["accepted"]:
            break
        time.sleep(0.05)
    time.sleep(0.2)
    snap = web.progress.snapshot()
    assert chumming in snap["accepted"] and chumming not in snap["failed"]


def test_noting_how_far_the_logs_were_read(web, tmp_path, monkeypatch):  # noqa: F811
    from test_gamelogs import make_session

    make_session(tmp_path / "Logs", "log_2026.12.09_10-00-00_1")
    saves = []
    monkeypatch.setattr(web.app, "save", lambda: saves.append(1))
    web.link.logs_change({"enabled": True, "path": str(tmp_path / "Logs")})
    for _ in range(100):
        if web.link.follower.session:
            break
        time.sleep(0.05)
    saves.clear()
    web.link.note_read()
    assert saves == []  # just started: not every half second
    web.app.config.logs.read_at -= 400
    web.link.note_read()
    assert saves == [1] and web.app.config.logs.read_at > time.time() - 5

    def busy():
        raise PermissionError("config.json is in use")

    monkeypatch.setattr(web.app, "save", busy)
    web.link.stop_logs()  # closing RaidReady must go on (it puts the display back next)
    assert web.link.follower is None


def test_sounds_are_real_wav_files():
    import io
    import wave

    for name in sounds.SOUNDS:
        with wave.open(io.BytesIO(sounds.wav(name))) as f:
            assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, sounds.RATE)
            assert 0.4 < f.getnframes() / sounds.RATE < 2.5
            frames = f.readframes(f.getnframes())
            loudest = max(abs(int.from_bytes(frames[i:i + 2], "little", signed=True)) for i in range(0, len(frames), 2))
            assert loudest == int(32767 * sounds.VOLUME)
    assert sounds.play("no such sound") is False


def test_popup_corner():
    from tarkov_display.popup import place_in_corner

    assert place_in_corner((300, 120), (0, 0, 2560, 1440)) == (43, 86)
    assert place_in_corner((300, 120), (-1920, 0, 0, 1080)) == (-1888, 64)  # a monitor on the left
    assert place_in_corner((3000, 2000), (0, 0, 1920, 1080)) == (0, 0)


def test_routes(web):  # noqa: F811
    from test_server import body, call

    web.link.recaps = [{"mapId": "x"}]
    web.server.start()
    try:
        assert body(call(web.server, "/api/recap/done", "POST", {})) == {"recaps": []} and web.link.recaps == []
        assert body(call(web.server, "/api/sound", "POST", {"name": "scav"})) == {"played": False} or gamelogs.sys.platform == "win32"
        assert call(web.server, "/api/sound", "POST", {"name": "../x"})[0] == 400
        state = body(call(web.server, "/api/gamelog"))
        assert state["spotTicks"] and state["recap"] and state["soundRaid"] and state["soundScav"]
    finally:
        web.server.stop()
