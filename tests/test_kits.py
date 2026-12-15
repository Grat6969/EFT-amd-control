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


def test_history_keeps_new_profiles_only(tmp_path):
    h = kits.KitHistory(tmp_path / "kits_regular.json")
    prices = {"t-m4": 40000, "t-scope": 20000, "t-armor": 60000}
    assert h.record(cached(raids=100, updated=1), prices)
    assert not h.record(cached(raids=100, updated=1), prices)  # the same profile again
    assert h.record(cached(raids=110, updated=2), prices)
    naked = cached(raids=111, updated=3)
    naked["profile"]["loadout"] = {"weapons": [], "gear": []}
    assert not h.record(naked)  # died: nothing on the PMC
    assert not h.record(None) and not h.record({})
    assert [s["value"] for s in h.snapshot()] == [120000, 120000]
    # Saved and read back.
    again = kits.KitHistory(tmp_path / "kits_regular.json")
    assert len(again.snapshot()) == 2
    # A broken file starts empty instead of crashing.
    (tmp_path / "bad.json").write_text("{not json")
    assert kits.KitHistory(tmp_path / "bad.json").snapshot() == []


def test_history_without_update_times_uses_the_kit_itself(tmp_path):
    h = kits.KitHistory(tmp_path / "k.json")
    assert h.record(cached(raids=5, updated=None))
    assert not h.record(cached(raids=5, updated=None))
    assert h.record(cached(raids=6, updated=None))
    assert h.record(cached(raids=6, updated=None, gun="t-ak", ammo="t-545bt"))


def test_history_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(kits, "MAX_SAMPLES", 5)
    h = kits.KitHistory(tmp_path / "k.json")
    for i in range(8):
        h.record(cached(raids=i, updated=i + 1))
    assert [s["raids"] for s in h.snapshot()] == [3, 4, 5, 6, 7]


def test_weights_follow_raids_played():
    samples = [{"raids": 100}, {"raids": 130}, {"raids": 131}, {"raids": None}, {"raids": 140}, {"raids": 5}, {"raids": 900}]
    # 1st: 1; +30; +1; unknown: 1; +9 since 131; wipe (went down): 1; jump of 895: 1
    assert kits.weights(samples) == [1, 30, 1, 1, 9, 1, 1]


def test_average_weights_by_raids():
    s1 = {"time": 1, "raids": 100, "value": 100000, "loadout": pp.loadout(profile_with_kit(gun="t-ak", ammo="t-545bt"), NAMES)}
    s2 = {"time": 2, "raids": 130, "value": 300000, "loadout": pp.loadout(profile_with_kit(ammo="t-m995"), NAMES)}
    s3 = {"time": 3, "raids": 131, "value": 200000, "loadout": pp.loadout(profile_with_kit(), NAMES)}
    avg = kits.average([s1, s2, s3])
    assert avg["raids"] == 32 and avg["snapshots"] == 3
    m4, ak = avg["weapons"]
    assert (m4["name"], m4["share"]) == ("M4A1", 0.97) and ak["name"] == "AK-74N"
    assert m4["build"] == ["EOTech EXPS3", "SureFire Muzzle Brake", "PMAG 30"]
    assert m4["ammo"][0] == {"name": "5.56x45mm M995", "share": 0.97}
    assert avg["gear"]["ArmorVest"][0] == {"name": "Korund-VM", "share": 1.0}
    assert avg["gear"]["Backpack"][0]["name"] == "none"
    assert avg["value"]["median"] == 300000 and avg["value"]["low"] == 100000
    assert kits.average([]) is None
    text = "\n".join(kits.export_lines([s1, s2, s3]))
    assert "Main weapon: M4A1 (97% of raids)" in text and "Usual build" in text and "about 32 raids" in text
    assert kits.export_lines([], []) == []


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
