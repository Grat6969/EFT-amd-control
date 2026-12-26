"""Quests typed in from the game until tarkov.dev lists them."""

from tarkov_display import newquests, staticapi
from tarkov_display.progress import Progress
from tests.test_staticapi import StaticClient, files

NAME = "No One Walks Away from This Business"
QID = "new-no-one-walks-away"


def sample():
    data = files()
    data["regular/traders"]["data"]["ragman"] = {"id": "ragman-id", "name": "Ragman", "normalizedName": "ragman", "levels": []}
    data["regular/traders"]["data"] = {(t["id"]): t for t in data["regular/traders"]["data"].values()}
    maps = data["regular/maps"]["data"]["maps"]
    maps["customs"]["extracts"].append({"id": "tp", "name": "Trailer Park", "faction": "pmc", "position": {"x": 1, "y": 2, "z": 3}})
    maps["shore-id"] = {"id": "shore-id", "name": "Shoreline", "normalizedName": "shoreline", "extracts": []}
    data["regular/items"]["data"]["items"][newquests.MS2000] = {"id": newquests.MS2000, "name": "MS2000 Marker"}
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
    assert scavs["targetNames"] == ["Scav"] and "count" not in scavs
    assert t["finishRewards"]["items"] == [] and t["taskRequirements"] == []


def test_it_steps_aside_once_tarkov_dev_has_it():
    data = sample()
    data["regular/tasks"]["data"]["tasks"]["real"] = {"id": "real", "name": NAME.upper(), "trader": "ragman-id", "objectives": []}
    listed = staticapi.tasks(StaticClient(data=data))
    assert [t["id"] for t in listed if t["name"].lower() == NAME.lower()] == ["real"]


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
