"""Checks the Windows-only parts of RaidReady on a real Windows machine.

    python -m tests.windows_check

Run by the "Windows tests" workflow. Each check prints PASS, FAIL or SKIP
(SKIP: the machine can't do it, e.g. a build server without a GPU). Exits 1
if anything failed. The price check is tested end to end: a fake item tooltip
is drawn on screen, the mouse is moved next to it, and the app's own scanner
captures the screen, reads it with Windows OCR and looks the item up. The
hover price check is tested the same way, with a stand-in for our own popup
drawn nearer the mouse than the tooltip, which must be left out of the read.
"""

from __future__ import annotations

import sys
import threading
import time
import traceback

CHECKS = []


class Skip(Exception):
    pass


def check(name):
    def wrap(fn):
        CHECKS.append((name, fn))
        return fn
    return wrap


def price_db():
    sys.path.insert(0, "tests")
    from test_prices import db  # the same made-up price list the unit tests use

    return db()


# Item names to read, and the id each must match (from tests/test_prices.py).
NAMES = [("LEDX Skin Transilluminator", "ledx"), ("Graphics card", "gpu"),
         ("Salewa first aid kit", "salewa"), ("Tetriz portable game console", "tetriz")]


@check("secret store (DPAPI) round trip")
def _():
    import base64

    from tarkov_display import secretstore

    stored = secretstore.protect("PVP_0123456789abcdef01")
    assert stored != "PVP_0123456789abcdef01" and secretstore.unprotect(stored) == "PVP_0123456789abcdef01"
    # A token saved by another Windows user or PC (e.g. a restored backup) can't
    # be decrypted: unprotect raises, and the app asks for the token again.
    foreign = secretstore.DPAPI + base64.b64encode(b"saved on another PC").decode()
    try:
        secretstore.unprotect(foreign)
    except OSError:
        return "foreign token refused cleanly"
    raise AssertionError("a token from another PC was 'decrypted'")


@check("game Logs folder lookup (registry, Steam)")
def _():
    from tarkov_display import gamelogs

    found = gamelogs.find_logs_folder()
    gamelogs.default_folder("")
    gamelogs.custom_folder(r"C:\Battlestate Games\Escape from Tarkov\Logs")
    return f"found: {found}"


@check("display control without an AMD card")
def _():
    from tarkov_display.controller import DisplayController
    from tarkov_display.profiles import load_config

    ctl = DisplayController.create()
    profile = next(iter(load_config().profiles.values()))
    ctl.apply(profile)
    ctl.restore()
    ctl.close()
    return f"AMD: {'yes' if ctl.color else 'no'}, gamma ramp: {'yes' if getattr(ctl, 'gamma', None) else 'no'}"


@check("loadout screenshot: JPEG from Windows' encoder")
def _():
    from tarkov_display import loadoutshot
    from tarkov_display.screen import ScreenSampler

    w, h = 640, 360
    bgra = bytes((x * 7 + y * 3) % 256 for y in range(h) for x in range(w) for _ in range(4))
    data = loadoutshot.encode_jpeg(bgra, w, h)
    assert data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9", data[:4]
    _, ext = loadoutshot.encode(bgra, w, h)
    assert ext == "jpg"
    # A real screen grab of the whole desktop, encoded the same way (what Ctrl+Alt+L does).
    s = ScreenSampler()
    x, y, sw, sh = 0, 0, s._user32.GetSystemMetrics(0), s._user32.GetSystemMetrics(1)
    grab, gw, gh = s.grab(x, y, sw, sh)
    shot, ext = loadoutshot.encode(grab, gw, gh)
    try:
        from PIL import Image
        import io

        Image.open(io.BytesIO(data)).verify()
        assert Image.open(io.BytesIO(shot)).size == (gw, gh)
    except ImportError:
        pass
    return f"{len(data)} bytes for {w}x{h}; desktop {gw}x{gh} -> {len(shot) // 1024} KB {ext}"


@check("global hotkeys register and unregister")
def _():
    from tarkov_display.hotkeys import Hotkeys

    hk = Hotkeys(lambda n: None, lambda: None, lambda: None, lambda: None, on_toggle_hover=lambda: None,
                 on_loadout=lambda: None)
    hk.start()
    time.sleep(1.0)
    hk.stop()
    return f"taken by other programs: {hk.failed or 'none'}"


@check("price popup window")
def _():
    from tarkov_display.popup import ACCENT, GOOD, create_host, make_dpi_aware

    make_dpi_aware()
    host = create_host()
    if host is None:
        raise Skip("no display for Tk on this machine")
    stop = threading.Event()
    host.show("LEDX Skin Transilluminator", "LEDX  ·  1x1", [("Flea", "1,020,000 ₽", ACCENT), ("Sell to", "Flea", GOOD)],
              [("QUEST", "Private Clinic", ACCENT)], "Ctrl+Alt+P", (400, 400), 5)
    shown = []

    def bigger():
        shown.append(host.win is not None)
        normal.append(host.rect)
        host.scale = 1.5  # Display → Price check → Size of popups in game
        host.show("LEDX Skin Transilluminator", "LEDX  ·  1x1", [("Flea", "1,020,000 ₽", ACCENT), ("Sell to", "Flea", GOOD)],
                  [("QUEST", "Private Clinic", ACCENT)], "Ctrl+Alt+P", (400, 400), 5)

    normal = []
    host.root.after(1200, bigger)
    host.root.after(2400, lambda: (shown.append(host.win is not None), normal.append(host.rect), stop.set()))
    host.run(stop)
    assert shown == [True, True], "the popup window never appeared"
    (_, _, w1, h1), (_, _, w2, h2) = normal
    assert 1.3 < w2 / w1 < 1.7 and 1.3 < h2 / h1 < 1.7, f"150% popup is {w2}x{h2}, normal is {w1}x{h1}"
    return f"{w1}x{h1}, at 150% {w2}x{h2}"


@check("note in the corner of the screen (a quest part ticked)")
def _():
    import ctypes

    from tarkov_display.popup import ACCENT, create_host, make_dpi_aware, monitor_bounds

    make_dpi_aware()
    host = create_host()
    if host is None:
        raise Skip("no display for Tk on this machine")
    stop, seen = threading.Event(), {}
    before = ctypes.windll.user32.GetForegroundWindow()
    host.show("Quest part done", "Checking", [], [("✓", "Locate and obtain the bronze pocket watch on Customs", ACCENT)], "",
              (700, 500), 5, corner=True)

    def look():
        seen.update(rect=host.rect, front=ctypes.windll.user32.GetForegroundWindow(), visible=host.win is not None and host.win.winfo_viewable())
        stop.set()

    host.root.after(1500, look)
    host.run(stop)
    left, top, right, bottom = monitor_bounds((700, 500))
    x, y, w, h = seen["rect"]
    assert seen["visible"], "the note never appeared"
    assert x - left < (right - left) * 0.1 and y - top < (bottom - top) * 0.15, f"the note is at {x},{y}"
    assert seen["front"] == before, "the note took the focus from the window in front"
    return f"{w}x{h} at {x},{y} on {right - left}x{bottom - top}"


@check("sounds (raid starting, Scav ready)")
def _():
    from tarkov_display import sounds

    try:
        for name in sounds.SOUNDS:
            sounds.play_now(name)
    except RuntimeError as exc:  # a build server without a sound card
        import winsound

        winsound.PlaySound(None, 0)
        raise Skip(f"{exc}")
    return ", ".join(sounds.SOUNDS)


def render(text: str, size: int = 13):
    """``text`` in a Tarkov-like tooltip (light text on dark grey), as BGRA."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise Skip("Pillow isn't installed")
    font = None
    for name in ("bahnschrift.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, size)
            break
        except OSError:
            pass
    font = font or ImageFont.load_default()
    img = Image.new("RGB", (int(size * len(text) * 0.75) + 40, size * 3), (26, 26, 26))
    ImageDraw.Draw(img).text((20, size), text, fill=(220, 220, 210), font=font)
    img = img.resize((img.width * 2, img.height * 2))  # the scanner enlarges captures 2x
    return img.convert("RGBA").tobytes("raw", "BGRA"), img.width, img.height


@check("Windows OCR reads item names")
def _():
    from tarkov_display.matching import ItemMatcher, candidate_lines
    from tarkov_display.ocr import OcrUnavailable, WindowsOcr

    try:
        ocr = WindowsOcr()
    except OcrUnavailable as exc:
        raise Skip(str(exc))
    matcher = ItemMatcher(price_db().items)
    misses = []
    for name, want in NAMES:
        bgra, w, h = render(name)
        texts = [line.text for line in ocr.read(bgra, w, h)]
        match = matcher.match_lines(candidate_lines(texts))
        if not match or match.item.id != want:
            misses.append(f"{name!r} read as {texts} -> {match.item.id if match else None}")
    assert not misses, "; ".join(misses)
    return f"{len(NAMES)}/{len(NAMES)} read and matched"


# Key labels in a key tool (short names as the game prints them), and a few
# keys whose labels aren't on screen, so a wrong match has somewhere to go.
KEY_LABELS = ["314", "206", "KIBA", "GS", "Factory", "RB-BK", "ZB-014", "RB-VO", "Red", "MO 3", "208"]
OTHER_KEYS = ["203", "RB-PSP2", "Blue", "KPP"]


@check("Windows OCR reads key labels off a key tool screenshot (Keys page)")
def _():
    from types import SimpleNamespace

    from tarkov_display.keyrooms import KeyMatcher, gray_to_bgra
    from tarkov_display.ocr import OcrUnavailable, WindowsOcr

    try:
        ocr = WindowsOcr()
        from PIL import Image, ImageDraw, ImageFont
    except (OcrUnavailable, ImportError) as exc:
        raise Skip(str(exc))
    keys = [SimpleNamespace(id=l, name=f"Key {l}", short_name=l, is_preset=False) for l in KEY_LABELS + OTHER_KEYS]
    font = None
    for name in ("bahnschrift.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, 11)
            break
        except OSError:
            pass
    font = font or ImageFont.load_default()
    img = Image.new("RGB", (1920, 1080), (16, 17, 17))
    d = ImageDraw.Draw(img)
    x0, y0, cell = 820, 420, 64
    for i, lab in enumerate(KEY_LABELS):
        x, y = x0 + (i % 4) * cell, y0 + (i // 4) * cell
        d.rectangle((x, y, x + cell - 1, y + cell - 1), fill=(34, 36, 37), outline=(48, 50, 50))
        d.rectangle((x + 14, y + 22, x + 50, y + 40), fill=(150, 140, 90))  # the key's picture
        d.text((x + cell - 4 - d.textlength(lab, font=font), y + 2), lab, fill=(225, 225, 218), font=font)
    # As the Keys page sends it: pieces the reader takes, enlarged 2x, grey.
    scale = 2
    size = ocr.max_dimension // scale
    matcher = KeyMatcher(keys)
    found = []
    for top in range(0, img.height, size - 80):
        for left in range(0, img.width, size - 80):
            piece = img.crop((left, top, min(img.width, left + size), min(img.height, top + size)))
            piece = piece.resize((piece.width * scale, piece.height * scale), Image.LANCZOS).convert("L")
            lines = ocr.read(gray_to_bgra(piece.tobytes()), piece.width, piece.height)
            for hit in matcher.match(lines, (left, top), scale):
                if not any(f["id"] == hit["id"] and abs(f["x"] - hit["x"]) < 30 and abs(f["y"] - hit["y"]) < 20 for f in found):
                    found.append(hit)
            if left + size >= img.width:
                break
        if top + size >= img.height:
            break
    got = {f["id"] for f in found}
    wrong = sorted(got - set(KEY_LABELS))
    reads = [f["read"] for f in found]
    assert not wrong, f"wrong keys: {wrong} (read {reads})"
    assert len(got) >= 0.75 * len(KEY_LABELS), f"only {sorted(got)} of {KEY_LABELS} (read {reads})"
    return f"{len(got)}/{len(KEY_LABELS)} key labels read, none wrong; missed {sorted(set(KEY_LABELS) - got)}"


@check("price check end to end: screen capture, OCR, match")
def _():
    import ctypes
    import tkinter as tk

    from tarkov_display.ocr import OcrUnavailable
    from tarkov_display.popup import make_dpi_aware
    from tarkov_display.profiles import ScanConfig
    from tarkov_display.scanner import ItemScanner

    make_dpi_aware()
    try:
        scanner = ItemScanner(price_db(), ScanConfig())
    except OcrUnavailable as exc:
        raise Skip(str(exc))
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise Skip(f"no display: {exc}")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg="#1a1a1a")
    label = tk.Label(root, text="Graphics card", fg="#dcdcd2", bg="#1a1a1a", font=("Bahnschrift", 13))
    label.pack(padx=12, pady=6)
    root.geometry("+420+400")
    results = {}

    def scan():
        root.update()
        ctypes.windll.user32.SetCursorPos(400, 410)  # just left of the tooltip, as in game
        time.sleep(0.3)
        try:
            bgra, w, h = scanner.screen.grab(380, 380, 300, 60)
            results["blank"] = len(set(bgra[i:i + 3] for i in range(0, len(bgra), 4 * 97))) <= 1
            results["scan"] = scanner.scan()
        except Exception:
            results["error"] = traceback.format_exc()
        root.quit()

    root.after(800, scan)
    root.mainloop()
    root.destroy()
    if "error" in results:
        raise AssertionError(results["error"])
    if results.get("blank"):
        raise Skip("screen capture returns a blank image on this machine")
    result = results["scan"]
    assert result.match and result.match.item.id == "gpu", f"read {result.lines}, matched {result.match}"
    return f"read {result.lines} -> {result.match.item.name}"


@check("mouse pointer and game focus (hover price check)")
def _():
    from tarkov_display.hover import GameFocus, win_pointer

    pointer = win_pointer()()
    focused = GameFocus(lambda: ["EscapeFromTarkov.exe"])()
    assert focused is False, "Tarkov isn't running here, but it was reported as focused"
    return f"pointer: {pointer or 'hidden or outside the focused window'}"


@check("hover price check end to end: a late tooltip among same-name grid labels, our popup left out")
def _():
    import ctypes
    import tkinter as tk

    from tarkov_display.hover import HoverWatcher, ScannerEyes
    from tarkov_display.matching import FULL_NAME_SCORE
    from tarkov_display.ocr import OcrUnavailable
    from tarkov_display.popup import make_dpi_aware
    from tarkov_display.prices import Item, PriceDB
    from tarkov_display.profiles import ScanConfig
    from tarkov_display.scanner import ItemScanner

    make_dpi_aware()
    db = PriceDB()  # items whose short name is also a full name, like Toolset, are the tricky ones
    db.set_items([Item("gpu", "Graphics card", "GPU"), Item("toolset", "Toolset", "Toolset"),
                  Item("bolts", "Bolts", "Bolts"), Item("pliers", "Pliers", "Pliers"),
                  Item("ledx", "LEDX Skin Transilluminator", "LEDX")])
    try:
        scanner = ItemScanner(db, ScanConfig())
    except OcrUnavailable as exc:
        raise Skip(str(exc))
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise Skip(f"no display: {exc}")

    def window(text, where, size=13, win=None):
        win = win or tk.Toplevel(root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#1a1a1a")
        tk.Label(win, text=text, fg="#dcdcd2", bg="#1a1a1a", font=("Bahnschrift", size)).pack(padx=10, pady=4)
        win.geometry(where)
        return win

    root.overrideredirect(True)  # the stash: a still background with grid labels (short names)
    root.attributes("-topmost", True)
    root.configure(bg="#2b2b2b")
    root.geometry("560x170+250+330")
    for text, x, y in (("GPU", 180, 22), ("Toolset", 100, 88), ("Bolts", 270, 22), ("Pliers", 350, 22)):
        tk.Label(root, text=text, fg="#cfcfcf", bg="#2b2b2b", font=("Bahnschrift", 10)).place(x=x, y=y)
    popup = window("LEDX Skin Transilluminator", "+330+372")  # stands in for our own popup, nearer the mouse
    tooltip = window("Graphics card", "+415+425")              # the game's tooltip: shows 0.6 s after the mouse stops
    tooltip.withdraw()
    out = {"shown": [], "leaves": 0}

    def run():
        root.update()
        mask = (popup.winfo_rootx() - 4, popup.winfo_rooty() - 4, popup.winfo_width() + 8, popup.winfo_height() + 8)
        cfg = ScanConfig(hover=True, hover_delay=0.3)
        watcher = HoverWatcher(lambda: cfg, lambda: True, lambda: (*scanner.screen.cursor_pos(), 1.0),
                               ScannerEyes(lambda fn: fn(scanner)), out["shown"].append,
                               lambda: out.__setitem__("leaves", out["leaves"] + 1), popup_rect=lambda: mask)
        try:
            ctypes.windll.user32.SetCursorPos(400, 410)
            started, appeared = time.monotonic(), None
            while time.monotonic() - started < 4 and not out["shown"]:
                if appeared is None and time.monotonic() - started >= 0.6:
                    old = scanner.scan(mask=[mask])  # what's readable before the tooltip
                    out["before"] = old.lines
                    tooltip.deiconify()
                    root.update()
                    appeared = time.monotonic()
                watcher.step()
                time.sleep(0.08)
            out["after_tooltip"] = bool(out["shown"]) and appeared is not None
            # What v1.7.0 did: the nearest full name won, grid labels included.
            m = scanner.matcher()
            first = next((x for x in (m.match_line(t) for t in out.get("before", []))
                          if x and x.full and x.score >= FULL_NAME_SCORE), None)
            out["old"] = first.item.id if first else None
            ctypes.windll.user32.SetCursorPos(400, 560)  # move on
            for _ in range(3):
                watcher.step()
                time.sleep(0.08)
            out["status"] = watcher.status
        except Exception:
            out["error"] = traceback.format_exc()
        root.quit()

    root.after(800, run)
    root.mainloop()
    root.destroy()
    if "error" in out:
        raise AssertionError(out["error"])
    shown = [r.match.item.id for r in out["shown"]]
    if not shown and not out.get("before"):
        raise Skip("nothing read: screen capture may return a blank image on this machine")
    assert shown == ["gpu"], f"hover showed {shown} (status: {out.get('status')}; read before the tooltip: {out.get('before')})"
    assert out["after_tooltip"], "it showed a price before the tooltip appeared"
    assert out["leaves"] == 1, "moving the mouse away didn't hide the price"
    return f"showed gpu once the tooltip appeared; v1.7.0's rule would have shown {out['old']} (read: {out['before']})"


def main() -> int:
    if sys.platform != "win32":
        print("These checks only run on Windows.")
        return 0
    results = []
    for name, fn in CHECKS:
        try:
            outcome = ("PASS", fn() or "")
        except Skip as exc:
            outcome = ("SKIP", str(exc))
        except Exception:
            outcome = ("FAIL", traceback.format_exc())
        results.append(outcome[0])
        print(f"{outcome[0]:4}  {name}  {outcome[1]}".rstrip(), flush=True)
    failed = results.count("FAIL")
    print(f"\n{len(results) - failed} of {len(results)} checks passed or skipped, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
