"""A column of rows that slide open when added and slide shut when removed.

Nothing in it snaps: a new row grows from nothing while it fades in (and a
list loaded all at once ripples in, one row after another); a removed row
fades and folds away, and the rows below glide up to close the gap.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QParallelAnimationGroup, QPropertyAnimation, QTimer
from PySide6.QtWidgets import QGraphicsOpacityEffect, QVBoxLayout, QWidget

NO_LIMIT = 16_777_215
OPEN_MS = 300
CLOSE_MS = 240
STAGGER_MS = 55


class _Slot(QWidget):
    """Holds one row; its height is what animates."""

    def __init__(self, key: str, row: QWidget) -> None:
        super().__init__()
        self.key = key
        self.row = row
        self.group: QParallelAnimationGroup | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(row)

    def natural_height(self) -> int:
        return max(self.layout().sizeHint().height(), self.row.sizeHint().height(), 1)

    def animate(self, *, opening: bool, finished) -> None:
        if self.group is not None:
            self.group.stop()
        effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(effect)

        full = self.natural_height()
        start_h, end_h = (0, full) if opening else (self.height() or full, 0)
        start_o, end_o = (0.0, 1.0) if opening else (1.0, 0.0)
        self.setMaximumHeight(start_h)
        effect.setOpacity(start_o)

        grow = QPropertyAnimation(self, b"maximumHeight", self)
        grow.setStartValue(start_h)
        grow.setEndValue(end_h)
        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setStartValue(start_o)
        fade.setEndValue(end_o)
        for animation in (grow, fade):
            animation.setDuration(OPEN_MS if opening else CLOSE_MS)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic if opening else QEasingCurve.Type.InOutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(grow)
        group.addAnimation(fade)
        group.finished.connect(lambda: self._done(opening, finished))
        self.group = group
        group.start()

    def _done(self, opening: bool, finished) -> None:
        self.group = None
        if opening:
            self.setGraphicsEffect(None)
            self.setMaximumHeight(NO_LIMIT)
        finished(self)

    def settle(self) -> None:
        """Jump to the end of any running animation (used by tests and teardown)."""
        if self.group is not None:
            self.group.stop()
            self.group = None
            self.setGraphicsEffect(None)
            self.setMaximumHeight(NO_LIMIT)


class AnimatedRows(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._slots: dict[str, _Slot] = {}

    def keys(self) -> list[str]:
        return list(self._slots)

    def count(self) -> int:
        return len(self._slots)

    def add_row(self, key: str, row: QWidget, *, animate: bool = True, delay_ms: int = 0) -> None:
        if key in self._slots:
            return
        slot = _Slot(key, row)
        self._slots[key] = slot
        self._layout.addWidget(slot)
        if not animate:
            return
        slot.setMaximumHeight(0)  # hidden until its turn, so nothing flashes at full size
        start = lambda s=slot: s.animate(opening=True, finished=lambda _s: None) if self._slots.get(s.key) is s else None
        if delay_ms > 0:
            QTimer.singleShot(delay_ms, start)
        else:
            start()

    def remove_row(self, key: str, *, animate: bool = True) -> None:
        slot = self._slots.pop(key, None)
        if slot is None:
            return
        if not animate:
            self._dispose(slot)
            return
        slot.animate(opening=False, finished=self._dispose)

    def _dispose(self, slot: _Slot) -> None:
        self._layout.removeWidget(slot)
        slot.hide()
        slot.setParent(None)
        slot.deleteLater()

    def set_rows(self, rows: list[tuple[str, QWidget]], *, animate: bool = True) -> None:
        """Make the column match ``rows``: new ones slide in, missing ones fold away."""
        wanted = {key for key, _ in rows}
        for key in [k for k in self._slots if k not in wanted]:
            self.remove_row(key, animate=animate)
        fresh = 0
        for key, widget in rows:
            if key in self._slots:
                widget.deleteLater()
                continue
            self.add_row(key, widget, animate=animate, delay_ms=fresh * STAGGER_MS if animate else 0)
            fresh += 1

    def settle(self) -> None:
        for slot in list(self._slots.values()):
            slot.settle()
