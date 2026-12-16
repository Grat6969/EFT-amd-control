import json
import struct
import time
import zlib

from tarkov_display import kits, loadoutshot, playerprofile as pp

NAMES = {
    "t-m4": "M4A1", "t-scope": "EOTech EXPS3", "t-muzzle": "SureFire Muzzle Brake", "t-mag": "PMAG 30",
    "t-m855a1": "5.56x45mm M855A1", "t-m995": "5.56x45mm M995", "t-armor": "Korund-VM", "t-plate": "Granit Br4 plate",
    "t-soft": "Korund soft armor", "t-helmet": "TC-2001", "t-helmarmor": "TC-2001 top", "t-rig": "Thunderbolt rig",
    "t-ak": "AK-74N", "t-545bt": "5.45x39mm BT", "t-pistol": "Glock 17", "t-meds": "Salewa",
}


def profile_with_kit(gun="t-m4", ammo="t-m855a1", raids=100, updated=1_800_000_000, rounds=30):
    items = [
        {"_id": "eq", "_tpl": "root"},
        {"_id": "w", "_tpl": gun, "parentId": "eq", "slotId": "FirstPrimaryWeapon"},
        {"_id": "w-scope", "_tpl": "t-scope", "parentId": "w", "slotId": "mod_scope"},
        {"_id": "w-muz", "_tpl": "t-muzzle", "parentId": "w", "slotId": "mod_muzzle"},
        {"_id": "w-mag", "_tpl": "t-mag", "parentId": "w", "slotId": "mod_magazine"},
        {"_id": "w-rounds", "_tpl": ammo, "parentId": "w-mag", "slotId": "cartridges", "location": 0,
         "upd": {"StackObjectsCount": rounds}},
        {"_id": "w-chamber", "_tpl": ammo, "parentId": "w", "slotId": "patron_in_weapon"},
        {"_id": "p", "_tpl": "t-pistol", "parentId": "eq", "slotId": "Holster"},
        {"_id": "a", "_tpl": "t-armor", "parentId": "eq", "slotId": "ArmorVest"},
        {"_id": "a-plate", "_tpl": "t-plate", "parentId": "a", "slotId": "Front_plate"},
        {"_id": "a-soft", "_tpl": "t-soft", "parentId": "a", "slotId": "Soft_armor_front"},
        {"_id": "hlm", "_tpl": "t-helmet", "parentId": "eq", "slotId": "Headwear"},
        {"_id": "hlm-a", "_tpl": "t-helmarmor", "parentId": "hlm", "slotId": "Helmet_top"},
        {"_id": "rig", "_tpl": "t-rig", "parentId": "eq", "slotId": "TacticalVest"},
        {"_id": "rig-meds", "_tpl": "t-meds", "parentId": "rig", "slotId": "2", "location": {"x": 0, "y": 0}},
        {"_id": "pk", "_tpl": "t-pockets", "parentId": "eq", "slotId": "Pockets"},
        {"_id": "sc", "_tpl": "t-secure", "parentId": "eq", "slotId": "SecuredContainer"},
    ]
    return {"info": {"nickname": "Garrett", "side": "Usec", "experience": 5},
            "pmcStats": {"eft": {"overAllCounters": {"items": [{"key": ["Sessions", "Pmc"], "value": raids}]}}},
            "equipment": {"Id": "eq", "Items": items}, "updated": updated}


def test_loadout_has_attachments_ammo_and_plates_but_not_packed_items():
    kit = pp.loadout(profile_with_kit(), NAMES)
    primary, pistol = kit["weapons"]
    assert primary["name"] == "M4A1" and primary["slot"] == "FirstPrimaryWeapon"
    assert [p["name"] for p in primary["parts"]] == ["EOTech EXPS3", "SureFire Muzzle Brake", "PMAG 30"]
    assert primary["ammo"]["name"] == "5.56x45mm M855A1"
    assert pistol["name"] == "Glock 17" and pistol["ammo"] is None
    gear = {g["slot"]: g for g in kit["gear"]}
    assert [p["name"] for p in gear["ArmorVest"]["parts"]] == ["Granit Br4 plate"]  # soft inserts left out
    assert gear["Headwear"]["parts"] == []  # the helmet's own armor isn't a choice
    assert gear["TacticalVest"]["parts"] == []  # meds packed in the rig aren't attachments
    assert set(gear) == {"ArmorVest", "Headwear", "TacticalVest"}
    # Unknown items keep their id; a profile with nothing on gives empty lists.
    assert pp.loadout(profile_with_kit(gun="t-unknown"), NAMES)["weapons"][0]["name"] == "t-unknown"
    assert pp.loadout({}, NAMES) == {"weapons": [], "gear": []}


def test_loadout_survives_loops_and_odd_case():
    raw = profile_with_kit()
    items = raw["equipment"]["Items"]
    items.append({"_id": "w", "_tpl": "t-scope", "parentId": "w-scope", "slotId": "mod_mount"})  # a loop back to the gun
    kit = pp.loadout({"EQUIPMENT": {"id": "eq", "items": items}}, NAMES)
    assert kit["weapons"][0]["name"] == "M4A1"


def test_export_lines_name_the_build():
    p = pp.summarize(profile_with_kit(), None, NAMES)
    lines = "\n".join(pp.export_lines({"fetched": time.time(), "profile": p}))
    assert "Primary: M4A1, loaded with 5.56x45mm M855A1. Attachments: EOTech EXPS3, SureFire Muzzle Brake, PMAG 30" in lines
    assert "Armor: Korund-VM (Granit Br4 plate)" in lines


def cached(**kw):
    return {"fetched": kw.pop("fetched", time.time()), "profile": pp.summarize(profile_with_kit(**kw), None, NAMES)}


def raid(h, start, scav=False, end=None):
    """Queue at ``start``, load in 10 s later, end at ``end`` (if given)."""
    h.queued(now=start)
    h.loaded(scav, now=start + 10)
    if end is not None:
        return h.ended(now=end)


def test_only_copies_taken_during_a_pmc_raid_count(tmp_path):
    h = kits.KitHistory(tmp_path / "kits_regular.json")
    prices = {"t-m4": 40000, "t-scope": 20000, "t-armor": 60000}
    assert not h.record(cached(raids=99, updated=50), prices)  # in the stash: what you came out with
    raid(h, 100)
    assert h.in_raid() and not h.logged_this_raid()
    assert h.record(cached(raids=100, updated=120), prices)  # opened tarkov.dev mid-raid
    assert h.logged_this_raid()
    assert not h.record(cached(raids=100, updated=130), prices)  # once per raid
    assert raid_end(h, 200)
    assert not h.record(cached(raids=101, updated=250), prices)  # after the raid: loot, or nothing after a death
    # Milliseconds work too (tarkov.dev's stamps may come that way).
    raid(h, 300)
    assert h.record(cached(raids=101, updated=320_000), prices)
    h.ended(now=400)
    assert [s["value"] for s in h.snapshot()] == [120000, 120000]
    # Saved and read back, windows included.
    again = kits.KitHistory(tmp_path / "kits_regular.json")
    assert len(again.snapshot()) == 2 and len(again.windows) == 2
    # A broken file starts empty instead of crashing.
    (tmp_path / "bad.json").write_text("{not json")
    assert kits.KitHistory(tmp_path / "bad.json").snapshot() == []


def raid_end(h, when):
    return h.ended(now=when)


def test_deaths_count_because_the_kit_is_read_before_the_raid_ends(tmp_path):
    h = kits.KitHistory(tmp_path / "k.json")
    raid(h, 100)
    assert h.record(cached(raids=100, updated=150))  # the copy shows the kit you loaded in with
    h.ended(now=200)  # you died; nothing changes what was logged
    assert len(h.snapshot()) == 1 and h.snapshot()[0]["loadout"]["weapons"]


def test_scav_raids_and_backed_out_queues_dont_count(tmp_path):
    h = kits.KitHistory(tmp_path / "k.json")
    h.queued(now=100)
    assert h.record(cached(raids=5, updated=110))  # opened tarkov.dev while queued: held until you load in
    assert h.snapshot() == []
    h.queued(now=200)  # backed out and queued again: the first copy is dropped
    assert h.samples == [] and len(h.windows) == 1
    h.loaded(scav=True, now=210)  # a Scav raid
    assert not h.in_raid() and h.windows == []
    assert not h.record(cached(raids=5, updated=220))
    # Copied while queued, then loaded into a PMC raid: counts.
    h.queued(now=300)
    assert h.record(cached(raids=5, updated=305))
    h.loaded(scav=False, now=310)
    assert len(h.snapshot()) == 1
    assert h.ended(now=400)


def test_copies_without_a_time_dont_count(tmp_path):
    h = kits.KitHistory(tmp_path / "k.json")
    raid(h, 100)
    assert not h.record(cached(raids=5, updated=None))


def test_old_after_raid_samples_are_kept_but_not_counted(tmp_path):
    path = tmp_path / "k.json"
    old = {"time": 1, "updated": 1, "raids": 5, "loadout": kit_of(), "value": 1, "type": "full"}
    path.write_text(json.dumps({"version": 1, "samples": [old, dict(old, raids=6, updated=2)]}))
    h = kits.KitHistory(path)
    assert h.snapshot() == [] and len(h.samples) == 2


def test_a_missed_raid_end_doesnt_leave_the_window_open(tmp_path):
    h = kits.KitHistory(tmp_path / "k.json")
    raid(h, 100)  # the game crashed: no end
    h.queued(now=50_000)
    assert h.windows[0]["end"] == 100 + 3 * 3600


def test_history_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(kits, "MAX_SAMPLES", 5)
    h = kits.KitHistory(tmp_path / "k.json")
    for i in range(8):
        raid(h, i * 100)
        h.record(cached(raids=i, updated=i * 100 + 50))
        h.ended(now=i * 100 + 90)
    assert [s["raids"] for s in h.snapshot()] == [3, 4, 5, 6, 7]


def snap(raids, **kw):
    return {"time": raids, "raids": raids, "loadout": kit_of(**kw)}


def test_a_kit_counts_once_worn_two_raids_in_a_row():
    m4, ak = {}, {"gun": "t-ak", "ammo": "t-545bt"}
    samples = [snap(100, **m4),   # worn once, then a different kit: not counted
               snap(101, **ak), snap(102, **ak),  # two raids in a row: both count
               snap(110, **ak),   # same kit, but 8 raids later (tarkov.dev not updated): not back to back
               snap(111, **ak),   # ...until the next raid confirms it
               snap(112, **m4)]   # new kit, worn once so far
    assert kits.weights(samples) == [0, 1, 1, 1, 1, 0]
    # A different scope or ammo is still the same kit; different armor isn't.
    assert kits.weights([snap(5), snap(6, ammo="t-m995")]) == [1, 1]
    assert kits.weights([snap(5), snap(6, armor=False)]) == [0, 0]
    # Without raid counts, two snapshots in a row.
    assert kits.weights([dict(snap(1), raids=None), dict(snap(1), raids=None)]) == [1, 1]
    assert kits.weights([]) == [] and kits.weights([snap(1)]) == [0]


def test_average_counts_each_raid_once():
    s1 = dict(snap(100, gun="t-ak", ammo="t-545bt"), value=100000)
    s2 = dict(snap(101, gun="t-ak", ammo="t-545bt"), value=100000)
    s3 = dict(snap(130, ammo="t-m995"), value=300000)  # forgot to update for 29 raids: still one raid
    s4 = dict(snap(131), value=200000)
    s5 = dict(snap(132), value=200000)
    avg = kits.average([s1, s2, s3, s4, s5])
    assert avg["raids"] == 5 and avg["snapshots"] == 5 and avg["pending"] == 0
    m4, ak = avg["weapons"]
    assert (m4["name"], m4["share"]) == ("M4A1", 0.6) and (ak["name"], ak["share"]) == ("AK-74N", 0.4)
    assert m4["build"] == ["EOTech EXPS3", "SureFire Muzzle Brake", "PMAG 30"]
    assert m4["ammo"][0] == {"name": "5.56x45mm M855A1", "share": 0.67}
    assert avg["gear"]["ArmorVest"][0] == {"name": "Korund-VM", "share": 1.0}
    assert avg["gear"]["Backpack"][0]["name"] == "none"
    assert avg["value"]["median"] == 200000 and avg["value"]["low"] == 100000
    assert kits.average([]) is None
    text = "\n".join(kits.export_lines([s1, s2, s3, s4, s5]))
    assert "Main weapon: M4A1 (60% of these raids)" in text and "Usual build" in text and "From 5 raids" in text
    assert "two raids in a row" in text
    assert kits.export_lines([], []) == []
    # Worn once: nothing to average yet, and the export says so.
    once = kits.average([s3])
    assert once["raids"] == 0 and once["pending"] == 1 and once["types"] == []
    assert "1 snapshot not counted yet" in "\n".join(kits.export_lines([s3]))


def test_loadout_shots_keep_prune_and_attach(tmp_path):
    shots = kits.LoadoutShots(tmp_path / "loadouts", keep=3)
    t0 = 1_800_000_000
    made = [shots.add(b"img%d" % i, "jpg", "regular", 10, 10, now=t0 + i) for i in range(5)]
    files = sorted(p.name for p in (tmp_path / "loadouts").glob("*.jpg"))
    assert files == [m["file"] for m in made[2:]]  # the newest 3
    # Two in the same second get different names.
    a = shots.add(b"x", "jpg", "regular", now=t0 + 100)
    b = shots.add(b"y", "jpg", "regular", now=t0 + 100)
    assert a["file"] != b["file"] and b["file"].endswith("_1.jpg")
    # Loading into a raid ties the recent, untied ones to it (not the other mode's).
    c = shots.add(b"z", "jpg", "pve", now=t0 + 101)
    assert shots.attach_raid("Customs", "ABC123", "regular", now=t0 + 400) == 2
    by = {e["file"]: e for e in shots.snapshot()}
    assert by[a["file"]]["map"] == "Customs" and by[c["file"]]["map"] is None
    assert shots.attach_raid("Woods", "X", "regular", now=t0 + 4000) == 0  # too long after
    # The index survives a restart; files deleted by hand drop out of it.
    (tmp_path / "loadouts" / b["file"]).unlink()
    again = kits.LoadoutShots(tmp_path / "loadouts", keep=3)
    assert [e["file"] for e in again.snapshot()] == [a["file"], c["file"]]
    assert again.path("../index.json") is None and again.path(a["file"]).is_file()
    again.mark_synced([a["file"]])
    assert json.loads((tmp_path / "loadouts" / "index.json").read_text())[0]["synced"] is True
    again.set_keep(1)
    assert [e["file"] for e in again.snapshot()] == [c["file"]]


def test_png_encoder_makes_a_valid_image():
    w, h = 7, 3
    bgra = bytes([10, 20, 30, 0]) * (w * h)
    png = loadoutshot.encode_png(bgra, w, h)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    length = struct.unpack(">I", png[8:12])[0]
    assert png[12:16] == b"IHDR" and struct.unpack(">II", png[16:24]) == (w, h)
    idat = png.index(b"IDAT")
    size = struct.unpack(">I", png[idat - 4:idat])[0]
    raw = zlib.decompress(png[idat + 4:idat + 4 + size])
    assert len(raw) == h * (1 + w * 3) and raw[1:4] == bytes([30, 20, 10])  # BGR turned into RGB
    assert length == 13


def test_black_capture_is_spotted():
    assert loadoutshot.is_black(bytes(4 * 100_000))
    assert not loadoutshot.is_black(bytes([0, 0, 0, 0, 90, 90, 90, 0]) * 50_000)


def test_encode_falls_back_to_png_off_windows(monkeypatch):
    def broken(*a):
        raise ImportError("no winrt here")
    monkeypatch.setattr(loadoutshot, "encode_jpeg", broken)
    data, ext = loadoutshot.encode(bytes([1, 2, 3, 0]) * 4, 2, 2)
    assert ext == "png" and data.startswith(b"\x89PNG")


# -- kinds of kit -------------------------------------------------------------------------

KIND_NAMES = dict(NAMES, **{"t-mosin": "Mosin bolt-action sniper rifle", "t-sv98": "SV-98 sniper rifle",
                            "t-7n1": "7.62x54mm R 7N1", "t-plate-rig": "Plate carrier rig"})


def kit_of(gun="t-m4", ammo="t-m855a1", armor=True, primary=True, second=None, plate_rig=False):
    raw = profile_with_kit(gun=gun, ammo=ammo)
    items = raw["equipment"]["Items"]
    if not armor:
        items[:] = [i for i in items if i["_id"] not in ("a", "a-plate", "a-soft")]
    if not primary:
        items[:] = [i for i in items if not i["_id"].startswith("w")]
    if second:
        items.append({"_id": "w2", "_tpl": second, "parentId": "eq", "slotId": "SecondPrimaryWeapon"})
    if plate_rig:
        items.append({"_id": "rig-plate", "_tpl": "t-plate", "parentId": "rig", "slotId": "Front_plate"})
    return pp.loadout(raw, KIND_NAMES)


def test_kit_types_are_worked_out_from_the_kit():
    kinds = {"t-mosin": "bolt", "t-pistol": "pistol", "t-m4": "gun", "t-ak": "gun"}
    assert kits.kit_type(kit_of(), kinds) == "full"
    assert kits.kit_type(kit_of(armor=False), kinds) == "light"
    assert kits.kit_type(kit_of(armor=False, plate_rig=True), kinds) == "full"  # an armored rig counts as armor
    assert kits.kit_type(kit_of(gun="t-mosin", ammo="t-7n1"), kinds) == "bolt"
    assert kits.kit_type(kit_of(second="t-mosin"), kinds) == "bolt"  # an AR plus a bolt-action for a quest
    assert kits.kit_type(kit_of(primary=False), kinds) == "pistol"
    assert kits.kit_type({"weapons": [], "gear": [{"slot": "Backpack", "name": "x"}]}, kinds) == "other"
    # Without tarkov.dev's categories: bolt-actions by name.
    assert kits.kit_type(kit_of(gun="t-sv98", ammo="t-7n1"), None) == "bolt"
    assert kits.kit_type(kit_of(), None) == "full"
    # A kind saved with the snapshot is used when the categories aren't loaded.
    k = kit_of(gun="t-unknown")
    k["weapons"][0]["kind"] = "bolt"
    assert kits.kit_type(k, None) == "bolt"


def test_bolt_and_pistol_runs_dont_change_the_usual_kit(tmp_path):
    kinds = {"t-mosin": "bolt", "t-pistol": "pistol", "t-m4": "gun"}
    mosin = {"gun": "t-mosin", "ammo": "t-7n1"}
    pistol = {"primary": False, "armor": False}
    samples = [snap(100), snap(101), snap(102),
               snap(103, **mosin), snap(104, **mosin), snap(105, **mosin), snap(106, **mosin),
               snap(107, **pistol), snap(108, **pistol)]
    avg = kits.average(samples, kinds)
    assert avg["usualType"] == "full"
    assert [w["name"] for w in avg["weapons"]] == ["M4A1"]  # the Mosin isn't in your usual kit
    by = {t["type"]: t for t in avg["types"]}
    assert avg["types"][0]["type"] == "full" and by["full"]["raids"] == 3
    assert by["bolt"]["raids"] == 4 and by["bolt"]["weapons"][0]["name"].startswith("Mosin")
    assert by["pistol"]["weapons"][0]["name"] == "Glock 17"
    text = "\n".join(kits.export_lines(samples, [], kinds))
    assert "### Full kit: 33% of raids (3)" in text and "### Bolt-action runs: 44% of raids (4)" in text
    assert "go by my Full kit" in text and "### Pistol runs" in text
    assert "Mosin" not in text.split("### Bolt-action")[0].split("### Full kit")[1]
    # The kind is saved with new snapshots.
    h = kits.KitHistory(tmp_path / "k.json")
    raid(h, 1_799_999_000)
    assert h.record(cached(gun="t-mosin", ammo="t-7n1"), None, kinds)
    s = h.snapshot()[0]
    assert s["type"] == "bolt" and s["loadout"]["weapons"][0]["kind"] == "bolt"


def test_only_bolt_runs_still_show_something():
    mosin = {"gun": "t-mosin", "ammo": "t-7n1"}
    avg = kits.average([snap(140, **mosin), snap(141, **mosin)], {"t-mosin": "bolt"})
    assert avg["usualType"] is None and avg["weapons"][0]["name"].startswith("Mosin")


def test_weapon_kinds_from_tarkov_dev_categories(monkeypatch):
    from tarkov_display import staticapi

    data = {"items": {
        "mosin": {"types": ["gun"], "categories": ["5447b6254bdc2dc3278b4568", staticapi.WEAPON_CATEGORY]},
        "glock": {"types": ["gun"], "categories": ["5447b5cf4bdc2d65278b4567", staticapi.WEAPON_CATEGORY]},
        "m4": {"types": ["gun"], "categories": ["5447b5f14bdc2d61278b4567", staticapi.WEAPON_CATEGORY]},
        "renamed": {"types": ["gun"], "categories": ["new-cat"]},
        "ledx": {"types": ["barter"], "categories": ["cat-meds"]},
    }, "categories": {"new-cat": "Bolt-action rifle"}}
    monkeypatch.setattr(staticapi.Source, "item_file", lambda self, max_age=0: data)
    kinds = staticapi.weapon_kinds(object.__new__(type("C", (), {"game_mode": "regular"})))
    assert kinds == {"mosin": "bolt", "glock": "pistol", "m4": "gun", "renamed": "bolt"}


def test_reminder_when_you_queue_and_checks_during_the_raid(webapp, monkeypatch):
    from tarkov_display import webapp as wa

    web = webapp
    web.app.config.logs.profile = True
    monkeypatch.setattr(wa, "KIT_RECHECKS", (0.05, 0.1, 0.15, 0.2))
    monkeypatch.setattr(wa.WebApp, "_in_background", staticmethod(lambda fn: fn()))
    copy = {"updated": 1}
    fetches = []

    def fake_refresh(force=False, quiet=False):
        fetches.append(force)
        result = {"accountId": "1", "fetched": time.time(),
                  "profile": pp.summarize(profile_with_kit(updated=copy["updated"]), None, NAMES)}
        web.profiles._save("regular", result)
        if web.kits_for("regular").record(result):
            web.link.events.appendleft({"kind": "kit_updated"})
        return {}

    monkeypatch.setattr(web, "profile_refresh", fake_refresh)
    kinds = lambda: [e["kind"] for e in web.link.events]

    web.raid_queued()  # pressed Ready: the reminder
    assert kinds()[0] == "kit_reminder"
    web.raid_loaded(scav=False)  # loaded in: RaidReady keeps looking
    time.sleep(0.08)
    assert fetches and web.kits_for("regular").snapshot() == []  # tarkov.dev still has the old copy
    copy["updated"] = time.time()  # you opened your page on your phone
    for _ in range(50):
        if "kit_updated" in kinds():
            break
        time.sleep(0.02)
    assert "kit_updated" in kinds() and len(web.kits_for("regular").snapshot()) == 1
    n = len(fetches)
    time.sleep(0.15)
    assert len(fetches) == n  # logged: no more checks this raid
    web.after_raid(scav=False)
    assert "kit_missed" not in kinds()

    web.link.events.clear()
    web.raid_queued(popup_shown=True)  # the pack check already said it
    assert "kit_reminder" not in kinds()
    web.raid_loaded(scav=False)
    web.after_raid(scav=False)  # never opened tarkov.dev this time
    assert kinds()[0] == "kit_missed"

    web.link.events.clear()
    web.raid_queued()
    web.raid_loaded(scav=True)  # a Scav raid: no checks, nothing missed
    web.after_raid(scav=True)
    assert "kit_missed" not in kinds()

    web.link.events.clear()
    web.app.config.logs.kit_reminder = False
    web.raid_queued()
    assert "kit_reminder" not in kinds()
    web._kit_check += 1  # stop the last re-checks
