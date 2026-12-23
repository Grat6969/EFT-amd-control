"""The app's window in a real browser: the map, the search box and the layout you pick.

Skipped without Playwright and a Chromium browser, which the normal test
setup doesn't have:

    pip install playwright && python -m playwright install chromium
"""

import pytest

playwright = pytest.importorskip("playwright.sync_api")

PAGES = ["home", "advisor", "items", "pricewatch", "barters", "crafts", "ammo", "quests", "story", "raid", "hideout", "needed",
         "achievements", "maps/customs", "keys", "bosses", "traders", "display", "settings"]


@pytest.fixture()
def window(webapp):
    """Opens the app's window; gives (page, open) where open(path) loads another one."""
    with playwright.sync_playwright() as p:
        browser = None
        for options in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
            try:
                browser = p.chromium.launch(args=["--no-proxy-server"], **options)
                break
            except playwright.Error:
                continue
        if browser is None:
            pytest.skip("no Chromium browser for Playwright")
        context = browser.new_context(viewport={"width": 1480, "height": 940})
        problems = []

        def open_page(path=""):
            page = context.new_page()
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.goto(webapp.server.url + path)
            return page

        page = open_page()
        page.wait_for_selector(".nav-link")
        yield page, open_page
        browser.close()
        assert not problems


def go(page, route, ready=None):
    page.evaluate("(h) => { location.hash = h; }", "#/" + route)
    page.wait_for_timeout(300)
    page.wait_for_function("() => !document.querySelector('.content .loading')")
    if ready:
        page.wait_for_selector(ready)


def names(page):
    """Every name picked to be on the map (and the one pointed at), with or without room for it."""
    page.wait_for_timeout(100)
    return sorted(page.eval_on_selector_all(".map-name", "els => els.filter((e) => e.getClientRects().length).map((e) => e.textContent)"))


def written(page):
    """The names that are really there: [text, left, top, right, bottom]."""
    page.wait_for_timeout(100)
    return page.eval_on_selector_all(".map-name", """els => els
      .filter((e) => e.getClientRects().length && getComputedStyle(e).visibility === "visible")
      .map((e) => { const r = e.getBoundingClientRect(); return [e.textContent, r.left, r.top, r.right, r.bottom]; })""")


def overlapping(found):
    return [(a[0], b[0]) for i, a in enumerate(found) for b in found[i + 1:]
            if a[1] < b[3] - 0.5 and b[1] < a[3] - 0.5 and a[2] < b[4] - 0.5 and b[2] < a[4] - 0.5]


def view(page):
    return page.evaluate("document.querySelector('.viewer > img').style.transform")


def zoom_in(page, times=3):
    for _ in range(times):
        page.locator(".viewer-tools button[title='Zoom in']").click()


def card(page, title):
    return page.locator(".card", has=page.locator("h3", has_text=title)).first


def pick(page, name):
    page.locator(".map-names button", has_text=name).click()


def own_keys(webapp, *short_names):
    from tests import demo

    for short in short_names:
        webapp.progress_change({"op": "owned", "item": demo.ref(short)["id"], "count": 1})


def test_pick_which_names_show_on_the_map(webapp, window):
    page, _ = window
    own_keys(webapp, "Factory", "314")
    webapp.markers_change({"op": "add", "image": "customs", "x": 0.5, "y": 0.3, "note": "Stash by the rocks", "color": "green"})
    go(page, "maps/customs", ".place-pin.mine .pp-dot")
    everything = names(page)
    keys = ["Dorm room 314 marked key", "Factory emergency exit key", "Factory emergency exit key"]
    for one in [*keys, "Crossroads", "Transit to Woods", "Chumming", "Stash by the rocks"]:
        assert one in everything

    pick(page, "Keys")  # the names of your own keys go too, but their dots stay
    assert names(page) == sorted(n for n in everything if n not in keys)
    assert page.locator(".place-pin.mine").count() == 3
    pick(page, "Quests")
    pick(page, "Notes")
    assert "Crossroads" in names(page) and "Chumming" not in names(page) and "Stash by the rocks" not in names(page)
    extracts_only = names(page)

    pick(page, "None")
    assert names(page) == []
    page.locator(".place-pin.mine .pp-dot").first.hover()  # pointing at a marker names it
    assert len(names(page)) == 1 and names(page)[0] in keys
    page.mouse.move(2, 2)
    pick(page, "None")  # again: back to what you had
    assert names(page) == extracts_only

    page.reload()
    page.wait_for_selector(".place-pin.mine .pp-dot")
    assert names(page) == extracts_only


def test_names_after_the_old_labels_switch(webapp, window):
    page, _ = window
    own_keys(webapp, "Factory")
    page.evaluate("localStorage.setItem('tc.map.labels', 'false')")  # how 1.18.0 saved it
    page.evaluate("localStorage.setItem('tc.map.layers', JSON.stringify({extract: false, transit: false}))")
    go(page, "maps/customs", ".place-pin.mine .pp-dot")
    assert names(page) == []
    assert page.locator(".place-pin.extract").count() == 0
    pick(page, "Extracts")  # not on the map: picking their names shows them
    assert "Crossroads" in names(page) and "Factory emergency exit key" not in names(page)


def test_popped_out_map_follows_the_names(webapp, window):
    page, open_page = window
    go(page, "maps/customs", ".place-pin.extract .pp-dot")
    popout = open_page("?popout=1#/maps/customs?image=customs")
    popout.wait_for_selector(".place-pin.extract .pp-dot")
    assert "Crossroads" in names(popout)
    pick(page, "None")
    assert names(popout) == []


def test_search_results_are_on_top_of_every_page(window):
    page, _ = window
    covered = {}
    for route in PAGES:
        go(page, route)
        box = page.locator(".gsearch input")
        box.click()
        box.fill("a")
        page.wait_for_selector(".gs-results.open .gs-row")
        # What the mouse would hit along each row that's in view.
        under = page.evaluate("""() => {
          const list = document.querySelector(".gs-results").getBoundingClientRect();
          return [...document.querySelectorAll(".gs-row")].filter((row) => {
            const r = row.getBoundingClientRect(), y = r.top + r.height / 2;
            if (y > list.bottom) return false;
            return Array.from({ length: 24 }, (_, i) => r.left + r.width * (i + 0.5) / 24)
              .some((x) => !row.contains(document.elementFromPoint(x, y)));
          }).map((row) => row.textContent);
        }""")
        if under:
            covered[route] = under
        page.keyboard.press("Escape")
    assert covered == {}


def test_names_keep_out_of_each_others_way(webapp, window):
    page, _ = window
    for i in range(14):  # a crowd of your own markers, a few steps apart
        webapp.markers_change({"op": "add", "image": "customs", "x": 0.5 + 0.012 * (i % 5), "y": 0.4 + 0.02 * (i // 5),
                               "note": f"Marker number {i}", "color": "red"})
    go(page, "maps/customs", ".marker-pin svg")
    everything, first = len(names(page)), written(page)
    assert overlapping(first) == [] and 5 < len(first) < everything  # some had no room
    zoom_in(page, 6)
    closer = written(page)
    assert overlapping(closer) == []
    count = lambda found: sum(n[0].startswith("Marker number") for n in found)  # noqa: E731
    assert count(closer) > count(first)  # zooming in makes room
    page.locator(".viewer-tools button[title=Fit]").click()
    page.mouse.move(2, 2)
    whole = count(written(page))
    page.locator(".marker-pin.crowded svg").last.hover()  # no room, but you're pointing at it
    assert count(written(page)) == whole + 1

    before = page.locator(".marker-pin .map-name").first.bounding_box()["height"]
    page.locator(".map-size").click()  # bigger names and markers
    assert page.locator(".marker-pin .map-name").first.bounding_box()["height"] > before * 1.2
    page.mouse.move(2, 2)
    assert overlapping(written(page)) == []


def test_map_keeps_where_you_were_looking(webapp, window):
    page, _ = window
    go(page, "maps/customs", ".place-pin.extract .pp-dot")
    whole = view(page)
    page.set_viewport_size({"width": 1700, "height": 940})  # showing all of it: grows with the window
    page.wait_for_timeout(200)
    assert view(page) != whole
    page.set_viewport_size({"width": 1480, "height": 940})
    page.wait_for_timeout(200)
    assert view(page) == whole

    zoom_in(page)
    spot = view(page)
    assert spot != whole
    webapp.publish("position", {"map": "customs"})  # your next in-raid screenshot
    page.wait_for_timeout(600)
    assert view(page) == spot
    go(page, "quests")
    go(page, "maps", ".place-pin.extract .pp-dot")  # the last map you had open, where you left it
    assert view(page) == spot
    # A raid starts: the whole map again.
    page.evaluate("""async () => {
      const { emit, store } = await import("/static/js/store.js");
      store.state = { ...store.state, raid: { normalizedName: "customs", name: "Customs", raidId: "r1", time: "now" } };
      emit("state");
      location.hash = "#/maps/customs?raid";
    }""")
    page.wait_for_timeout(300)
    page.wait_for_selector(".place-pin.extract .pp-dot")
    page.wait_for_timeout(200)
    assert view(page) == whole


def test_quest_areas_can_be_hidden(window):
    page, _ = window
    go(page, "maps/customs", ".quest-pin .qp-dot")
    areas = page.locator(".quest-zones polygon")
    assert areas.count() > 1
    page.locator(".place-toggles button", has_text="Quest areas").click()
    assert areas.count() == 0
    page.locator(".quest-row .marker-note", has_text="Chumming").click()  # a quest you pick still shows its own
    assert areas.count() == 1


def test_compact_maps_page_fits_the_window(window):
    page, _ = window
    go(page, "maps/customs", ".place-pin.extract .pp-dot")
    bottom = "document.querySelector('.viewer').getBoundingClientRect().bottom <= innerHeight"
    assert not page.evaluate(bottom)
    page.locator(".map-about button", has_text="Compact").click()
    page.wait_for_timeout(200)
    assert page.evaluate(bottom)
    assert not page.locator(".map-about").is_visible() and "8-12 players" in page.locator(".map-line").inner_text()
    page.reload()
    page.wait_for_selector(".place-pin.extract .pp-dot")
    assert page.evaluate(bottom)
    page.locator(".map-line button", has_text="Full view").click()
    assert page.locator(".map-about").is_visible()


def test_layout_settings(webapp, window):
    page, open_page = window
    sidebar = lambda: page.eval_on_selector_all(".nav-link", "els => els.map((e) => e.getAttribute('href'))")  # noqa: E731
    everything = sidebar()
    go(page, "settings", ".setting.wide")
    layout = card(page, "Layout")
    layout.locator(".fchip", has_text="Achievements").click()
    assert sidebar() == [p for p in everything if p != "#/achievements"]
    page.locator(".gsearch input").fill("achie")  # hidden from the sidebar, not gone
    page.keyboard.press("Enter")
    page.wait_for_function("() => location.hash === '#/achievements'")

    go(page, "settings", ".setting.wide")
    layout = card(page, "Layout")
    layout.locator(".setting.wide", has_text="The cards on the Home page").locator(".fchip", has_text="Wipe").click()
    page.wait_for_selector("text=The Lab")
    for name in ("Factory", "The Lab"):
        layout.locator(".setting.wide", has_text="The maps listed").locator(".fchip", has_text=name).click()
    layout.locator("select").select_option("raid")

    go(page, "home")
    titles = page.locator(".content h3").all_inner_texts()
    assert len(titles) == 8 and "WIPE" not in [t.upper() for t in titles]
    listed = lambda: page.locator(".map-card-name").all_inner_texts()  # noqa: E731
    go(page, "maps/customs", ".map-card")
    assert "Woods" in listed() and "Factory" not in listed()
    go(page, "maps/factory", ".map-card")  # asked for: it's listed while it's open
    assert "Factory" in listed()
    go(page, "keys", ".toolbar select")
    assert "The Lab" not in page.locator(".content .toolbar select").first.inner_text()
    from tests import demo

    lab = next(q for q in demo.QUESTS if q["name"] == "Lab Rat")
    webapp.progress_change({"op": "pin", "ids": [lab["id"]], "pinned": True})
    go(page, "raid", ".raid-maps .fchip")
    chips = page.locator(".raid-maps").inner_text()
    assert "The Lab" in chips and "Factory" not in chips  # a pinned quest there brings it back

    fresh = open_page()  # how the app opens its window: no page in the address
    fresh.wait_for_selector(".raid-maps")
    assert fresh.evaluate("location.hash") == "#/raid"
    fresh.evaluate("localStorage.setItem('tc.layout.start', JSON.stringify('last'))")
    go(fresh, "ammo")
    again = open_page()
    again.wait_for_function("() => location.hash === '#/ammo'")


# -- around a raid (log events go in as the log reader hands them over) ---------------------------

class Game:
    """Tarkov's side: quests taken, raids, screenshots."""

    def __init__(self, webapp, monkeypatch):
        self.webapp = webapp
        monkeypatch.setattr(webapp, "refresh_after_raid", lambda: False)
        for name in ("tasks", "maps", "mapimages"):
            webapp.store.refresh(name)

    def event(self, kind, back=0.0, **data):
        import time

        from tarkov_display import gamelogs

        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - back))
        self.webapp.link._on_event(gamelogs.Event(kind, when, data, "regular"), False)
        self.webapp.publish("state", self.webapp.state())  # the app's own loop does this twice a second

    def take(self, *names):
        for name in names:
            self.event("quest", questId=self.quest(name)["id"], status="started")

    def load(self, where="bigmap", raid="AAAAAA", back=0.0):
        self.event("raid", map=where, online=True, raidId=raid)
        self.event("raid_started", back=back)

    def end(self):
        self.event("raid_end", map=None, raidId=None)

    def shot(self, x, y, z):
        self.webapp.link._on_position({"x": x, "y": y, "z": z, "time": 1})

    @staticmethod
    def quest(name):
        from tests import demo

        return next(q for q in demo.QUESTS if q["name"] == name)


@pytest.fixture()
def game(webapp, monkeypatch):
    return Game(webapp, monkeypatch)


def done(webapp, quest, n=0):
    return webapp.progress.snapshot()["objectives"].get(Game.quest(quest)["objectives"][n]["id"], 0)


def test_the_list_after_a_raid(webapp, window, game):
    page, open_page = window
    game.take("Checking", "Bad Rep Evidence", "Shootout Picnic")
    game.load()
    game.shot(120.5, 1.8, -100.2)
    page.wait_for_selector(".toast.good >> text=Ticked Locate and obtain the bronze pocket watch")
    assert page.locator(".recap").count() == 0
    game.end()
    page.wait_for_selector(".recap")
    text = page.locator(".recap").inner_text()
    assert "What did you finish on Customs?" in text and "Ticked from your screenshot" in text
    assert "Obtain the secure folder" in text and "Eliminate 15 Scavs on Woods" not in text  # another map
    assert "Hand over" not in text  # not done in a raid

    row = page.locator(".recap li", has_text="Obtain the secure folder")
    row.locator(".obj-check").click()
    page.wait_for_selector(".recap li.done >> text=Obtain the secure folder")  # stays on the list, ticked
    assert done(webapp, "Bad Rep Evidence") == 1
    page.locator(".recap .toast-x").click()
    assert page.locator(".recap").count() == 0
    page.locator(".recap-chip").click()  # later: the button at the top brings it back
    page.wait_for_selector(".recap")
    page.locator(".recap-foot button").click()
    page.wait_for_function("() => !document.querySelector('.recap')")
    page.wait_for_timeout(200)
    assert webapp.link.recaps == [] and not page.locator(".recap-chip").is_visible()

    # Counted parts, and a window opened after the raid ended.
    game.load("Woods", "BBBBBB")
    game.end()
    page.wait_for_selector(".recap")
    late = open_page()
    late.wait_for_selector(".recap >> text=Eliminate 15 Scavs on Woods")
    late.locator(".recap button[title=More]").click()
    late.wait_for_function("() => document.querySelector('.recap .stepper span').textContent === '1'")
    assert done(webapp, "Shootout Picnic") == 1
    game.load("Woods", "CCCCCC")  # the next raid: out of the way
    page.wait_for_function("() => !document.querySelector('.recap')")


def test_nothing_to_ask_after_a_raid(webapp, window, game):
    page, _ = window
    game.take("Shootout Picnic")  # Woods only
    game.load()
    game.end()
    page.wait_for_timeout(700)
    assert page.locator(".recap").count() == 0 and webapp.link.recaps == []


def test_undo_and_which_one(webapp, window, game):
    page, _ = window
    game.take("Checking")
    game.load()
    game.shot(120.5, 1.8, -100.2)
    page.wait_for_selector(".toast.good")
    assert done(webapp, "Checking") == 1
    page.locator(".toast.good .toast-act").click()
    page.wait_for_timeout(300)
    assert done(webapp, "Checking") == 0

    ids = [Game.quest(q)["objectives"][0]["id"] for q in ("Checking", "Bad Rep Evidence")]
    webapp.publish("gamelog", {"kind": "spot", "time": "2026-12-23 08:00:00", "done": [], "unsure": [
        {"quest": "q1", "name": "Checking", "part": ids[0], "text": "Obtain the watch", "have": 0, "after": 1, "target": 1},
        {"quest": "q2", "name": "Bad Rep Evidence", "part": ids[1], "text": "Obtain the folder", "have": 0, "after": 1, "target": 1}]})
    page.wait_for_selector(".toast.warn")
    assert page.locator(".toast.warn .toast-act").all_inner_texts() == ["Checking", "Bad Rep Evidence"]
    page.locator(".toast.warn .toast-act", has_text="Bad Rep").click()
    page.wait_for_timeout(300)
    assert done(webapp, "Bad Rep Evidence") == 1 and done(webapp, "Checking") == 0


def test_raid_clock(webapp, window, game):
    page, open_page = window
    assert not page.locator(".raid-clock").is_visible()
    game.load(back=65)
    page.wait_for_function("() => document.querySelector('.raid-clock').textContent.startsWith('Customs: 38:')")
    small = open_page("?popout=1#/maps/customs")
    small.wait_for_function("() => document.querySelector('.raid-clock')?.textContent.startsWith('Customs: 38:')")
    webapp.link.raid["started"] -= 32 * 60
    webapp.publish("state", webapp.state())
    page.wait_for_selector(".raid-clock.warn >> text=Customs: 6:")
    webapp.link.raid["scav"] = True  # no telling how much is left
    webapp.publish("state", webapp.state())
    page.wait_for_selector(".raid-clock >> text=in for 33:")
    game.end()
    page.wait_for_timeout(1200)
    assert not page.locator(".raid-clock").is_visible() and not small.locator(".raid-clock").is_visible()


def test_the_raid_map_without_pinned_quests(webapp, window, game):
    page, _ = window
    game.take("Checking", "Operation Aquarius - Part 1")
    go(page, "raid", ".note")
    assert "the 2 quests you've taken in game" in page.locator(".note").first.inner_text()
    game.load()
    page.wait_for_selector(".raid-note")
    shown = lambda: sorted(t.strip() for t in page.locator(".quest-row .marker-note").all_inner_texts())  # noqa: E731
    assert shown() == ["Checking", "Operation Aquarius - Part 1"] and "Nothing's pinned" in page.locator(".raid-note").inner_text()
    webapp.progress_change({"op": "pin", "ids": [Game.quest("Checking")["id"]], "pinned": True})
    page.wait_for_function("() => document.querySelectorAll('.quest-row').length === 1")
    assert shown() == ["Checking"] and "raid plan's quests only" in page.locator(".raid-note").inner_text()


def test_the_new_settings(webapp, window):
    page, _ = window
    webapp.app.save = lambda: None
    go(page, "settings", ".setting")
    rows = lambda: page.locator(".setting-title").all_inner_texts()  # noqa: E731
    page.wait_for_selector("text=After a raid, ask what you finished")
    assert "Tick quest parts from your screenshots" not in rows()  # only once screenshots are read
    setting = lambda name: page.locator(".setting", has=page.locator(".setting-title", has_text=name))  # noqa: E731
    setting("Show where you are from your screenshots").locator(".track").click()
    page.wait_for_selector("text=Tick quest parts from your screenshots")
    for name, field in (("Tick quest parts", "spot_ticks"), ("After a raid", "recap"), ("raid is about to start", "sound_raid"), ("Scav is ready", "sound_scav")):
        assert getattr(webapp.app.config.logs, field) is True
        setting(name).locator(".track").click()
        page.wait_for_timeout(200)
        assert getattr(webapp.app.config.logs, field) is False, name
