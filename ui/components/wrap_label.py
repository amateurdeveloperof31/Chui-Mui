from __future__ import annotations

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget


class WrapLabel(QLabel):
    """A word-wrapped label that always gets the height its text needs.

    Qt only asks a wrapped QLabel for its height-for-width in some layouts
    (not, e.g., when the parent is placed with an alignment flag, or when
    the font grows with display scaling), so wrapped text could be cut
    off. This label re-measures at its real width whenever its size, text
    or font changes, and pins its minimum height to the result.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setWordWrap(True)

        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        super().setText(text)
        self._sync_height()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_height()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._sync_height()

    def _sync_height(self) -> None:
        width = self.width()

        if width <= 0:
            return

        needed = self.heightForWidth(width)

        if needed > 0 and needed != self.minimumHeight():
            self.setMinimumHeight(needed)
