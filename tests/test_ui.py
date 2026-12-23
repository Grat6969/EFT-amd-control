"""The app's window in a real browser: the names on the map, and the search box.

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
    """Every name written on the map right now."""
    page.wait_for_timeout(100)
    return sorted(page.eval_on_selector_all(".qp-label, .pp-label, .marker-label",
                                            "els => els.filter((e) => e.getClientRects().length).map((e) => e.textContent)"))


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
    go(page, "maps/customs", ".place-pin.mine")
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
    page.wait_for_selector(".place-pin.mine")
    assert names(page) == extracts_only


def test_names_after_the_old_labels_switch(webapp, window):
    page, _ = window
    own_keys(webapp, "Factory")
    page.evaluate("localStorage.setItem('tc.map.labels', 'false')")  # how 1.18.0 saved it
    page.evaluate("localStorage.setItem('tc.map.layers', JSON.stringify({extract: false, transit: false}))")
    go(page, "maps/customs", ".place-pin.mine")
    assert names(page) == []
    assert page.locator(".place-pin.extract").count() == 0
    pick(page, "Extracts")  # not on the map: picking their names shows them
    assert "Crossroads" in names(page) and "Factory emergency exit key" not in names(page)


def test_popped_out_map_follows_the_names(webapp, window):
    page, open_page = window
    go(page, "maps/customs", ".place-pin.extract")
    popout = open_page("?popout=1#/maps/customs?image=customs")
    popout.wait_for_selector(".place-pin.extract")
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
