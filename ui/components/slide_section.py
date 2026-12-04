from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Signal
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

QWIDGETSIZE_MAX = 16_777_215
SLIDE_MS = 190


class SlideSection(QWidget):
    """A section that slides open and closed by animating its height.

    The content is never squeezed: while closed the section is 0 px tall
    (content clipped away), while open it has no height limit. One
    animation object is reused for every toggle.
    """

    toggled = Signal(bool)
    finished = Signal(bool)

    def __init__(self, content: QWidget, *, expanded: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.content = content
        self._expanded = bool(expanded)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(content)

        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.setMaximumHeight(QWIDGETSIZE_MAX if self._expanded else 0)

        # Closed content is hidden, not just clipped, so it is skipped by
        # Tab and cannot be activated from the keyboard.
        content.setVisible(self._expanded)

        self._animation = QPropertyAnimation(self, b"maximumHeight", self)
        self._animation.setDuration(SLIDE_MS)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.finished.connect(self._on_finished)

    def is_expanded(self) -> bool:
        return self._expanded

    def is_animating(self) -> bool:
        return self._animation.state() == QPropertyAnimation.State.Running

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool, animate: bool = True) -> None:
        expanded = bool(expanded)
        changed = expanded != self._expanded
        self._expanded = expanded
        self._animation.stop()

        if expanded:
            self.content.show()

        target = self.content.sizeHint().height() if expanded else 0

        if animate and self.isVisible():
            start = min(self.height(), QWIDGETSIZE_MAX) if self.maximumHeight() else 0
            self._animation.setStartValue(start)
            self._animation.setEndValue(max(0, target))
            self._animation.start()
        else:
            self.setMaximumHeight(QWIDGETSIZE_MAX if expanded else 0)
            self.content.setVisible(expanded)
            self.finished.emit(expanded)

        if changed:
            self.toggled.emit(expanded)

    def _on_finished(self) -> None:
        # Open sections drop their limit so later content (new rows) fits.
        if self._expanded:
            self.setMaximumHeight(QWIDGETSIZE_MAX)
        else:
            self.content.hide()
        self.finished.emit(self._expanded)
