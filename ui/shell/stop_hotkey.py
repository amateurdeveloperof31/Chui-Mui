"""A stop key that works from any window: Ctrl+Alt+Esc (Windows).

If Chui-Mui is working on your computer and you are in another app, this
stops it before its next step. If Windows or another program already uses the
key, nothing is registered and the Stop button in the chat still works.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import QAbstractNativeEventFilter

log = logging.getLogger("chui.hotkey")

HOTKEY_ID = 0x4348      # arbitrary
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
VK_ESCAPE = 0x1B
LABEL = "Ctrl+Alt+Esc"


class StopHotkey(QAbstractNativeEventFilter):
    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self._callback = callback
        self.registered = False

    def register(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            import ctypes

            ok = bool(ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_ESCAPE))
        except Exception:  # noqa: BLE001 - the hotkey is a convenience
            log.exception("Could not register the stop key")
            return False
        self.registered = ok
        if not ok:
            log.warning("%s is already in use; the Stop button still works.", LABEL)
        return ok

    def unregister(self) -> None:
        if self.registered and sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
            except Exception:  # noqa: BLE001
                pass
        self.registered = False

    def nativeEventFilter(self, event_type, message):  # noqa: N802 - Qt API
        if self.registered and sys.platform == "win32" and bytes(event_type) == b"windows_generic_MSG":
            try:
                import ctypes
                from ctypes import wintypes

                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self._callback()
                    return True, 0
            except Exception:  # noqa: BLE001
                log.exception("Stop key handling failed")
        return False, 0
