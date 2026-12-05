import json
import threading
import urllib.error
import urllib.request

import pytest

from tarkov_display.server import Server, find_running

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(server, path, method="GET", body=None, token=True, headers=None, raw=None):
    hdrs = dict(headers or {})
    if token:
        hdrs["X-Token"] = server.token
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", data=data, method=method, headers=hdrs)
    try:
        with OPENER.open(req, timeout=10) as resp:
            return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers


class FakeCtx:
    def __init__(self):
        self.clients = []
        self.changes = []

    def on_clients(self, n):
        self.clients.append(n)

    def state(self):
        return {"watcher": "waiting for game"}

    def bootstrap(self):
        return {"version": "test"}

    def progress_change(self, body):
        if body.get("op") == "bad":
            raise ValueError("unknown change 'bad'")
        self.changes.append(body)
        return {"ok": True}

    def dataset(self, name, wait):
        raise KeyError(f"unknown dataset {name}")


@pytest.fixture()
def server():
    s = Server(FakeCtx(), 0)
    s.start()
    yield s
    s.stop()


def test_token_and_host_are_required(server):
    assert call(server, "/api/bootstrap")[0] == 200
    assert call(server, "/api/bootstrap", token=False)[0] == 403
    assert call(server, "/api/bootstrap?token=%C3%BC", token=False)[0] == 403  # not a 500
    assert call(server, "/api/bootstrap", token=False, headers={"X-Token": "\u00fc"})[0] == 403
    status, body, _ = call(server, "/api/bootstrap", headers={"Host": "evil.example"})
    assert status == 403 and b"bad host" in body
    # Hello is open (used to find a running copy) but still checks the host.
    assert call(server, "/api/hello", token=False)[0] == 200
    assert find_running(server.port)["app"] == "tarkov-companion"
    assert find_running(1) is None


def test_index_carries_token_and_strict_csp(server):
    status, body, headers = call(server, "/", token=False)
    assert status == 200 and server.token.encode() in body
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["Cache-Control"] == "no-store"


def test_static_files_and_traversal(server, monkeypatch):
    import mimetypes

    # Windows registries sometimes map .css/.js to text/plain; we must not care.
    monkeypatch.setattr(mimetypes, "guess_type", lambda *a, **k: ("text/plain", None))
    status, body, headers = call(server, "/static/js/lib.js", token=False)
    assert status == 200 and headers["Content-Type"].startswith("text/javascript")
    assert call(server, "/static/css/app.css", token=False)[2]["Content-Type"].startswith("text/css")
    for path in ("/static/../server.py", "/static/%2e%2e/server.py", "/static/../../tarkov_display/server.py", "/server.py"):
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}")
        try:
            OPENER.open(req, timeout=5)
            raise AssertionError(f"{path} was served")
        except urllib.error.HTTPError as exc:
            assert exc.code in (403, 404)


def test_post_rules(server):
    assert call(server, "/api/progress", "POST", {"op": "tasks"})[0] == 200
    status, body, _ = call(server, "/api/progress", "POST", {"op": "bad"})
    assert status == 400 and b"unknown change" in body
    status, _, _ = call(server, "/api/progress", "POST", raw=b'{"op":"tasks"}', headers={"Content-Type": "text/plain"})
    assert status == 415  # plain form posts can't drive the app
    status, _, _ = call(server, "/api/progress", "POST", raw=b"{not json", headers={"Content-Type": "application/json"})
    assert status == 400
    assert call(server, "/api/nothing")[0] == 404
    assert call(server, "/api/data/nope")[0] == 400


def test_events_stream(server):
    got = []

    def listen():
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/events?token={server.token}")
        with OPENER.open(req, timeout=10) as resp:
            for raw in resp:
                line = raw.decode().strip()
                if line.startswith("event:"):
                    got.append(line.split(":", 1)[1].strip())
                if len(got) >= 2:
                    return

    t = threading.Thread(target=listen, daemon=True)
    t.start()
    for _ in range(100):
        if server.events.count:
            break
        threading.Event().wait(0.02)
    server.events.publish("scan", {"item": None})
    t.join(5)
    assert got == ["state", "scan"]
    assert server.ctx.clients[0] == 1


# -- the real app with demo data (the webapp fixture is in conftest.py) ---------------

def body(resp):
    return json.loads(resp[1])


def test_app_api_end_to_end(webapp):
    s = webapp.server
    boot = body(call(s, "/api/bootstrap"))
    assert boot["settings"]["gameMode"] == "regular" and boot["progress"]["player_level"] == 1

    items = body(call(s, "/api/items"))["items"]
    ledx = next(i for i in items if i["short"] == "LEDX")
    assert ledx["avg"] == 1020000 and ledx["trader"] == "Therapist"

    tasks = body(call(s, "/api/data/tasks?wait=10"))["data"]
    assert any(t["name"] == "Private Clinic" for t in tasks)

    detail = body(call(s, f"/api/item/{ledx['id']}"))
    assert detail["item"]["name"].startswith("LEDX") and detail["history"]

    prog = body(call(s, "/api/progress", "POST", {"op": "tasks", "ids": [tasks[0]["id"]], "done": True}))
    assert prog["tasks"] == [tasks[0]["id"]]

    d = body(call(s, "/api/display", "POST", {"op": "select", "name": "night"}))
    assert d["active"] == "night"
    d = body(call(s, "/api/display", "POST", {"op": "save_profile", "name": "night", "profile": {
        "brightness": 999, "contrast": 120, "saturation": 150, "gamma": 9, "temperature": None}}))
    assert d["profiles"]["night"]["brightness"] == 100 and d["profiles"]["night"]["gamma"] == 3.0
    assert call(s, "/api/display", "POST", {"op": "delete_profile", "name": "nope"})[0] == 400


def test_needs_follow_progress(webapp):
    ledx = next(i for i in webapp.app.prices.items if i.short_name == "LEDX")
    webapp.store.refresh("tasks")
    webapp.store.refresh("hideout")
    needs = webapp.item_needs(ledx.id)
    assert any("Private Clinic x2 FiR" in text for _, text in needs)
    clinic = next(t for t in webapp.store.snapshot("tasks")["data"] if t["name"] == "Private Clinic")
    webapp.progress.apply({"op": "tasks", "ids": [clinic["id"]], "done": True})
    assert not any("Private Clinic" in text for _, text in webapp.item_needs(ledx.id))


def test_game_mode_switch_swaps_data(webapp):
    s = webapp.server
    call(s, "/api/progress", "POST", {"op": "profile", "player_level": 30})
    old_store = webapp.store
    boot = body(call(s, "/api/settings", "POST", {"gameMode": "pve"}))
    assert boot["settings"]["gameMode"] == "pve"
    assert webapp.store is not old_store and webapp.store.game_mode == "pve"
    assert boot["progress"]["player_level"] == 1  # PvE progress is separate
    assert call(s, "/api/settings", "POST", {"gameMode": "arena"})[0] == 400
    body(call(s, "/api/settings", "POST", {"gameMode": "regular"}))
    assert body(call(s, "/api/progress"))["player_level"] == 30


def test_popup_placement_stays_on_the_monitor():
    from tarkov_display.popup import place_beside

    screen = (0, 0, 1920, 1080)
    assert place_beside((500, 500), (300, 200), screen) == (530, 270)        # right of and above the cursor
    assert place_beside((1800, 500), (300, 200), screen) == (1470, 270)      # flips left near the right edge
    assert place_beside((500, 50), (300, 200), screen) == (530, 80)          # no room above: below, not over the cursor
    second = (1920, 0, 4480, 1440)                                             # monitor to the right
    assert place_beside((4400, 1400), (300, 200), second) == (4070, 1170)
    assert place_beside((1925, 700), (300, 200), second)[0] >= 1920


def test_shutdown_releases_hotkeys_and_display_before_the_port(webapp):
    # A restarted copy starts once the port is free; by then the hotkeys must
    # be free and the display back to normal.
    order = []
    real_stop = webapp.server.stop
    webapp.app.shutdown = lambda: order.append("app")
    webapp.server.stop = lambda: (order.append("server"), real_stop())
    webapp.shutdown()
    assert order == ["app", "server"]


def test_display_state_reports_taken_hotkeys(webapp):
    import types

    assert body(call(webapp.server, "/api/display"))["hotkeysTaken"] == []
    webapp.app.hotkeys = types.SimpleNamespace(failed=["Ctrl+Alt+P"], stop=lambda: None)
    state = body(call(webapp.server, "/api/display"))
    assert state["hotkeysTaken"] == ["Ctrl+Alt+P"] and "ocr" in state


def test_window_fits_small_and_scaled_screens():
    from tarkov_display.window import WINDOW_SIZE, fit_window

    assert fit_window(WINDOW_SIZE, (2560, 1400), 96) == WINDOW_SIZE        # big screen: as designed
    assert fit_window(WINDOW_SIZE, (1920, 1040), 144) == (1203, 651)      # 1080p laptop at 150%
    assert fit_window(WINDOW_SIZE, (1366, 728), 96) == (1284, 684)        # small screen
    assert fit_window(WINDOW_SIZE, (1920, 1040), 0) == (1480, 940)        # unknown DPI: treated as 96


def test_markers_api(webapp, monkeypatch):
    s = webapp.server
    published = []
    monkeypatch.setattr(webapp, "publish", lambda event, data: published.append(event))
    status, resp, _ = call(s, "/api/markers", "POST", {"op": "add", "image": "customs-2d", "x": 0.5, "y": 0.5, "note": "hi"})
    assert status == 200 and json.loads(resp)["customs-2d"][0]["note"] == "hi"
    assert published == ["markers"]
    assert call(s, "/api/markers", "POST", {"op": "add", "image": "customs-2d", "x": "x", "y": 0})[0] == 400
    assert body(call(s, "/api/markers"))["customs-2d"][0]["note"] == "hi"
    assert body(call(s, "/api/bootstrap"))["markers"]["customs-2d"][0]["note"] == "hi"


def test_quest_map_api(webapp):
    s = webapp.server
    data = body(call(s, "/api/questmap/customs"))
    assert data["picture"]["kind"] == "svg" and data["picture"]["key"] == "customs"
    names = [q["name"] for q in data["quests"]]
    assert names == sorted(names, key=str.lower) and "Delivery from the Past" in names and "Checking" in names
    assert data["outside"] == 1  # the demo puts one pocket-watch spot off the map
    assert body(call(s, "/api/questmap/the-lab"))["picture"]["kind"] == "tiles"
    assert body(call(s, "/api/questmap/woods"))["picture"] is None  # no interactive map in the demo
    assert call(s, "/api/questmap/nowhere")[0] == 400
    assert call(s, "/api/questmap/Bad_Name")[0] == 404

    # The drawing, for an <img>: the token comes in the address.
    assert call(s, "/api/mapsvg/customs", token=False)[0] == 403
    status, svg, headers = call(s, f"/api/mapsvg/customs?token={s.token}", token=False)
    assert status == 200 and headers["Content-Type"] == "image/svg+xml" and headers["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in headers["Content-Security-Policy"] and "default-src 'none'" in headers["Content-Security-Policy"]
    assert b"<script" not in svg and b"Second_Floor" not in svg and b"Ground_Level" in svg
    assert call(s, "/api/mapsvg/woods")[0] == 400 and call(s, "/api/mapsvg/the-lab")[0] == 400  # no drawing for these
