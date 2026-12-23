import gzip
import io
import json
import struct
import urllib.error
import urllib.request

import pytest

from tarkov_display import prices as prices_mod
from tarkov_display.client import API_URL, drop_nulls, error_message
from tarkov_display.matching import ItemMatcher, candidate_lines
from tarkov_display.ocr import OcrLine, order_by_distance, parse_tesseract_tsv
from tarkov_display.prices import Item, PriceDB, describe, parse_hideout, parse_items, parse_tasks, rub
from tarkov_display.profiles import ScanConfig
from tarkov_display.scanner import capture_rect, ocr_scale
from tarkov_display.screen import to_bmp
from tarkov_display.staticapi import STATIC_URL


# -- sample data shaped like the app gets it ----------------------------------

def raw_item(id, name, short, avg=None, low=None, w=1, h=1, types=(), sell=()):
    """One item as staticapi.price_list gives it."""
    return {
        "id": id, "name": name, "shortName": short, "types": list(types), "width": w, "height": h,
        "basePrice": 1000, "avg24hPrice": avg, "lastLowPrice": low, "low24hPrice": low,
        "changeLast48hPercent": 2.5, "updated": "2026-10-08T00:00:00Z", "link": f"https://tarkov.dev/item/{id}",
        "sellFor": [{"priceRUB": p, "vendor": {"name": v}} for v, p in sell],
    }


API_ITEMS = [
    raw_item("ledx", "LEDX Skin Transilluminator", "LEDX", 1_050_000, 1_000_000,
             sell=[("Flea Market", 1_000_000), ("Therapist", 780_000), ("Jaeger", 600_000)]),
    raw_item("gpu", "Graphics card", "GPU", 450_000, 440_000, w=2, h=1,
             sell=[("Flea Market", 440_000), ("Mechanic", 300_000)]),
    raw_item("salewa", "Salewa first aid kit", "Salewa", 20_000, 18_000, sell=[("Therapist", 12_000)]),
    raw_item("tetriz", "Tetriz portable game console", "Tetriz", 40_000, 39_000, sell=[("Therapist", 25_000)]),
    raw_item("labskey", "TerraGroup Labs keycard (Red)", "Red", None, None, types=["noFlea"],
             sell=[("Therapist", 900_000)]),
    raw_item("m4preset", "Colt M4A1 5.56x45 assault rifle Default", "M4A1", 50_000, types=["preset"]),
    raw_item("m4", "Colt M4A1 5.56x45 assault rifle", "M4A1", 45_000),
]


def item_files():
    """API_ITEMS as json.tarkov.dev's item and trader files hold them."""
    items, traders = {}, {}
    for raw in API_ITEMS:
        offers = [(o["vendor"]["name"], o["priceRUB"]) for o in raw["sellFor"] if o["vendor"]["name"] != "Flea Market"]
        for name, _ in offers:
            traders[f"id-{name}"] = {"id": f"id-{name}", "name": f"{name} name", "normalizedName": name.lower()}
        items[raw["id"]] = dict({k: v for k, v in raw.items() if k not in ("sellFor", "name")}, name=f"{raw['id']} name",
                                sellToTrader=[{"trader": f"id-{n}", "price": p, "currency": "RUB", "priceRUB": p} for n, p in offers])
    return {
        "items": {"data": {"items": items, "itemCategories": {}}, "translations": ["$.data.items.*.name"]},
        "items_en": {"data": {f"{raw['id']} name": raw["name"] for raw in API_ITEMS}},
        "traders": {"data": traders, "translations": ["$.data.*.name"]},
        "traders_en": {"data": {t["name"]: t["name"][:-len(" name")] for t in traders.values()}},
    }


STATIONS = [
    {"name": "Medstation", "levels": [{"level": 3, "itemRequirements": [{"count": 1, "item": {"id": "ledx"}}]}]},
    {"name": "Intelligence Center", "levels": [{"level": 1, "itemRequirements": []}]},
]

TASKS = [
    {"name": "Private Clinic", "objectives": [{"count": 2, "foundInRaid": True, "items": [{"id": "ledx"}]}, {}]},
    # A find + hand-over pair for the same item counts once.
    {"name": "Shortage", "objectives": [
        {"count": 3, "foundInRaid": True, "items": [{"id": "salewa"}]},
        {"count": 3, "foundInRaid": False, "items": [{"id": "salewa"}]},
    ]},
    {"name": "Gunsmith - Part 1", "objectives": [{}]},  # non-item objectives come back empty
]


def make_items():
    items = parse_items(API_ITEMS)
    hideout, quests = parse_hideout(STATIONS), parse_tasks(TASKS)
    for item in items:
        item.hideout = hideout.get(item.id, [])
        item.quests = quests.get(item.id, [])
    return items


def db():
    d = PriceDB()
    d.set_items(make_items())
    return d


def by_id(items, id):
    return next(i for i in items if i.id == id)


# -- parsing ------------------------------------------------------------------

def test_parse_items():
    items = make_items()
    ledx = by_id(items, "ledx")
    assert ledx.best_trader == "Therapist" and ledx.best_trader_price == 780_000
    assert ledx.flea_price == 1_050_000 and ledx.best_place == "Flea Market"
    assert ledx.hideout == ["Medstation 3 x1"] and ledx.quests == ["Private Clinic x2 FiR"]
    gpu = by_id(items, "gpu")
    assert gpu.slots == 2 and gpu.size == "2x1" and gpu.per_slot == 225_000
    key = by_id(items, "labskey")
    assert key.flea_banned and key.flea_price is None and key.best_place == "Therapist"


def test_parse_tasks():
    quests = parse_tasks(TASKS)
    assert quests == {"ledx": ["Private Clinic x2 FiR"], "salewa": ["Shortage x3 FiR"]}


def test_cache_roundtrip(tmp_path):
    path = tmp_path / "prices.json"
    d = PriceDB(path)
    d.set_items(make_items())
    d.needs_updated = 123.0
    d.save_cache()
    again = PriceDB(path)
    assert len(again.items) == len(API_ITEMS)
    assert by_id(again.items, "ledx").hideout == ["Medstation 3 x1"]
    assert again.needs_updated == 123.0
    assert PriceDB(path, game_mode="pve").items == []  # PvE uses its own prices


def test_old_cache_format_is_ignored(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"updated": 1.0, "game_mode": "regular", "items": [
        {"id": "x", "name": "X", "short_name": "X", "width": 1, "height": 1},
    ]}))
    assert PriceDB(path).items == []


# -- talking to tarkov.dev ------------------------------------------------------

class FakeResponse:
    def __init__(self, body, headers=None):
        self.body = body
        self.headers = headers or {}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def http_error(url, status, message):
    body = json.dumps({"errors": [message]}).encode()
    return urllib.error.HTTPError(url, status, "Error", {}, io.BytesIO(body))


class FakeTarkovDev:
    """json.tarkov.dev with the item and trader files. Hideout and quests
    aren't there, so the app asks for those the old way (``needs_ok``)."""

    def __init__(self, monkeypatch, items_ok=True, needs_ok=True):
        self.items_ok, self.needs_ok = items_ok, needs_ok
        self.calls = []
        self.files = item_files()
        monkeypatch.setattr(urllib.request, "urlopen", self.urlopen)

    def kinds(self):
        return [kind for kind, _ in self.calls]

    def urlopen(self, req, timeout):
        assert req.get_header("Accept") == "application/json"
        if req.full_url.startswith(STATIC_URL):
            mode, name = req.full_url[len(STATIC_URL):].split("/", 1)
            self.calls.append((name, mode))
            if name not in self.files or not self.items_ok:
                raise http_error(req.full_url, 503, "Try again later.")
            return FakeResponse(gzip.compress(json.dumps(self.files[name]).encode()), {"Content-Encoding": "gzip"})
        assert req.full_url == API_URL, f"nothing else should be asked: {req.full_url}"
        query = json.loads(req.data)["query"]
        kind, data = ("needs", {"hideoutStations": STATIONS}) if "hideoutStations" in query else ("needs", {"tasks": TASKS})
        self.calls.append((kind, query))
        if not self.needs_ok:
            raise http_error(req.full_url, 410, "GraphQL server retired.")
        return FakeResponse(json.dumps({"data": data}).encode())


@pytest.mark.parametrize("mode", ["regular", "pve"])
def test_prices_come_from_the_mode_s_data_file(monkeypatch, mode):
    api = FakeTarkovDev(monkeypatch)
    d = PriceDB(game_mode=mode)
    assert d.refresh() is True and d.error is None
    assert api.calls[:4] == [("items", mode), ("items_en", mode), ("traders", mode), ("traders_en", mode)]
    assert len(d.items) == len(API_ITEMS)
    ledx = by_id(d.items, "ledx")
    assert ledx.name == "LEDX Skin Transilluminator" and ledx.flea_price == 1_050_000
    assert ledx.best_trader == "Therapist" and ledx.best_trader_price == 780_000
    assert ledx.hideout == ["Medstation 3 x1"] and ledx.quests == ["Private Clinic x2 FiR"]
    assert by_id(d.items, "gpu").size == "2x1"


def test_fresh_refresh_skips_the_shared_file_cache(monkeypatch):
    # After a raid, a data file downloaded a few minutes ago isn't good enough.
    asked = []
    monkeypatch.setattr(prices_mod.staticapi, "price_list",
                        lambda client, max_age: asked.append(max_age) or API_ITEMS)
    d = PriceDB(game_mode="pve")  # PvE prices come from the shared data file
    d.needs_updated = __import__("time").time()  # quest/hideout needs are fresh: not fetched
    assert d.refresh() is True and d.refresh(fresh=True) is True
    assert asked == [d.max_age / 3, prices_mod.FRESH_FILE_AGE] and prices_mod.FRESH_FILE_AGE <= 60
    assert len(d.items) == len(API_ITEMS)


def test_error_message_when_tarkov_dev_is_down(monkeypatch):
    api = FakeTarkovDev(monkeypatch, items_ok=False)
    d = db()
    assert d.refresh() is False
    assert d.error == "HTTP 503: Try again later."
    assert api.kinds() == ["items"]  # one request, no second source to wait for
    assert len(d.items) == len(API_ITEMS)  # the last prices stay
    assert error_message(b"", 500, "Server Error") == "HTTP 500 Server Error"
    assert error_message(b'{"errors": [{"message": "Bad"}]}', 400, "Bad Request") == "HTTP 400: Bad"


@pytest.mark.parametrize("broken", [{"errors": ["busy"]}, {"data": {"items": {}}}])
def test_a_broken_item_file_keeps_the_last_prices(monkeypatch, broken):
    api = FakeTarkovDev(monkeypatch)
    api.files["items"] = broken
    d = db()
    assert d.refresh() is False and d.error
    assert len(d.items) == len(API_ITEMS)


def test_prices_load_when_quest_and_hideout_requests_fail(monkeypatch):
    api = FakeTarkovDev(monkeypatch)
    d = PriceDB()
    assert d.refresh() is True
    assert by_id(d.items, "ledx").hideout == ["Medstation 3 x1"]

    # A later refresh where only prices work keeps the earlier requirements.
    api.needs_ok = False
    d.needs_updated = 0
    assert d.refresh() is True and d.error is None
    ledx = by_id(d.items, "ledx")
    assert ledx.hideout == ["Medstation 3 x1"] and ledx.quests == ["Private Clinic x2 FiR"]
    assert d.needs_updated == 0  # retried next time


def test_requirements_not_refetched_while_fresh(monkeypatch):
    api = FakeTarkovDev(monkeypatch)
    d = PriceDB()
    d.refresh()
    api.calls.clear()
    prices_mod.staticapi.clear_cache()
    assert d.refresh() is True
    assert api.kinds() == ["items", "items_en", "traders", "traders_en"]
    assert by_id(d.items, "ledx").quests == ["Private Clinic x2 FiR"]


def test_partial_graphql_answers_are_used(monkeypatch):
    # tarkov.dev leaves nulls where single entries failed and still sends the rest.
    api = FakeTarkovDev(monkeypatch)
    real = api.urlopen

    def urlopen(req, timeout):
        response = real(req, timeout)
        if req.full_url != API_URL:
            return response
        body = json.loads(response.body)
        for value in body["data"].values():
            value.insert(0, None)
            for entry in value:
                for objective in (entry or {}).get("objectives") or []:
                    objective.get("items", []).append(None)
        body["errors"] = [{"message": "Cannot return null for non-nullable field Task.name."}]
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    d = PriceDB()
    assert d.refresh() is True and d.error is None
    assert len(d.items) == len(API_ITEMS)
    ledx = by_id(d.items, "ledx")
    assert ledx.hideout == ["Medstation 3 x1"] and ledx.quests == ["Private Clinic x2 FiR"]
    assert drop_nulls({"a": [None, {"b": [1, None, [None]]}], "c": None}) == {"a": [{"b": [1, []]}], "c": None}


# -- search, matching and display ----------------------------------------------

def test_search():
    d = db()
    assert d.search("ledx")[0].id == "ledx"
    assert d.search("graph")[0].id == "gpu"
    assert d.search("first aid")[0].id == "salewa"
    assert d.search("m4a1")[0].id == "m4"  # base item before preset
    assert d.search("") == []


def test_match_ocr_text():
    m = ItemMatcher(db().items)
    assert m.match_lines(["LEDX Skin Transilluminator"]).item.id == "ledx"
    assert m.match_lines(["LEDX"]).item.id == "ledx"
    assert m.match_lines(["Graphics cord"]).item.id == "gpu"          # OCR typo
    assert m.match_lines(["Tetrlz portable game console"]).item.id == "tetriz"
    assert m.match_lines(["Salewa first aid kit (400/400)"]).item.id == "salewa"  # extra text
    assert m.match_lines(["Colt M4A1 5.56x45 assault rifle"]).item.id == "m4"
    assert m.match_lines(["Examine", "x2"]) is None


def test_nearest_line_wins():
    m = ItemMatcher(db().items)
    # Nearest the cursor first: a confident hit there beats a neighbour.
    assert m.match_lines(["LEDX", "Tetriz"]).item.id == "ledx"
    assert m.match_lines(["Graphics card", "Tetriz portable game console"]).item.id == "gpu"


def test_tooltip_name_beats_neighbouring_short_name():
    m = ItemMatcher(db().items)
    # The grid cell next to the cursor says "Tetriz"; the tooltip a bit
    # further away names the item actually hovered.
    assert m.match_lines(["Tetriz", "LEDX Skin Transilluminator"]).item.id == "ledx"
    assert m.match_lines(["Tetriz", "LEDX Skin Transilurninator"]).item.id == "ledx"  # OCR slip


def test_wrapped_name():
    m = ItemMatcher(db().items)
    lines = candidate_lines(["LEDX Skin", "Transilluminator"])
    assert m.match_lines(lines).item.id == "ledx"


def test_order_by_distance():
    lines = [OcrLine("far", 500, 300), OcrLine("near", 330, 190), OcrLine("mid", 100, 180)]
    assert [l.text for l in order_by_distance(lines, 320, 180)] == ["near", "mid", "far"]


def test_available_ocr_engine(monkeypatch):
    import importlib.util

    from tarkov_display import ocr

    monkeypatch.setattr(ocr, "find_tesseract", lambda: None)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: (_ for _ in ()).throw(ModuleNotFoundError(name)))
    assert ocr.available_engine() is None
    monkeypatch.setattr(ocr, "find_tesseract", lambda: "tesseract.exe")
    assert ocr.available_engine() == "Tesseract"
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    assert ocr.available_engine() == "Windows OCR"


def test_parse_tesseract_tsv():
    tsv = "\n".join([
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t10\t20\t40\t12\t95\tGraphics",
        "5\t1\t1\t1\t1\t2\t55\t20\t30\t12\t95\tcard",
        "5\t1\t2\t1\t1\t1\t10\t80\t30\t12\t90\tGPU",
        "4\t1\t2\t1\t1\t0\t10\t80\t30\t12\t-1\t",
    ])
    lines = parse_tesseract_tsv(tsv)
    assert [l.text for l in lines] == ["Graphics card", "GPU"]
    assert lines[0].x == (10 + 85) / 2


def test_to_bmp():
    w, h = 3, 2
    bgra = bytes([1, 2, 3, 255]) * (w * h)
    bmp = to_bmp(bgra, w, h)
    assert bmp[:2] == b"BM"
    assert struct.unpack("<I", bmp[2:6])[0] == len(bmp)
    row = 3 * w + 3  # padded to 4 bytes
    assert len(bmp) == 54 + row * h
    assert bmp[54:57] == bytes([1, 2, 3])


def test_capture_rect_scales_with_resolution():
    cfg = ScanConfig(left=100, right=400, up=50, down=50)
    x, y, w, h, cx, cy = capture_rect((1000, 500), 1080, cfg)
    assert (x, y, w, h, cx, cy) == (900, 450, 500, 100, 100, 50)
    x, y, w, h, cx, cy = capture_rect((2000, 1000), 2160, cfg)
    assert (w, h) == (1000, 200) and (x, y) == (1800, 900)


@pytest.mark.parametrize("item_id, size_text", [("gpu", "(2x1)"), ("ledx", None)])
def test_describe(item_id, size_text):
    d = db()
    lines = describe(by_id(d.items, item_id))
    per_slot = next(l for l in lines if l.startswith("Per slot"))
    assert (size_text in per_slot) if size_text else ("(" not in per_slot)


def test_describe_details():
    d = db()
    lines = describe(by_id(d.items, "ledx"))
    assert lines[0] == "LEDX Skin Transilluminator"
    assert any("Therapist" in l for l in lines)
    assert "Hideout: Medstation 3 x1" in lines
    assert "Quests: Private Clinic x2 FiR" in lines
    assert "can't be sold" in describe(by_id(d.items, "labskey"))[1]
    # Saved by an older version, whose price list gave slots but no size.
    assert any("(2 slots)" in l for l in describe(Item("rooster", "Golden rooster figurine", "Rooster", avg24h=60_000, slots=2)))
    assert rub(1234567) == "1 234 567 ₽" and rub(None) == "-"


def test_ocr_scale_respects_engine_limit():
    assert ocr_scale(2, 680, 180, 2600) == 2          # 1080p: doubled
    assert ocr_scale(2, 1360, 360, 2600) == 1         # 4K: doubling would be 2720 px
    assert ocr_scale(3, 600, 100, 10000) == 3
    assert ocr_scale(0, 600, 100, 2600) == 1
