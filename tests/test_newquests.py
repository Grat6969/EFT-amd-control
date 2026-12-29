"""Quests typed in from the game until tarkov.dev lists them."""

import copy
from datetime import timedelta

from tarkov_display import advisor, newquests, staticapi
from tarkov_display.progress import ID, Progress
from tests.test_staticapi import StaticClient, files

NAME = "No One Walks Away from This Business"
MS2000 = "5991b51486f77447b112d44f"
QID = "new-no-one-walks-away"


def sample():
    data = files()
    data["regular/traders"]["data"]["ragman"] = {"id": "ragman-id", "name": "Ragman", "normalizedName": "ragman", "levels": []}
    data["regular/traders"]["data"] = {(t["id"]): t for t in data["regular/traders"]["data"].values()}
    maps = data["regular/maps"]["data"]["maps"]
    maps["customs"]["extracts"].append({"id": "tp", "name": "Trailer Park", "faction": "pmc", "position": {"x": 1, "y": 2, "z": 3}})
    maps["shore-id"] = {"id": "shore-id", "name": "Shoreline", "normalizedName": "shoreline", "extracts": []}
    data["regular/items"]["data"]["items"][MS2000] = {"id": MS2000, "name": "MS2000 Marker"}
    return data


def get(data):
    return [t for t in staticapi.tasks(StaticClient(data=data)) if t["name"] == NAME]


def test_a_missing_quest_is_added_in_the_same_shape():
    [t] = get(sample())
    assert t["id"] == QID and t["trader"]["name"] == "Ragman"
    trailer, road, find, give, scavs = t["objectives"]
    assert trailer["maps"][0]["normalizedName"] == "customs" and trailer["markerItem"]["name"] == "MS2000 Marker"
    assert trailer["zones"] == [{"id": "tp", "map": {"id": "customs"}, "position": {"x": 1, "y": 2, "z": 3}}]
    assert road["maps"][0]["id"] == "shore-id" and "zones" not in road  # that extract isn't in the file: no spot
    assert find["questItem"]["name"] == give["questItem"]["name"] == "Ragman's case"
    assert scavs["targetNames"] == ["Scav"] and scavs["count"] == 10
    assert t["finishRewards"]["items"][0]["count"] == 165000 and t["taskRequirements"] == []


def test_it_steps_aside_once_tarkov_dev_has_it():
    data = sample()
    data["regular/tasks"]["data"]["tasks"]["real"] = {"id": "real", "name": NAME.upper(), "trader": "ragman-id", "objectives": []}
    listed = staticapi.tasks(StaticClient(data=data))
    assert [t["id"] for t in listed if t["name"].lower() == NAME.lower()] == ["real"]


def test_pvp_quests_filed_under_pve_only_are_borrowed():
    data = sample()
    light = {"id": "light", "name": "To the Light - Trust but Verify", "trader": "ragman-id", "taskRequirements": [], "objectives": [
        {"id": "light-1", "type": "plantItem", "description": "Stash the drive", "maps": ["customs"], "items": ["ledx"], "count": 1}]}
    zone = {"id": "zone", "name": "Arena Business [PVE ZONE]", "trader": "ragman-id", "objectives": []}
    for name in ("tasks", "tasks_en", "traders", "traders_en", "maps", "maps_en", "items", "items_en"):
        if f"regular/{name}" in data:
            data[f"pve/{name}"] = copy.deepcopy(data[f"regular/{name}"])
    data["pve/tasks"]["data"]["tasks"].update(light=light, zone=zone)

    class Client(StaticClient):
        def __init__(self, game_mode="regular"):
            super().__init__(game_mode, data=data)

    got = {t["name"]: t for t in staticapi.tasks(Client())}
    assert got["To the Light - Trust but Verify"]["objectives"][0]["items"][0]["name"] == "LEDX Skin Transilluminator"
    assert zone["name"] not in got and len([t for t in got.values() if t["id"] == "debut"]) == 1


def test_every_new_quest_is_well_formed():
    quests = newquests.QUESTS
    names = [q["name"] for q in quests]
    assert len(set(names)) == len(names) and len({q["id"] for q in quests}) == len(quests)
    ids = [newquests._objective_id(q, i) for q in quests for i in range(len(q["objectives"]))]
    assert len(set(ids)) == len(ids)
    for q in quests:
        assert ID.match(q["id"]) and set(q["after"]) <= set(names) and q["objectives"], q["name"]
    data = sample()
    for name in {q["trader"] for q in quests} - {"ragman"}:
        data["regular/traders"]["data"][name] = {"id": name, "name": name.title(), "normalizedName": name, "levels": []}
    got = {t["name"]: t for t in staticapi.tasks(StaticClient(data=data))}
    for q in newquests.current():
        t = got[q["name"]]
        assert [r["task"]["name"] for r in t["taskRequirements"]] == q["after"]
        for o in t["objectives"]:
            refs = (o.get("items") or []) + [o[k] for k in ("questItem", "markerItem", "task") if k in o] + o["maps"]
            assert all(r["id"] and r["name"] for r in refs), (q["name"], o)
    tree = got["Cheer Up (2026)"]["objectives"][0]
    assert tree["hideoutStation"]["name"] == "Christmas Tree" and tree["stationLevel"] == 1
    assert got["Junction Station"]["objectives"][0]["maps"][0]["name"] == "End of the Line"
    assert got["[UNTAR Control] Vanguard"]["season"] and "season" not in got["Junction Station"]


def test_season_quests_are_not_pve_quests():
    data = sample()
    data = {k.replace("regular/", "pve/"): v for k, v in data.items()}
    data["pve/traders"]["data"]["peacekeeper"] = {"id": "pk", "name": "Peacekeeper", "normalizedName": "peacekeeper", "levels": []}
    names = {t["name"] for t in staticapi.tasks(StaticClient("pve", data=data))}
    assert "Risk Management" in names and not any("UNTAR" in n for n in names)


def test_event_quests_go_when_the_event_is_over():
    after = [q["name"] for q in newquests.current(today=newquests.EVENTS_END + timedelta(days=1))]
    assert NAME in after and "Christmas Dinner (2026)" not in after


def test_same_name_from_another_trader_is_another_quest():
    data = sample()  # tarkov.dev's Shortage is Therapist's; the event's is Ragman's
    assert {"Shortage", "Shortage [WINTER DROPS 2027]"} <= {t["name"] for t in staticapi.tasks(StaticClient(data=data))}
    real = [{"id": "s", "name": "Shortage", "trader": {"normalizedName": "therapist"}, "objectives": []}]
    assert newquests.handover(real) == {}


def test_season_quests_stay_out_of_advice_until_taken():
    t = {"id": "x", "name": "x", "season": True, "objectives": []}
    assert advisor.quest_states([t], {})["x"] == "other"
    assert advisor.quest_states([t], {"pinned": ["x"]})["x"] == "available"


def test_ticks_move_to_the_real_quest(tmp_path):
    real = {"id": "real", "name": NAME, "objectives": [
        {"id": "real-hand", "description": "Hand over the case"},
        {"id": "real-trailer", "description": "Mark the Trailer Park extract with an MS2000 Marker on Customs"}]}
    moved = newquests.handover([real])
    assert moved == {QID: "real", f"{QID}-1": "real-trailer", f"{QID}-4": "real-hand"}
    assert newquests.handover([{"id": QID, "name": NAME, "objectives": []}]) == {}  # still ours
    p = Progress(tmp_path / "p.json")
    p.apply({"op": "pin", "ids": [QID, "other"], "pinned": True})
    p.apply({"op": "objective", "id": f"{QID}-1", "count": 1})
    assert p.rename(moved) and not p.rename(moved)
    saved = Progress(tmp_path / "p.json").snapshot()
    assert saved["pinned"] == ["other", "real"] and saved["objectives"] == {"real-trailer": 1}


def test_the_app_moves_ticks_when_the_list_updates(webapp, monkeypatch):
    webapp.progress.apply({"op": "tasks", "ids": [QID], "done": True})
    task = webapp.store.refresh("tasks")["data"][0]
    monkeypatch.setattr(newquests, "handover", lambda tasks: {QID: task["id"]})
    webapp.store.refresh("tasks")
    assert webapp.progress.snapshot()["tasks"] == [task["id"]]
