"""Public profile from tarkov.dev: parsing BSG's format, caching, applying it."""

import json

import pytest

from tarkov_display import advisor, playerprofile as pp, staticapi

# What each level adds to the one before, from tarkov.dev's item file (December 2026).
LEVEL_ADDS = [0, 1000, 3017, 4415, 5824, 7221, 8546, 9913, 11268, 12519, 13840, 15716, 22023, 27951, 34084, 40548, 46547, 52419, 57549,
              63065, 67696, 72817, 78369, 84803, 94916, 108067, 122126, 133164, 144320, 155595, 166982, 180344, 196685, 215087, 233690,
              258091, 281805, 305744, 326065, 346570, 367261, 388137, 416600, 445333, 474331, 528224, 559155, 590350, 621815, 653537,
              685522, 717765, 761235, 805078, 849297, 893877, 938823, 984131, 1029795, 1095775, 1225050, 1319453, 1431321, 1558177,
              1748019, 2002313, 2480456, 3447343, 4924970, 6306999, 7640970, 8986198, 10341135, 11704613, 13075721, 14453730, 15838039,
              18623623, 27091684]
ITEM_FILE = {"data": {"items": {}, "playerLevels": [{"level": n, "exp": add, "levelBadgeImageLink": ""} for n, add in enumerate(LEVEL_ADDS, 1)]}}


class ItemFile:
    """tarkov.dev's item file, as far as the levels need it."""
    game_mode = "regular"

    def get_json(self, url):
        return {"data": {}} if url.endswith("_en") else ITEM_FILE


@pytest.fixture()
def levels():
    return staticapi.player_levels(ItemFile())


def test_level_from_experience(levels):
    # The game's totals: level 2 at 1,000, level 3 at 4,017, level 15 at 177,337.
    assert len(levels) == 79 and [r["exp"] for r in levels[:3]] == [0, 1000, 4017]
    assert levels[14] == {"level": 15, "exp": 177_337} and levels[-1]["exp"] == 172_016_256
    for experience, level in ((0, 1), (999, 1), (1000, 2), (177_336, 14), (177_337, 15), (2_000_000, 32), (999_999_999, 79)):
        assert pp.level_for(experience, levels) == level
    assert pp.level_for(5, None) is None and pp.level_for(None, levels) is None
    # What versions before 1.20 made of it.
    assert [pp.misread_level(e, levels) for e in (500, 5000, 177_337, 2_000_000)] == [1, 4, 31, 65]


@pytest.fixture()
def older(webapp, monkeypatch, levels):
    """RaidReady after an update from before 1.20: a profile on disk with the level misread."""
    old = {"accountId": "14545243", "mode": "regular", "fetched": 1, "profile": dict(pp.summarize(raw_profile(), None), level=66)}
    webapp.profiles._save("regular", old)
    monkeypatch.setattr(webapp.profiles, "client_for", lambda mode: ItemFile())
    monkeypatch.setattr(webapp.app, "save", lambda: None)
    webapp.said = []
    monkeypatch.setattr(webapp, "publish", lambda event, data: webapp.said.append(data) if event == "gamelog" else None)
    return webapp


def test_a_level_misread_by_older_versions_is_put_right_once(older):
    level = lambda: older.progress.snapshot()["player_level"]  # noqa: E731
    older.progress.apply({"op": "profile", "player_level": 65})  # misread a little earlier, at 1,900,000 experience
    older.put_level_right()
    assert level() == 33 and [(e["kind"], e["level"], e["was"]) for e in older.said] == [("level_fixed", 33, 65)]
    older.progress.apply({"op": "profile", "player_level": 50})  # set by hand after that: yours to keep
    older.put_level_right()
    assert level() == 50 and older.app.config.logs.levels_checked == ["regular"] and len(older.said) == 1


@pytest.mark.parametrize("have", [20, 33, 34, 37, 70])
def test_levels_that_were_not_misread_stay(older, have):
    # A few levels above a profile that's days old, or one older versions wouldn't have come up with.
    older.progress.apply({"op": "profile", "player_level": have})
    older.put_level_right()
    assert older.progress.snapshot()["player_level"] == have and older.said == []


def test_the_level_is_looked_at_again_when_it_could_not_be(older, monkeypatch):
    older.progress.apply({"op": "profile", "player_level": 65})
    monkeypatch.setattr(older.profiles, "client_for", lambda mode: FakeClient([]))
    monkeypatch.setattr(staticapi, "player_levels", lambda client: (_ for _ in ()).throw(RuntimeError("offline")))
    older.put_level_right()
    assert older.progress.snapshot()["player_level"] == 65 and older.app.config.logs.levels_checked == []


def test_a_new_profile_puts_the_level_right_too(older, monkeypatch, levels):
    older.progress.apply({"op": "profile", "player_level": 65})
    fresh = {"accountId": "14545243", "fetched": 2, "profile": pp.summarize(raw_profile(), levels)}
    monkeypatch.setattr(pp, "account_id", lambda folder: "14545243")
    monkeypatch.setattr(older.profiles, "fetch", lambda aid, mode, names, force=False: fresh)
    older.profile_refresh(force=True)
    assert older.progress.snapshot()["player_level"] == 33


def raw_profile(**over):
    data = {
        "aid": 14545243,
        "info": {"nickname": "Garrett", "side": "Usec", "experience": 2_100_000, "prestigeLevel": 0},
        "skills": {"Common": [{"Id": "Strength", "Progress": 512.3}, {"Id": "HideoutManagement", "Progress": 830},
                              {"Id": "Endurance", "Progress": 1520}], "Mastering": []},
        "pmcStats": {"eft": {"overAllCounters": {"Items": [
            {"Key": ["Sessions", "Pmc"], "Value": 410}, {"Key": ["ExitStatus", "Survived", "Pmc"], "Value": 160},
            {"Key": ["ExitStatus", "Killed", "Pmc"], "Value": 200}, {"Key": ["ExitStatus", "Runner", "Pmc"], "Value": 30},
            {"Key": ["Kills"], "Value": 950}, {"Key": ["KilledPmc"], "Value": 140}]}}},
        "scavStats": {"Eft": {"OverAllCounters": {"Items": [
            {"Key": ["Sessions", "Scav"], "Value": 50}, {"Key": ["ExitStatus", "Survived", "Scav"], "Value": 40}]}}},
        "equipment": {"Id": "eq", "Items": [
            {"_id": "eq", "_tpl": "root"}, {"_id": "a", "_tpl": "t-armor", "parentId": "eq", "slotId": "ArmorVest"},
            {"_id": "b", "_tpl": "t-gun", "parentId": "eq", "slotId": "FirstPrimaryWeapon"},
            {"_id": "c", "_tpl": "t-pocket", "parentId": "eq", "slotId": "Pockets"},
            {"_id": "d", "_tpl": "t-mag", "parentId": "b", "slotId": "mod_magazine"}]},
        "achievements": {"ach-1": 1794000000, "ach-2": 1794100000},
    }
    data.update(over)
    return data


def test_summarize_reads_bsg_format_in_any_case(levels):
    p = pp.summarize(raw_profile(), levels, {"t-armor": "6B13 armor", "t-gun": "AK-74N"})
    assert (p["nickname"], p["side"], p["level"]) == ("Garrett", "Usec", 33)
    assert p["pmc"] == {"raids": 410, "survived": 160, "killed": 200, "runThrough": 30, "mia": 0, "kills": 950,
                        "pmcKills": 140, "deaths": 0, "survivalRate": 0.39}
    assert p["scav"]["raids"] == 50 and p["scav"]["survivalRate"] == 0.8
    assert [(s["name"], s["level"]) for s in p["skills"]] == [("Endurance", 15), ("Hideout Management", 8), ("Strength", 5)]
    assert [g["name"] for g in p["gear"]] == ["6B13 armor", "AK-74N"]  # not pockets, not the magazine
    assert p["achievements"] == ["ach-1", "ach-2"]
    assert pp.summarize({"info": {"experience": 5}}, None)["level"] is None


def test_account_id_from_logs(tmp_path):
    session = tmp_path / "log_2026.11.17_12-52-07_1.3.0.2.48779"
    session.mkdir()
    (session / "2026.11.17 application_000.log").write_text(
        "2026-11-17 12:52:38.448|1.3.0.2.48779|Info|application|PrepareSelectedProfileLocally ProfileId:69ed29e508831aaa8005643a AccountId:14545243\n")
    assert pp.account_id(tmp_path) == "14545243"
    assert pp.account_id(None) is None


class FakeClient(ItemFile):
    def __init__(self, answers):
        self.answers, self.urls = answers, []

    def get_json(self, url):
        if url.startswith(staticapi.STATIC_URL):
            return super().get_json(url)
        self.urls.append(url)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_fetch_tries_both_sources_and_caches(tmp_path):
    client = FakeClient([RuntimeError("HTTP 403"), raw_profile()])
    store = pp.ProfileStore(tmp_path, client_for=lambda mode: client)
    result = store.fetch("14545243", "regular", {})
    assert "player.tarkov.dev/account/14545243?gameMode=regular" in client.urls[0]
    assert client.urls[1].endswith("/profile/14545243.json")
    assert result["profile"]["level"] == 33 and store.cached("regular")["accountId"] == "14545243"
    assert store.fetch("14545243", "regular") == result and len(client.urls) == 2  # fresh copy reused
    with pytest.raises(ValueError):
        pp.ProfileStore(tmp_path, client_for=lambda m: FakeClient([{"x": 1}, RuntimeError("down")])).fetch("1234", "pve", force=True)
    with pytest.raises(ValueError):
        store.fetch("not-an-id", "regular")


def test_profile_in_export_and_applied(webapp, monkeypatch, tmp_path, levels):
    cached = {"accountId": "14545243", "fetched": 1794000000, "profile": pp.summarize(raw_profile(), levels, {"t-gun": "AK-74N"})}
    text = advisor.build(progress={"player_level": 30}, tasks=None, stations=None, maps=None, profile=cached)
    assert "## My profile (public, from tarkov.dev)" in text
    assert "PMC: 410 raids, 160 survived, 200 killed, 30 run-throughs (39% survived); 950 kills, 140 PMCs" in text
    assert "Hideout Management 8" in text and "AK-74N" in text

    monkeypatch.setattr(pp, "account_id", lambda folder: "14545243")
    monkeypatch.setattr(webapp.profiles, "fetch", lambda aid, mode, names, force=False: cached)
    webapp.progress.apply({"op": "profile", "player_level": 20, "faction": "BEAR"})
    state = webapp.profile_refresh(force=True)
    snap = webapp.progress.snapshot()
    assert state["error"] is None and snap["player_level"] == 33 and snap["faction"] == "USEC" and snap["hideout_management"] == 8
    webapp.progress.apply({"op": "profile", "player_level": 40})
    webapp.profile_refresh(force=True)
    assert webapp.progress.snapshot()["player_level"] == 40  # never lowered
    monkeypatch.setattr(pp, "account_id", lambda folder: None)
    assert "account id" in webapp.profile_refresh(quiet=True)["error"]


def test_a_missing_profile_is_explained_in_words(tmp_path):
    from tarkov_display.client import ApiError

    html = "HTTP 404 Not Found: <html><head><title>404 Not Found</title></head><body><h1>404</h1></body></html>"
    client = FakeClient([ApiError("HTTP 401 Unauthorized: {}"), ApiError(html)])
    with pytest.raises(ValueError) as err:
        pp.ProfileStore(tmp_path, client_for=lambda m: client).fetch("14545243", "regular", force=True)
    text = str(err.value)
    assert "<" not in text and "browser check" in text and "tarkov.dev/players/regular/14545243" in text
    other = pp.not_found_message("1234", "pve", ["player.tarkov.dev: HTTP 500 boom", "players.tarkov.dev: <b>down</b>"])
    assert "<" not in other and "HTTP 500 boom" in other
