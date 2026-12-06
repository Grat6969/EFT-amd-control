"""Price check for the item under the mouse cursor.

Runs only when you press the hotkey, or with hover price check on when the
mouse rests on something in Tarkov (see hover.py): a screenshot of the area
around the cursor, read with OCR; reader.py works out which item it names.
If the game's name tooltip hasn't shown yet when you press the hotkey, the
scanner waits a moment for it, the way hover price check does: it takes
small snapshots of that area to spot the tooltip appearing (see tooltip.py)
and reads it.
"""

from __future__ import annotations

import itertools
import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Tuple

from .matching import FULL_NAME_SCORE, MIN_SCORE, ItemMatcher, Match, candidate_lines
from .ocr import create_ocr, order_by_distance
from .prices import PriceDB
from .profiles import ScanConfig
from .reader import Decision, Reader, canon, segments
from .screen import ScreenSampler, to_bmp
from .tooltip import SCREEN_CHANGED, Area, Box, blank_boxes, find_box, find_tooltips, keep_only, overlaps

log = logging.getLogger(__name__)

Mask = Tuple[int, int, int, int]  # left, top, width, height on screen
TOOLTIP_MARGIN = 6  # pixels (at 1080p) read around the tooltip box
TOOLTIP_SCALE = 3   # enlarge the tooltip this much before OCR: its text is small
LABEL_SCALE = 3     # ... and the item's corner label
LABEL_AREA = (70, 210, 340, 6)  # where the item's own label can be: left of, above, right of, below the mouse (1080p)
WAIT_FOR_TOOLTIP = 1.2  # seconds Ctrl+Alt+P waits for the name tooltip when it isn't up yet
WAIT_STEP = 0.08
SURE = 0.92         # a tooltip read this good, with no close rival, needs no label to back it up
# Tooltips the game shows for a mark on the item, not its name: on the
# found-in-raid tick in the item's bottom right corner.
STATUS_TOOLTIPS = ("item found in raid",)
STATUS_HINT = "That's the found-in-raid mark's tooltip, not the item's name: point at the item's picture and try again."
CUT_LABEL_GAP = 8   # a label ending this close (1080p pixels) to the tooltip's left edge was cut off by it
_saves = itertools.count()


@dataclass
class ScanResult:
    match: Optional[Match]
    lines: List[str] = field(default_factory=list)
    cursor: tuple = (0, 0)
    error: Optional[str] = None
    debug_file: Optional[Path] = None
    why: str = ""   # how the reader decided (for the debug log)
    hint: str = ""  # why there's no answer, for the player
    guess: Optional[Match] = None  # with no match: what the forgiving matcher makes of the text (see ItemScanner.guess)


def capture_rect(cursor, screen_height: int, cfg: ScanConfig):
    """Area to capture around the cursor, scaled from 1080p to this screen."""
    k = max(0.5, screen_height / 1080.0)
    cx, cy = cursor
    left = int(cfg.left * k)
    up = int(cfg.up * k)
    return cx - left, cy - up, left + int(cfg.right * k), up + int(cfg.down * k), left, up


def ocr_scale(wanted, w: int, h: int, max_dimension: int) -> int:
    """How much to enlarge the capture: as asked, but never past what the OCR
    engine accepts (Windows OCR refuses images over ~2600 pixels)."""
    fits = max(1, max_dimension // max(1, w, h))
    return max(1, min(int(wanted), fits))


class ItemScanner:
    def __init__(self, prices: PriceDB, cfg: ScanConfig, debug_dir: Optional[Path] = None) -> None:
        self.prices = prices
        self.cfg = cfg
        self.debug_dir = debug_dir
        self.screen = ScreenSampler()
        self.ocr = create_ocr()
        self._matcher: Optional[ItemMatcher] = None
        self._matcher_for = None
        self._reader: Optional[Reader] = None
        self._reader_for = None

    def matcher(self) -> ItemMatcher:
        items = self.prices.items
        if self._matcher_for is not items:
            self._matcher = ItemMatcher(items)
            self._matcher_for = items
        return self._matcher

    def reader(self) -> Reader:
        items = self.prices.items
        if self._reader_for is not items:
            self._reader = Reader(items)
            self._reader_for = items
        return self._reader

    def _k(self) -> float:
        return max(0.5, self.screen.target_rect()[3] / 1080.0)

    def scan(self, mask: Iterable[Mask] = (), quiet: bool = False, strict: bool = False,
             settle: bool = True) -> ScanResult:
        """Check the item under the cursor. ``mask``: screen boxes to leave out
        of the capture, such as our own popup. ``quiet``: log the result only
        in the debug log (hover checks). ``strict``: only answer from a full
        name, the tooltip's (hover checks that didn't see the tooltip appear).
        ``settle``: when the reader can't tell, answer with the forgiving
        matcher's best guess if it has one (never for strict checks)."""
        if not self.prices.items:
            return ScanResult(None, error="Prices not downloaded yet (check your internet connection).")
        cursor = self.screen.cursor_pos()
        screen_h = self.screen.target_rect()[3]
        x, y, w, h, cx, cy = capture_rect(cursor, screen_h, self.cfg)
        scale = ocr_scale(self.cfg.scale, w, h, getattr(self.ocr, "max_dimension", 2600))
        try:
            bgra, iw, ih = self.screen.grab(x, y, w, h, scale)
        except OSError as exc:
            return ScanResult(None, cursor=cursor, error=str(exc))
        bgra = blank_boxes(bgra, iw, ih, (x, y), mask, scale)
        k = self._k()

        # The tooltip already showing: read just that box, nothing around it.
        box = find_box(bgra, iw, ih, (x, y), scale, cursor, k)
        status = False
        if box is not None:
            inner = (box[0] + 1, box[1] + 1, box[2] - box[0] - 2, box[3] - box[1] - 2)
            tip = self.read_tooltip(box, cursor, k, mask, keep=[inner], quiet=True)
            if tip.match is not None and tip.match.full:
                tip.why = "tooltip box: " + tip.why
                if not quiet:
                    log.info("Scan: %r -> %s (%.0f%%; %s)", tip.match.text, tip.match.item.name,
                             tip.match.score * 100, tip.why)
                return tip
            status = is_status_tooltip(tip.lines)

        lines = self.ocr.read(bgra, iw, ih)
        segs = self.last_segments = segments(lines, (x, y), scale)  # (kept for the accuracy bench's diagnostics)
        decision = self.reader().decide(segs, cursor, k, need_tooltip=strict)
        texts = [l.text for l in order_by_distance(lines, cx * scale, cy * scale)]
        if not strict and not _sure(decision):
            # Not settled by the tooltip: read the item's own corner label too,
            # on its own (it can be above the area read, for a tall item).
            label = self._read_label(cursor, k, list(mask))
            if label:
                label_segs, label_texts = label
                decision = self.reader().decide(segs + label_segs, cursor, k)
                texts += [f"label: {t}" for t in label_texts]
        result = ScanResult(_match(decision), texts, cursor, why=decision.why, hint=decision.hint)
        if status and result.match is None:
            # The tooltip is the found-in-raid mark's: the item's own label is
            # all there is, and the tooltip can cover the end of it ("Meri" for Merin).
            cut = self._cut_label(segs, box, k)
            if cut:
                result.match, result.why = cut, f"found-in-raid tooltip; label {cut.text!r} cut off by it"
            else:
                result.why += "; the tooltip is the found-in-raid mark's"
                result.hint = STATUS_HINT
            return self._done(result, bgra, iw, ih, quiet, "hover" if strict else "scan")
        if result.match is None and not strict:
            result.guess = self.guess(texts, decision)
            if settle:
                _settle(result)
        return self._done(result, bgra, iw, ih, quiet, "hover" if strict else "scan")

    def guess(self, texts: List[str], decision: Decision) -> Optional[Match]:
        """With no answer from the reader: the forgiving matcher's reading of
        the lines (nearest the mouse first) as an item's full name, the way
        the price check worked before the reader was rebuilt. On a real game
        screen the reader's demands on how well the tooltip reads and where
        it sits can leave it with nothing, where a rough match of the name
        is what the player wants. Only full names that aren't also a short
        name count: those can't be a neighbour's grid label. And not when
        the reader found the text fits several items alike: a guess between
        those is a coin toss, and the popup says which they are."""
        if decision.hint.startswith("Could be") or "are labelled" in decision.hint:
            return None
        matcher = self.matcher()
        lines = candidate_lines([t for t in texts if not t.startswith("label: ")])
        found = [m for m in (matcher.match_line(t) for t in lines)
                 if m is not None and m.full and m.score >= MIN_SCORE and not matcher.ambiguous(m)]
        for m in found:
            if m.score >= FULL_NAME_SCORE:
                return m
        return max(found, key=lambda m: m.score, default=None)

    def scan_waiting(self, mask: Iterable[Mask] = (), wait: float = WAIT_FOR_TOOLTIP,
                     sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> ScanResult:
        """Ctrl+Alt+P: check now, and if the name tooltip wasn't read (it shows
        a moment after the mouse stops), watch for it to appear for up to
        ``wait`` seconds and read it. Gives up when the mouse moves."""
        mask = list(mask)
        try:
            cursor = self.screen.cursor_pos()
            area = self.area_at(cursor)
            base = prev = self.snapshot(area, mask)
        except OSError:
            return self.scan(mask)
        first = self.scan(mask, settle=False)
        if first.error or (first.match and first.match.full):
            return first
        tried: List[Box] = []
        end = clock() + wait
        while clock() < end:
            sleep(WAIT_STEP)
            now = self.screen.cursor_pos()
            if math.hypot(now[0] - cursor[0], now[1] - cursor[1]) > 4 * area.k:
                break
            try:
                cur = self.snapshot(area, mask)
            except OSError:
                break
            found = find_tooltips(base, prev, cur, area)
            prev = cur
            if found == SCREEN_CHANGED:
                break
            for f in found:
                if any(overlaps(f.box, t) for t in tried):
                    continue
                tried.append(f.box)
                result = self.read_tooltip(f.box, cursor, area.k, mask, f.keep)
                if result.match:
                    log.info("Scan: the tooltip showed after %.1fs: %s", wait - (end - clock()), result.match.item.name)
                    return result
        if _settle(first):
            log.info("Scan: best guess %r -> %s (%.0f%%)", first.match.text, first.match.item.name, first.match.score * 100)
        return first

    # -- hover price check ------------------------------------------------------

    def area_at(self, cursor: Tuple[int, int]) -> Area:
        """The area a check around ``cursor`` reads."""
        screen_h = self.screen.target_rect()[3]
        x, y, w, h, _, _ = capture_rect(cursor, screen_h, self.cfg)
        return Area(x, y, w, h, tuple(cursor), max(0.5, screen_h / 1080.0))

    def snapshot(self, area: Area, mask: Iterable[Mask] = ()) -> bytes:
        """A plain capture of ``area`` (for spotting what changes in it)."""
        bgra, w, h = self.screen.grab(area.x, area.y, area.w, area.h, 1)
        return blank_boxes(bgra, w, h, (area.x, area.y), mask)

    def read_tooltip(self, box: Box, cursor: Tuple[int, int], k: float = 1.0, mask: Iterable[Mask] = (),
                     keep: Iterable[Mask] = (), quiet: bool = True) -> ScanResult:
        """Read the item name from the tooltip at ``box`` (left, top, right,
        bottom on screen). ``keep``: if given, only these parts of the screen
        are read (the parts that changed when it appeared). Unless the name
        reads clearly, the item's own corner label is read too, to settle it."""
        if not self.prices.items:
            return ScanResult(None, error="Prices not downloaded yet (check your internet connection).")
        m = int(TOOLTIP_MARGIN * max(1.0, k))
        x, y = box[0] - m, box[1] - m
        w, h = box[2] - box[0] + 2 * m, box[3] - box[1] + 2 * m
        scale = ocr_scale(TOOLTIP_SCALE, w, h, getattr(self.ocr, "max_dimension", 2600))
        mask = list(mask)
        try:
            bgra, iw, ih = self.screen.grab(x, y, w, h, scale)
        except OSError as exc:
            return ScanResult(None, cursor=cursor, error=str(exc))
        keep = list(keep)
        if keep:
            bgra = keep_only(bgra, iw, ih, (x, y), keep, scale)
        bgra = blank_boxes(bgra, iw, ih, (x, y), mask, scale)
        lines = sorted(self.ocr.read(bgra, iw, ih), key=lambda l: (l.y, l.x))
        segs = segments(lines, (x, y), scale)
        reader = self.reader()
        decision = reader.decide(segs, cursor, k, tooltip_box=box)
        texts = [l.text for l in lines]
        if not _sure(decision):
            label = self._read_label(cursor, k, mask + [(box[0], box[1], box[2] - box[0], box[3] - box[1])])
            if label:
                label_segs, label_texts = label
                decision = reader.decide(segs + label_segs, cursor, k, tooltip_box=box)
                texts += [f"label: {t}" for t in label_texts]
        result = ScanResult(_match(decision), texts, cursor, why=decision.why, hint=decision.hint)
        return self._done(result, bgra, iw, ih, quiet, "tooltip")

    def _cut_label(self, segs, box: Box, k: float) -> Optional[Match]:
        """The item's own label where the tooltip covers its end: text that
        stops right at the tooltip's left edge, level with it, read as the
        start of a short name. Only when just one item's short name starts
        that way."""
        index = self.reader().index
        for seg in segs:
            q = canon(seg.text)
            mid = (seg.box[1] + seg.box[3]) / 2
            if len(q) < 3 or not box[1] - 4 * k <= mid <= box[3] or abs(box[0] - seg.box[2]) > CUT_LABEL_GAP * k:
                continue
            found = {item.id: item for key, items in index.short.items()
                     if len(key) > len(q) and key.startswith(q) for item in items}
            if len(found) == 1:
                return Match(next(iter(found.values())), 0.85, seg.text)
        return None

    def _read_label(self, cursor, k: float, mask: List[Mask]):
        """OCR of where the item's own corner label can be (above and right of
        the mouse): (segments, texts), or None."""
        left, up, right, down = (int(v * k) for v in LABEL_AREA)
        x, y, w, h = cursor[0] - left, cursor[1] - up, left + right, up + down
        scale = ocr_scale(LABEL_SCALE, w, h, getattr(self.ocr, "max_dimension", 2600))
        try:
            bgra, iw, ih = self.screen.grab(x, y, w, h, scale)
        except OSError:
            return None
        bgra = blank_boxes(bgra, iw, ih, (x, y), mask, scale)
        lines = self.ocr.read(bgra, iw, ih)
        return segments(lines, (x, y), scale), [l.text for l in lines]

    # -- results ------------------------------------------------------------------

    def _done(self, result: ScanResult, bgra: bytes, w: int, h: int, quiet: bool, kind: str) -> ScanResult:
        match = result.match
        if self.cfg.debug and self.debug_dir:
            result.debug_file = self._save_debug(bgra, w, h, result, kind)
        say = log.debug if quiet else log.info
        if match:
            say("%s: %r -> %s (%.0f%%; %s)", kind.title(), match.text, match.item.name, match.score * 100, result.why)
        else:
            say("%s: no item matched (%s). OCR read: %s", kind.title(), result.why, result.lines)
        return result

    def _save_debug(self, bgra: bytes, w: int, h: int, result: ScanResult, kind: str = "scan") -> Path:
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        # Hover checks can save several a second: number them.
        stem = self.debug_dir / f"{kind}_{time.strftime('%Y%m%d_%H%M%S')}_{next(_saves) % 1000:03d}"
        stem.with_suffix(".bmp").write_bytes(to_bmp(bgra, w, h))
        found = f"{result.match.item.name} ({result.match.score:.0%})" if result.match else "no match"
        stem.with_suffix(".txt").write_text("\n".join(result.lines) + f"\n\n-> {found}\n{result.why}\n", encoding="utf-8")
        return stem.with_suffix(".bmp")


def is_status_tooltip(lines: List[str]) -> bool:
    """Did the tooltip read say something like "Item found in raid"?"""
    from .reader import similarity
    read = [canon(t) for t in lines if not t.startswith("label: ")]
    return any(similarity(r, canon(s)) >= 0.8 for r in read for s in STATUS_TOOLTIPS)


def _match(d: Decision) -> Optional[Match]:
    if d.item is None:
        return None
    return Match(d.item, d.score, d.text, d.full)


def _settle(result: ScanResult) -> bool:
    """With no match, take the forgiving matcher's guess as the answer."""
    if result.match is not None or result.guess is None:
        return False
    result.match, result.guess = result.guess, None
    result.match.guess = True
    result.why += "; best guess from the forgiving matcher"
    return True


def _sure(d: Decision) -> bool:
    """A clear tooltip read with no close rival: no need to read the label too."""
    if d.item is None or not d.full or d.score < SURE:
        return False
    return not d.alternatives or d.score - d.alternatives[0][1] >= 0.08
