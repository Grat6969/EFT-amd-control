"""Which quest part a screenshot's position ticks (spots.py)."""

from tarkov_display import spots

CUSTOMS, NIGHT, DAY = "customs-id", "night-id", "day-id"


def at(x, z, y=1.0, r=None, top=None, bottom=None, map_id=CUSTOMS):
    """A place: a point, or a square reaching ``r`` metres from its middle."""
    out = {"id": "z", "map": {"id": map_id}, "position": {"x": x, "y": y, "z": z}}
    if r:
        out["outline"] = [{"x": x + dx, "y": y, "z": z + dz} for dx, dz in ((-r, -r), (r, -r), (r, r), (-r, r))]
    if top is not None:
        out.update(top=top, bottom=bottom)
    return out


def part(oid, kind, *places, count=1, text=None, items=()):
    return {"id": oid, "type": kind, "description": text or oid, "count": count, "zones": list(places),
            "possibleLocations": [{"map": {"id": CUSTOMS}, "positions": [{"x": x, "y": y, "z": z} for x, y, z in items]}] if items else []}


def quest(qid, *parts):
    return {"id": qid, "name": qid.upper(), "objectives": list(parts)}


def look(quests, x, z, y=1.0, used=None, progress=None, maps=(CUSTOMS,)):
    if progress is None:
        progress = {"accepted": [q["id"] for q in quests]}
    done, unsure = spots.check(quests, progress, set(maps), {"x": x, "y": y, "z": z}, used)
    return sorted(h.part for h in done), sorted(h.part for h in unsure)


def test_only_what_you_are_standing_on():
    quests = [quest("a", part("mark", "mark", at(100, 100))), quest("b", part("plant", "plantItem", at(108, 100)))]
    assert look(quests, 101.5, 100.8) == (["mark"], [])
    assert look(quests, 104, 100) == ([], [])          # four metres from either
    assert look(quests, 100, 100, y=4.2) == ([], [])   # the floor above
    assert look(quests, 100, 100, maps=("woods-id",)) == ([], [])


def test_only_quests_you_are_on_and_parts_done_at_a_place():
    quests = [quest("a", part("go", "visit", at(0, 0))), quest("b", part("kill", "shoot", at(0, 0)), part("hand", "giveItem"))]
    assert look(quests, 0, 0) == (["go"], [])
    for progress in ({}, {"accepted": ["a"], "tasks": ["a"]}, {"pinned": ["a"], "failed": ["a"]}, {"accepted": ["a"], "objectives": {"go": 1}}):
        assert look(quests, 0, 0, progress=progress) == ([], [])
    assert look(quests, 0, 0, progress={"pinned": ["a"]}) == (["go"], [])  # pinned counts too


def test_a_place_to_go_counts_anywhere_inside_it_and_not_outside():
    quests = [quest("a", part("room", "visit", at(0, 0, y=2, r=10, top=4, bottom=0)))]
    assert look(quests, 9, -9) == (["room"], [])
    assert look(quests, 10.8, 0) == (["room"], [])   # on the doorstep
    assert look(quests, 12, 0) == ([], [])           # the game doesn't count that either
    assert look(quests, 5, 5, y=1.7 + 5) == ([], [])


def test_two_quests_in_one_place_are_not_guessed():
    quests = [quest("a", part("go", "visit", at(0, 0, r=6)), part("mark", "mark", at(0, 0))),
              quest("b", part("plant", "plantItem", at(1, 0)))]
    assert look(quests, 0.4, 0) == (["go"], ["mark", "plant"])     # being there is sure, the rest isn't
    assert look(quests, 0, -2.5) == (["go"], ["mark", "plant"])
    assert look([quests[0], quest("b", part("plant", "plantItem", at(2.5, 0)))], 0, 0) == (["go", "mark"], [])  # clearly nearer


def test_one_quests_parts_at_one_place():
    # Pick one thing up and leave another: both. Two trucks parked side by side: only the one you're at.
    swap = quest("a", part("find", "findQuestItem", items=[(0, 1, 0)]), part("leave", "plantQuestItem", at(1.2, 0)))
    assert look([swap], 0.3, 0) == (["find", "leave"], [])
    trucks = quest("b", part("first", "mark", at(0, 0)), part("second", "mark", at(2.6, 0)))
    assert look([trucks], 0.7, 0) == (["first"], [])
    stash = quest("c", part("food", "plantItem", at(0, 0)), part("water", "plantItem", at(0.2, 0)))
    assert look([stash], 0, 0.5) == (["food", "water"], [])


def test_counts():
    # Three to mark, in three places: one each, and a place only once.
    three = quest("a", part("tanks", "mark", at(0, 0), at(50, 0), at(100, 0), count=3))
    done, _ = spots.check([three], {"accepted": ["a"]}, {CUSTOMS}, {"x": 0.5, "y": 1, "z": 0}, {})
    assert (done[0].have, done[0].after, done[0].target) == (0, 1, 3)
    progress = {"accepted": ["a"], "objectives": {"tanks": 1}}
    used = {"tanks": [done[0].place]}
    assert look([three], 0.5, 0, used=used, progress=progress) == ([], [])
    done, _ = spots.check([three], progress, {CUSTOMS}, {"x": 50, "y": 1, "z": 0}, used)
    assert done[0].after == 2
    # Three to stash in one place (listed for the day and the night map): all of them.
    chains = quest("b", part("chains", "plantItem", at(5, 5, map_id=DAY), at(5, 5, map_id=NIGHT), count=3))
    done, _ = spots.check([chains], {"accepted": ["b"]}, {DAY, NIGHT}, {"x": 5, "y": 1, "z": 5})
    assert done[0].after == 3


def test_a_wide_area_only_counts_for_going_there():
    flare = quest("a", part("flare", "useItem", at(0, 0, r=60)), part("yard", "visit", at(0, 0, r=60)))
    assert look([flare], 20, 20) == (["yard"], [])  # being in the yard doesn't say you fired one


def test_versions_of_a_map_are_the_same_ground():
    maps = [{"id": i, "normalizedName": n} for i, n in (("1", "factory"), ("2", "night-factory"), ("3", "ground-zero"),
                                                       ("4", "ground-zero-21"), ("5", "the-lab"))]
    assert spots.same_ground(maps, "2") == {"1", "2"} and spots.same_ground(maps, "3") == {"3", "4"}
    assert spots.same_ground(maps, "5") == {"5"}
    assert spots.same_ground(maps, "gone") == {"gone"} and spots.same_ground(None, None) == set()


def test_parts_that_have_to_be_done_in_one_raid():
    scout = quest("scout", part("a", "visit", text="Scout the park (In one raid)"), part("b", "visit", text="Scout the cinema (In one raid)"),
                  part("c", "giveItem", text="Hand over the report"))
    assert spots.unfinished_in_one_raid([scout], {"objectives": {"a": 1, "c": 1}}) == {"scout": ["a"]}
    assert spots.unfinished_in_one_raid([scout], {"objectives": {"a": 1, "b": 1}}) == {}  # all done: they stay
    assert spots.unfinished_in_one_raid([scout], {"objectives": {"c": 1}}) == {}
    assert spots.unfinished_in_one_raid([scout], {"objectives": {"a": 1}, "tasks": ["scout"]}) == {}
    kills = quest("kills", part("k", "shoot", text="Eliminate 3 PMCs in a single raid", count=3))
    assert spots.unfinished_in_one_raid([kills], {"objectives": {"k": 2}}) == {"kills": ["k"]}
    assert spots.unfinished_in_one_raid([kills], {"objectives": {"k": 3}}) == {}


def test_odd_data_is_skipped():
    quests = [None, {"id": "a", "name": "A"}, quest("b", {"type": "visit"}, "x", {"id": "o", "type": "visit", "zones": [None, {"map": None}]},
                                                  {"id": "p", "type": "findQuestItem", "possibleLocations": [None, {"map": {"id": CUSTOMS}, "positions": [None, {"y": 1}]}]})]
    assert spots.check(quests, {"accepted": ["a", "b"]}, {CUSTOMS}, {"x": 0, "y": 0, "z": 0}) == ([], [])
