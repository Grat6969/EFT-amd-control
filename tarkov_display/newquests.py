"""Quests the game has that tarkov.dev's list for your game mode doesn't.

Two kinds:

* PvP quests that tarkov.dev has only filed under PvE (the To the Light line,
  Make Amends and a few more, as of December 2026). Those are taken from its
  PvE file as they are, with the game's own ids: see ``only_in_pve``.
* Quests tarkov.dev doesn't have at all. After a patch it can take them days
  to add new ones, so they're typed in here from the game's quest screen, the
  wiki and quest guides.

Each one steps aside as soon as tarkov.dev has it; what you'd ticked off then
moves to their entry (see ``handover``). Things no source had (a count, a
reward, a requirement) are left out rather than guessed.

Traders, maps, extracts and items are named the way tarkov.dev names them and
looked up in its files, so spots and icons are theirs. Something it doesn't
have yet either (a new map or item) shows by name only.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

PREFIX = "new-"  # ids of quests from here; the game's own are 24 hex digits
MONEY = {"Roubles": "5449016a4bdc2d6f028b456f", "Dollars": "5696686a4bdc2da3298b456a", "Euros": "569668774bdc2da2298b4568"}
MAP_NAMES = {"end-of-the-line": "End of the Line"}  # not on tarkov.dev yet
EOTL = "end-of-the-line"
EVENTS_END = date(2027, 1, 31)  # winter event quests stop showing after this
GH = "The Guiding Hand - "
UN = "[UNTAR Control] "
WD = " [WINTER DROPS 2027]"


# -- short ways to write objectives down ------------------------------------------------------

def _o(type_: str, text: str, map_=None, **more) -> dict:
    return {"type": type_, "description": text, **({"map": map_} if map_ else {}), **more}


def _kill(text, map_=None, n=None, target="Scav", **more):
    return _o("shoot", text, map_, targetNames=[target], shotType="kill", **({"count": n} if n else {}), **more)


def _give(text, items=(), n=1, fir=False, **more):
    return _o("giveItem", text, items=list(items), count=n, foundInRaid=fir, **more)


def _find(text, items, n=1, map_=None):
    return _o("findItem", text, map_, items=list(items), count=n, foundInRaid=True)


def _plant(text, map_, items=(), n=1, **more):
    return _o("plantItem", text, map_, items=list(items), count=n, **more)


def _peace():
    return _o("experience", "Do not attack UNTAR officers", optional=True)


def _quest(id_, name, trader, objectives, after=(), xp=None, items=None, money=None, **more) -> dict:
    return {"id": PREFIX + id_, "name": name, "trader": trader, "objectives": objectives, "after": list(after),
            "experience": xp, "rewards": {**(items or {}), **(money or {})}, **more}


def _season(id_, name, *args, **more) -> dict:
    return _quest(id_, UN + name, "peacekeeper", *args, season=True, **more)


def _drops(id_, name, trader, objectives, **more) -> dict:
    return _quest(id_, name + WD, trader, objectives, season=True, event=True, **more)


K275 = {"Roubles": 275000}
K400 = {"Roubles": 400000}
KNIFE = "Killer's knife"
JAMMER = "Signal jammer"
CABLE = "Stash any Electronics or Energy Elements item "
AFTER_DISCOVERY = [GH + "Price of Scientific Discovery"]

QUESTS = [
    # -- Update 1.4.0.0 (26 December 2026), every mode ----------------------------------------
    _quest("no-one-walks-away", "No One Walks Away from This Business", "ragman", [
        _o("mark", "Mark the Trailer Park extract with an MS2000 Marker on Customs", "customs",
           extract="Trailer Park", markerItem="MS2000 Marker"),
        _o("mark", "Mark the Road to Customs extract with an MS2000 Marker on Shoreline", "shoreline",
           extract="Road to Customs", markerItem="MS2000 Marker"),
        _o("findQuestItem", "Locate and obtain Ragman's case marked by the GPS", "shoreline", questItem="Ragman's case",
           requiredKeys=[["Cottage back door key"]]),
        _o("giveQuestItem", "Hand over the case", questItem="Ragman's case"),
        _kill("Eliminate Scavs at the cottage village and Health Resort on Shoreline", "shoreline", 10),
    ], xp=10000, money={"Roubles": 165000}, standing=0.25, loyalty=2),
    _quest("guiding-hand-failed-retreat", GH + "Failed Retreat", "jaeger", [
        _o("visit", "Investigate the Woods transit area on Reserve", "reserve", transit="woods"),
        _o("visit", "Investigate the first guard barracks on Reserve", "reserve"),
        _o("visit", "Investigate the second guard barracks on Reserve", "reserve"),
    ], xp=28000, items={"CMS surgical kit": 2}, money=K275, loyalty=2),
    _quest("guiding-hand-trails", GH + "Trails", "jaeger", [
        _o("findQuestItem", "Find traces of Povodyr at the transition areas between Lighthouse and Shoreline (open and read the note)",
           "lighthouse", transit="shoreline", questItem="Note about a mark"),
        _o("findQuestItem", "Find traces of Povodyr at the transition areas between Lighthouse and Woods (open and read the note)",
           "woods", transit="lighthouse", questItem="Note about the blind ones"),
        _o("findQuestItem", "Find traces of Povodyr at the transition areas between Customs and Reserve (open and read the note)",
           "customs", transit="reserve", questItem="Note about a path in the night"),
    ], [GH + "Failed Retreat"], 28000, {"Aquamari water bottle with filter": 3, "Water filter": 2}, K275),
    _quest("guiding-hand-the-mark", GH + "The Mark", "jaeger", [
        _plant("Stash a Killer's knife at the sandbags near the Mountain Pass exit on Lighthouse", "lighthouse", [KNIFE], extract="Mountain Pass"),
        _plant("Stash a Killer's knife at the red sand container near the Cliff Descent exit on Reserve", "reserve", [KNIFE], extract="Cliff Descent"),
        _plant("Stash a Killer's knife at the spruce tree next to the Climber's Trail exit on Shoreline", "shoreline", [KNIFE], extract="Climber's Trail"),
    ], [GH + "Trails"], 28000, {"Tokarev SVT-40 7.62x54R rifle": 2}, K275),
    _quest("guiding-hand-blind-ones", GH + "Blind Ones", "jaeger", [
        _kill("Eliminate 2 PMC operatives without dying on Woods, Lighthouse, or Reserve", ["woods", "lighthouse", "reserve"], 2, "PMC"),
    ], [GH + "Trails"], 28000, {"Weapon repair kit": 1, "Body armor repair kit": 1}, K275),
    _quest("guiding-hand-master-of-the-dark", GH + "Master of The Dark", "jaeger", [
        _kill(f"Eliminate any 3 targets during 22:00-06:00 on {name}", map_, 3, "Any", timeFromHour=22, timeUntilHour=6)
        for map_, name in (("woods", "Woods"), ("interchange", "Interchange"), ("lighthouse", "Lighthouse"), ("customs", "Customs"))
    ], [GH + "Trails"], 28000, {"SV-98 7.62x54R bolt-action sniper rifle": 2}, K275),
    _quest("guiding-hand-in-beasts-skin", GH + "In Beast's Skin", "jaeger", [
        _o("taskStatus", f"Complete Povodyr's trial: {trial}", quest=GH + trial, status=["complete"])
        for trial in ("The Mark", "Blind Ones", "Master of The Dark")
    ], [GH + "Trails"]),
    _quest("guiding-hand-invitation", GH + "Invitation", "jaeger", [
        _o("extract", "Use the transit from Woods to End of the Line", "woods"),
        _o("visit", "Follow the symbols and find Boris", EOTL),
        _o("findQuestItem", "Find Boris's last message", EOTL, questItem="Boris's final recording"),
        _o("visit", "Investigate the place where Povodyr held his prisoners", EOTL, optional=True),
        _o("visit", "Investigate Povodyr's torture room", EOTL, optional=True),
        _o("findQuestItem", "Locate and obtain the Rostekhnadzor report on the facility beneath the mountain", EOTL, questItem="Rostekhnadzor report"),
        _o("findItem", "Locate and obtain a tunnel map providing direct access to the bunker", EOTL, items=["Tunnel map"], count=1, optional=True),
        _o("giveQuestItem", "Hand over the report", questItem="Rostekhnadzor report"),
        _o("findQuestItem", "Locate and obtain the internal TerraGroup data on the facility", EOTL, questItem="A.P.'s order"),
        _o("giveQuestItem", "Hand over the data", questItem="A.P.'s order"),
    ], [GH + "In Beast's Skin"], 65000, {"Grizzly medical kit": 2, "Surv12 field surgical kit": 2}, K400),
    _quest("guiding-hand-price-of-scientific-discovery", GH + "Price of Scientific Discovery", "jaeger", [
        _kill("Eliminate 5 of Povodyr's followers", EOTL, 5, "Povodyr's follower"),
        _o("visit", "Search the laboratory lobby on End of the Line", EOTL),
        _o("visit", "Search the laboratory checkpoint on End of the Line", EOTL),
        _o("visit", "Search the laboratory operating room on End of the Line", EOTL),
        _o("findQuestItem", "Locate and obtain a clue about where the documents might be", EOTL, questItem="Note to Pyotr"),
        _o("giveQuestItem", "Hand over the found clue", questItem="Note to Pyotr"),
    ], [GH + "Invitation"], 65000, {"S I C C organizational pouch": 1}, K400),
    _quest("guiding-hand-last-trump-card", GH + "Last Trump Card", "jaeger", [
        _o("visit", "Locate the hall leading to the nuclear reactor", EOTL),
    ], AFTER_DISCOVERY, 65000),
    _quest("junction-station", "Junction Station", "ragman", [
        _find("Find the item in raid: NODE-3 logistics hub invoices", ["NODE-3 logistics hub invoices"], 1, EOTL),
        _give("Hand over the found items", ["NODE-3 logistics hub invoices"], 1, True),
    ], [GH + "Invitation"], 28000, {"Gruppa 99 T30 backpack (Black)": 1}, K275),
    _quest("next-gen-gear", "Next-Gen Gear", "ragman", [
        _find("Find 4 HM-v2 suit kits in raid", ["HM-v2 suit kit"], 4, EOTL),
        _give("Hand over the found suit kits", ["HM-v2 suit kit"], 4, True),
    ], ["Junction Station"], 28000, {"Body armor repair kit": 2}),
    _quest("risk-management", "Risk Management", "peacekeeper", [
        _find("Find the item in raid: NODE-3 facility server", ["NODE-3 facility server"], 2, EOTL),
        _give("Hand over the found items", ["NODE-3 facility server"], 2, True),
    ], [GH + "Invitation"], 28000, {"HK G36 5.56x45 assault rifle": 1, "5.56x45mm M855A1": 60}, {"Euros": 1650}),
    _quest("suspicious-med-history", "Suspicious Med History", "therapist", [
        _give("Hand over the found in raid item: NODE-3 patient medical records", ["NODE-3 patient medical records"], 6, True, map=EOTL),
    ], [GH + "Invitation"], 28000, {"LBT-2670 Slim Field Med Pack (Black)": 1}, K275),
    _quest("dangerous-prototype", "Dangerous Prototype", "therapist", [
        _o("findQuestItem", "Find the injector pouch", EOTL, questItem="Injector pouch"),
    ], AFTER_DISCOVERY),
    _quest("strategic-reserve-reconnaissance", "Strategic Reserve - Reconnaissance", "prapor", [
        _find("Find the item in raid: Tunnel map", ["Tunnel map"], 3, EOTL),
        _give("Hand over the found items", ["Tunnel map"], 3, True),
    ], [GH + "Invitation"], 28000, {"KBP VSK-94 9x39 rifle": 1, "9x39mm SP-5 gs": 60}, K275),
    _quest("strategic-reserve-bunker", "Strategic Reserve - Bunker", "prapor", [
        _o("visit", "Inspect the RUAF checkpoint on End of the Line", EOTL),
        _o("findQuestItem", "Locate and obtain the RSC-1 report", EOTL, questItem="RSC-1 report"),
        _o("giveQuestItem", "Hand over the report", questItem="RSC-1 report"),
    ], ["Strategic Reserve - Reconnaissance"], 28000),
    _quest("strategic-reserve-securing-the-perimeter", "Strategic Reserve - Securing The Perimeter", "prapor", [
        _kill("Eliminate 10 PMC operatives on End of the Line", EOTL, 10, "PMC"),
    ], ["Strategic Reserve - Bunker"], 65000),
    _quest("clear-your-head", "Clear Your Head", "prapor", [
        _kill("Eliminate 10 of Povodyr's followers while using light machine guns", EOTL, 10, "Povodyr's follower"),
    ], AFTER_DISCOVERY, 28000),
    _quest("break-the-leash", "Break the Leash", "jaeger", [
        _kill("Eliminate Povodyr", EOTL, 1, "Povodyr"),
    ], AFTER_DISCOVERY, 65000),
    # -- Older quests tarkov.dev is missing ----------------------------------------------------
    _quest("pay-the-fare", "Pay the Fare!", "ragman", [
        x for tool in ("Pipe grip wrench", "Ratchet wrench", "Electric drill")
        for x in (_find(f"Find the item in raid: {tool}", [tool]), _give(f"Hand over the found {tool}", [tool], 1, True))
    ], xp=30000, items={"Sudak-Tudak marine repair kit": 5}),
    _quest("honest-review", "Honest Review", "btr-driver", [
        _o("visit", "Scout the intersection at the village on Lighthouse", "lighthouse"),
        _o("visit", "Scout the UN checkpoint at the main road on Lighthouse", "lighthouse"),
        _o("visit", "Scout the parking between the two main buildings at the water treatment plant on Lighthouse", "lighthouse"),
        _o("visit", "Share your feedback with the BTR Driver"),
    ], xp=15000),
    _quest("something-of-a-btr-myself", "I'm Something of a BTR Myself", "btr-driver", [
        _kill("Eliminate 15 Scavs with any 7.62x54R caliber weapon on Lighthouse", "lighthouse", 15),
        _o("visit", "Report back to the BTR Driver"),
    ], ["Honest Review"], 30000, {"VPX Flash Storage Module": 2, "Virtex programmable processor": 2, "Military flash drive": 2}),
    _quest("make-amends-buyout", "Make Amends - Buyout", "mechanic", [
        _give("Hand over 1,000,000 RUB to Mechanic", ()),
    ], repeat=True),
    _quest("make-amends-equipment", "Make Amends - Equipment", "mechanic", [
        _give("Hand over 4 found in raid SVDS sniper rifles", ["SVDS 7.62x54R sniper rifle"], 4, True),
    ], ["Make Amends - Buyout"], repeat=True),
    # -- PvP Season: UNTAR Control ----------------------------------------------------------------
    _season("untar-peace-begins-with-me", "Peace Begins with Me", [
        _kill("Eliminate 5 Scavs on Ground Zero, Interchange, Streets of Tarkov, Customs, Woods, Shoreline or Lighthouse",
              ["ground-zero", "interchange", "streets-of-tarkov", "customs", "woods", "shoreline", "lighthouse"], 5), _peace(),
    ], xp=8000, items={"Colt M4A1 5.56x45 assault rifle": 1, "5.56x45mm M855": 120}, money={"Euros": 150}),
    _season("untar-lay-the-cable", "Lay the Cable", [
        _plant(CABLE + "at the tables near the Ural truck at the Customs transit on Interchange", "interchange", transit="customs"),
        _plant(CABLE + "in the storage area of the UNTAR camp south of ULTRA mall on Interchange", "interchange"),
        _plant(CABLE + "at the UN Checkpoint extract on Customs", "customs", extract="UN Checkpoint"),
        _plant(CABLE + "in the shack at the UNTAR observation post above new gas station on Customs", "customs"), _peace(),
    ], [UN + "Peace Begins with Me"], xp=13000, items={"Bottle of Dan Jackiel whiskey": 2, "Salewa first aid kit": 2}, money={"Euros": 750}),
    _season("untar-rerouting", "Rerouting...", [
        _o("findQuestItem", "Locate and obtain the UNTAR mobile unit's intelligence reports on Woods", "woods", questItem="UNTAR mobile unit intelligence"),
        _o("giveQuestItem", "Hand over the reports", questItem="UNTAR mobile unit intelligence"),
        _kill("Eliminate any 10 targets on Woods", "woods", 10, "Any"), _peace(),
    ], [UN + "Lay the Cable"], xp=14000, items={"M67 hand grenade": 5, "M18 smoke grenade (Green)": 3}, money={"Euros": 1050}),
    _season("untar-in-and-out", "In and Out", [
        _plant("Stash an RB-PSP1 key or RB-PSP2 key in the lockers between the PSP Warehouse on Reserve", "reserve", ["RB-PSP1 key", "RB-PSP2 key"]),
        _plant("Stash an RB-PSV1 key or RB-PSV2 key in the yellow forklift near the PSV2 Warehouse on Reserve", "reserve", ["RB-PSV1 key", "RB-PSV2 key"]),
        _o("extract", "Survive and extract from Reserve through the Exit to Woods", "reserve", exitName="Exit to Woods", exitStatus=["Survived"], count=1),
    ], [UN + "Rerouting..."], xp=35000, items={"HighCom Trooper TFO body armor (MultiCam)": 2}),
    _season("untar-decapitate-the-hydra", "Decapitate the Hydra", [
        _kill("Locate and neutralize any 3 Bosses", None, 3, "Any boss"),
    ], [UN + "Rerouting..."], xp=35000, items={"Interceptor OTV body armor (UCP)": 2}),
    _season("untar-full-disclosure", "Full Disclosure", [
        *(_give(f"Find in raid and hand over 10 Scav {what} not associated with UNTAR", (), 10, True)
          for what in ("weapons", "body armors", "backpacks", "chest rigs or plate carriers")),
        _give("Find in raid and hand over 10 face masks", (), 10, True),
    ], [UN + "Decapitate the Hydra"], xp=35000, items={"TerraGroup Labs access keycard": 2}, money={"Euros": 1893}),
    _season("untar-vanguard", "Vanguard", [
        _kill("Eliminate 10 Scavs on Interchange or Streets of Tarkov", ["interchange", "streets-of-tarkov"], 10),
        _kill("Eliminate 7 Scavs on Customs", "customs", 7),
        _kill("Eliminate 7 Scavs on Shoreline", "shoreline", 7),
    ], [UN + "Full Disclosure"], xp=35000, items={"Intelligence folder": 1}, money={"Euros": 1800}),
    _season("untar-radio-silence", "Radio Silence", [
        _plant("Install a Signal jammer at the GPS-marked location near the Cardinal complex on Streets of Tarkov", "streets-of-tarkov", [JAMMER]),
        _plant("Install a Signal jammer at the GPS-marked location on Razvedchikov St. on Streets of Tarkov", "streets-of-tarkov", [JAMMER]),
        _plant("Install a Signal jammer at the GPS-marked location inside ULTRA mall on Interchange", "interchange", [JAMMER],
               requiredKeys=[["EMERCOM medical unit key"]]),
        _plant("Install a Signal jammer at the GPS-marked location near the road on Customs", "customs", [JAMMER]),
        _plant("Install a Signal jammer at the GPS-marked location near the med lab on Customs", "customs", [JAMMER]),
    ], [UN + "Vanguard"], xp=40000, items={"Money case": 1}, money={"Euros": 1500}),
    _season("untar-reshaping-the-market", "Reshaping the Market", [
        _give("Hand over the item: Expeditionary fuel tank (100% resource; community goal)"),
        _give("Hand over the item: Metal fuel tank (100% resource; community goal)"),
    ]),
    # -- Winter events --------------------------------------------------------------------------------
    _quest("christmas-dinner-2026", "Christmas Dinner (2026)", "prapor", [
        _give(f"Hand over {n} found in raid: {item}", [item], n, True) for item, n in (
            ("Salty Dog beef sausage", 5), ("Can of green peas", 5), ("Jar of DevilDog mayo", 5),
            ("Bottle of Tarkovskaya vodka", 1), ("Bottle of Dan Jackiel whiskey", 1), ("Jar of pickles", 3))
    ], xp=10000, items={"6B45 armored rig (General Purpose, EMR)": 3, "ASh-12 12.7x55 assault rifle": 1}, money={"Roubles": 165000}, event=True),
    _quest("cheer-up-2026", "Cheer Up (2026)", "prapor", [
        _o("hideoutStation", "Build the Christmas Tree level 1 in your hideout", station="Christmas Tree", stationLevel=1),
    ], ["Christmas Dinner (2026)"], 10000, money={"Roubles": 165000}, event=True),
    _quest("holiday-beyond-the-means-2026", "Holiday Beyond the Means (2026)", "skier", [
        _kill("Eliminate 10 PMC operatives while dressed as Ded Moroz or Santa (hat and beard)", None, 10, "PMC"),
    ], ["Cheer Up (2026)"], 28000, {"GIAT FAMAS G2 5.56x45 assault rifle": 1}, {"Dollars": 1900}, event=True),
    _quest("illegal-logging-2026", "Illegal Logging (2026)", "jaeger", [
        _kill(f"Eliminate 5 Scavs in the forest area during 22:00-10:00 on {name}", map_, 5, timeFromHour=22, timeUntilHour=10)
        for map_, name in (("woods", "Woods"), ("shoreline", "Shoreline"), ("lighthouse", "Lighthouse"), ("customs", "Customs"))
    ], ["Holiday Beyond the Means (2026)"], 28000, {"HK G3 SEF 7.62x51 battle rifle": 1}, K275, event=True),
    _drops("drops-undesirable-elements", "Undesirable Elements", "peacekeeper", [
        _kill("Eliminate 30 Scavs while using 5.56x45 caliber weapons", None, 30),
    ], after=[UN + "Peace Begins with Me"], xp=3000),
    _drops("drops-a-package-for-good-people", "A Package for Good People", "peacekeeper", [
        _give("Assemble and hand over an HK G36 with a SilencerCo Hybrid 46 suppressor, Walther MRS reflex sight, and black Magpul RVG foregrip",
              ["HK G36 5.56x45 assault rifle"]),
        _give("Hand over any UNTAR helmet"), _give("Hand over any UNTAR body armor"),
    ], after=["Undesirable Elements" + WD], xp=3000),
    _drops("drops-supply-disruptions", "Supply Disruptions", "prapor", [
        _give("Hand over any 5 5.45x39, 7.62x39, or 7.62x54R ammo packs", (), 5),
    ], after=["Undesirable Elements" + WD], xp=3000),
    _drops("drops-empty-shelves", "Empty Shelves", "therapist", [
        _give("Hand over any 10 found in raid medicine items", (), 10, True),
    ], after=["Undesirable Elements" + WD], xp=3000),
    _drops("drops-shortage", "Shortage", "ragman", [
        _give("Hand over any 7 found in raid backpacks", (), 7, True),
    ], after=["Undesirable Elements" + WD], xp=3000),
    _drops("drops-winter-stockpile", "Winter Stockpile", "jaeger", [
        _give("Hand over any 5 found in raid canned food", (), 5, True),
    ], after=["Undesirable Elements" + WD], xp=3000),
    _drops("drops-whos-in-charge-here", "Who's in Charge Here", "peacekeeper", [
        _kill("Locate and neutralize Kaban", "streets-of-tarkov", 1, "Kaban"),
    ], after=[n + WD for n in ("A Package for Good People", "Supply Disruptions", "Empty Shelves", "Shortage", "Winter Stockpile")], xp=10000),
]


# -- names --------------------------------------------------------------------------------------------

def _plain(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _title(name) -> str:
    """A quest's name without tags like [UNTAR Control] or (2026), which sites write differently."""
    return _plain(re.sub(r"\[[^\]]*\]|\((?:20\d\d|winter drops 20\d\d)\)", " ", str(name or ""), flags=re.IGNORECASE))


def _part(text) -> str:
    """An objective's text without counts, which only some sources write in."""
    return " ".join(re.sub(r"\b(?:\d+|any|of|the)\b", " ", _plain(text)).split())


def _objective_id(quest: dict, index: int) -> str:
    return f"{quest['id']}-{index + 1}"


def _named(records: dict, normalized: str) -> Optional[str]:
    return next((k for k, r in records.items() if isinstance(r, dict) and r.get("normalizedName") == normalized), None)


def current(quests: Iterable[dict] = None, today: Optional[date] = None) -> List[dict]:
    """The quests on offer now: event ones go once the event is over."""
    today = today or date.today()
    return [q for q in (QUESTS if quests is None else quests) if not q.get("event") or today <= EVENTS_END]


# -- quests tarkov.dev has under PvE only ----------------------------------------------------------------

def only_in_pve(regular: Iterable[dict], pve: Iterable[dict]) -> List[dict]:
    """Entries of tarkov.dev's PvE task file missing from its PvP one, but for
    those that say they're PvE's."""
    regular = [t for t in regular if isinstance(t, dict)]
    ids, names = {t.get("id") for t in regular}, {_plain(t.get("name")) for t in regular}
    return [t for t in pve if isinstance(t, dict) and t.get("name") and t.get("id") not in ids
            and _plain(t["name"]) not in names and not re.search(r"\bpve\b", t["name"], re.IGNORECASE)]


# -- quests it doesn't have at all ------------------------------------------------------------------------

def _spot(src, map_id: Optional[str], o: dict) -> Optional[dict]:
    """Where an objective next to an extract or transit is, as its zone."""
    m = src.map_index.get(map_id) or {}
    if o.get("extract"):
        found = [x for x in m.get("extracts") or [] if isinstance(x, dict) and _plain(x.get("name")) == _plain(o["extract"])]
    elif o.get("transit"):
        found = [x for x in m.get("transits") or [] if isinstance(x, dict)
                 and (src.map_index.get(x.get("map")) or {}).get("normalizedName") == o["transit"]]
    else:
        return None
    x = next((x for x in found if isinstance(x.get("position"), dict)), None)
    if not x:
        return None
    name = x.get("name") or f"Transit to {(src.map_index.get(x.get('map')) or {}).get('name')}"
    return {"id": x.get("id"), "map": map_id, "name": name, "position": x["position"]}


def raw_tasks(src, listed: Iterable[dict], quests: Iterable[dict] = None) -> Tuple[List[dict], Dict[str, dict]]:
    """The quests not in ``listed`` (tarkov.dev's), laid out like its task file
    (ids for traders, maps, items and quests), and names for the ids in them
    that its files don't know. ``src`` is a staticapi.Source."""
    listed = [t for t in listed if isinstance(t, dict)]
    have = {(t.get("trader"), _title(t.get("name"))) for t in listed}
    ids = {_plain(t.get("name")): t.get("id") for t in listed}
    quests = [(q, _named(src.traders, q["trader"])) for q in current(quests)
              if not (q.get("season") and src.mode == "pve")]
    new = [(q, trader) for q, trader in quests if trader and (trader, _title(q["name"])) not in have]
    by_title = {(t.get("trader"), _title(t.get("name"))): t.get("id") for t in listed}
    for q, trader in quests:
        ids[_plain(q["name"])] = by_title.get((trader, _title(q["name"]))) or (q["id"] if trader else None)
    by_name = {}
    for iid, it in src.items.items():
        by_name.setdefault(_plain(it.get("name")), iid)
    names: Dict[str, dict] = {}

    def unknown(name: str, **more) -> str:
        key = PREFIX + _plain(name).replace(" ", "-")[:55]
        names[key] = {"name": name, **more}
        return key

    def item(name: str) -> str:
        if name in MONEY:
            names[MONEY[name]] = {"name": name, "shortName": name}
            return MONEY[name]
        return by_name.get(_plain(name)) or unknown(name, shortName=name)

    def map_id(name: str) -> str:
        return _named(src.map_index, name) or unknown(MAP_NAMES.get(name, name), normalizedName=name)

    def task(name: str) -> Optional[str]:
        tid = ids.get(_plain(name))
        if tid and tid.startswith(PREFIX):
            names[tid] = {"name": name}
        return tid

    out = []
    for q, trader in new:
        objectives = []
        for i, o in enumerate(q["objectives"]):
            raw = {k: v for k, v in o.items() if k not in ("map", "extract", "transit", "quest")}
            raw["id"] = _objective_id(q, i)
            maps = o.get("map") or []
            raw["maps"] = [map_id(m) for m in ([maps] if isinstance(maps, str) else maps)]
            if "items" in o:
                raw["items"] = [item(x) for x in o["items"]]
            for key in ("questItem", "markerItem"):
                if o.get(key):
                    raw[key] = item(o[key]) if key == "markerItem" else unknown(o[key], shortName=o[key])
            if o.get("requiredKeys"):
                raw["requiredKeys"] = [[item(x) for x in group] for group in o["requiredKeys"]]
            if o.get("station"):
                raw["station"] = next((k for k, st in src.stations.items() if _plain(st.get("name")) == _plain(o["station"])), None) \
                    or unknown(o["station"])
            if o.get("quest"):
                raw["task"] = task(o["quest"])
            zone = _spot(src, raw["maps"][0], o) if len(raw["maps"]) == 1 else None
            if zone:
                raw["zones"] = [zone]
            objectives.append(raw)
        after = [tid for tid in map(task, q.get("after") or []) if tid]
        out.append({
            "id": q["id"], "name": q["name"], "normalizedName": _plain(q["name"]).replace(" ", "-"), "trader": trader,
            "experience": q.get("experience"), "kappaRequired": False, "lightkeeperRequired": False,
            "factionName": "Any", "restartable": bool(q.get("repeat")), "objectives": objectives,
            "taskRequirements": [{"task": tid, "status": ["complete"]} for tid in after],
            "traderRequirements": [{"trader": trader, "requirementType": "level", "compareMethod": ">=", "value": q["loyalty"]}]
            if q.get("loyalty") else [],
            "finishRewards": {"items": [{"item": item(n), "count": c} for n, c in (q.get("rewards") or {}).items()],
                              "traderStanding": [{"trader": trader, "standing": q["standing"]}] if q.get("standing") else []},
        })
    return out, names


def finish(tasks: Iterable[dict], names: Dict[str, dict]) -> None:
    """Fill in the names tarkov.dev's files didn't have, and mark season and event quests."""
    def walk(value):
        if isinstance(value, dict):
            for k, v in (names.get(value.get("id")) or {}).items() if isinstance(value.get("id"), str) else ():
                if not value.get(k):
                    value[k] = v
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    marks = {q["id"]: q for q in QUESTS}
    for t in tasks:
        walk(t)
        for key in ("season", "event"):
            if marks.get(t["id"], {}).get(key):
                t[key] = True


def handover(tasks: Iterable[dict], quests: Iterable[dict] = None) -> Dict[str, str]:
    """Ids from here -> tarkov.dev's, for quests and quest parts it now has."""
    theirs = [t for t in tasks or [] if isinstance(t, dict) and t.get("id") and not str(t["id"]).startswith(PREFIX)]
    by_title: Dict[str, List[dict]] = {}
    for t in theirs:
        by_title.setdefault(_title(t.get("name")), []).append(t)
    out = {}
    for q in QUESTS if quests is None else quests:
        task = next((t for t in by_title.get(_title(q["name"]), [])
                     if (t.get("trader") or {}).get("normalizedName") in (None, q["trader"])), None)
        if not task:
            continue
        out[q["id"]] = task["id"]
        parts = {_part(o.get("description")): o["id"] for o in task.get("objectives") or []
                 if isinstance(o, dict) and o.get("id")}
        for i, o in enumerate(q["objectives"]):
            if _part(o["description"]) in parts:
                out[_objective_id(q, i)] = parts[_part(o["description"])]
    return out
