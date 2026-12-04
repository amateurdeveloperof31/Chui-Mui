from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class Navigator(QObject):
    """Routes the app between module pages.

    Any widget can ask to go somewhere without knowing about the main
    window: ``navigator.go("chat", chat_id=3)``. The shell listens to
    ``requested`` and switches pages; the target page receives the params.
    """

    requested = Signal(str, dict)
    current_changed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._current = ""

    @property
    def current(self) -> str:
        return self._current

    def go(self, module_id: str, **params) -> None:
        self.requested.emit(module_id, params)

    def mark_current(self, module_id: str) -> None:
        if module_id != self._current:
            self._current = module_id
            self.current_changed.emit(module_id)
