"""Global hotkeys (work while the game is focused).

Ctrl+Alt+1..9  switch to profile 1..9 (in the order they appear in the config)
Ctrl+Alt+0     turn the overlay off/on (back to desktop settings)
Ctrl+Alt+A     turn auto-adjust for dark areas off/on
Ctrl+Alt+P     price-check the item under the mouse
Ctrl+Alt+H     turn hover price check off/on
Ctrl+Alt+L     save a screenshot of your loadout (gear screen)
Ctrl+Alt+K     open your tarkov.dev page, so RaidReady can log the kit you're bringing
"""

from __future__ import annotations

import ctypes
import logging
import threading
from typing import Callable, List, Optional

log = logging.getLogger(__name__)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
AUTO_HOTKEY_ID = 20
SCAN_HOTKEY_ID = 21
HOVER_HOTKEY_ID = 22
LOADOUT_HOTKEY_ID = 23
PROFILE_HOTKEY_ID = 24


class Hotkeys:
    def __init__(
        self,
        on_profile: Callable[[int], None],
        on_toggle: Callable[[], None],
        on_toggle_auto: Callable[[], None],
        on_scan: Callable[[], None],
        on_toggle_hover: Optional[Callable[[], None]] = None,
        on_loadout: Optional[Callable[[], None]] = None,
        on_profile_page: Optional[Callable[[], None]] = None,
    ) -> None:
        self.on_profile = on_profile
        self.on_toggle = on_toggle
        self.on_toggle_auto = on_toggle_auto
        self.on_scan = on_scan
        self.on_toggle_hover = on_toggle_hover
        self.on_loadout = on_loadout
        self.on_profile_page = on_profile_page
        self._thread: Optional[threading.Thread] = None
        self._thread_id = 0
        self.failed: List[str] = []  # hotkeys another program already uses

    def _run(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        mods = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
        registered = []
        for digit in range(10):
            vk = 0x30 + digit  # '0'..'9'
            if user32.RegisterHotKey(None, digit + 1, mods, vk):
                registered.append(digit + 1)
            else:
                self.failed.append(f"Ctrl+Alt+{digit}")
        keys = [(AUTO_HOTKEY_ID, "A"), (SCAN_HOTKEY_ID, "P")]
        if self.on_toggle_hover:
            keys.append((HOVER_HOTKEY_ID, "H"))
        if self.on_loadout:
            keys.append((LOADOUT_HOTKEY_ID, "L"))
        if self.on_profile_page:
            keys.append((PROFILE_HOTKEY_ID, "K"))
        for hid, key in keys:
            if user32.RegisterHotKey(None, hid, mods, ord(key)):
                registered.append(hid)
            else:
                self.failed.append(f"Ctrl+Alt+{key}")
        if self.failed:
            log.warning("Already used by another program: %s", ", ".join(self.failed))

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message != WM_HOTKEY:
                    continue
                digit = msg.wParam - 1
                try:
                    if msg.wParam == AUTO_HOTKEY_ID:
                        self.on_toggle_auto()
                    elif msg.wParam == SCAN_HOTKEY_ID:
                        self.on_scan()
                    elif msg.wParam == HOVER_HOTKEY_ID:
                        self.on_toggle_hover()
                    elif msg.wParam == LOADOUT_HOTKEY_ID:
                        self.on_loadout()
                    elif msg.wParam == PROFILE_HOTKEY_ID:
                        self.on_profile_page()
                    elif digit == 0:
                        self.on_toggle()
                    else:
                        self.on_profile(digit - 1)
                except Exception:
                    log.exception("hotkey handler failed")
        finally:
            for hid in registered:
                user32.UnregisterHotKey(None, hid)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="Hotkeys", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread and self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(timeout=2)
        self._thread = None
