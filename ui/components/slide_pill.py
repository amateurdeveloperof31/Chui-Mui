"""The sidebar's selection highlight: one pill that glides between rows.

Rows no longer paint their own "active" background. The pill is a single
widget behind the rows; when the selection changes it travels from where
it is to the new row, and while it travels (or while a section slides
open or closed, or the sidebar changes width) it re-reads the target
row's live position every frame, so it can never lag behind or land in
the wrong place.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QRect, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from ui.components.nav_row import RADIUS
from ui.shell.motion import PILL_MS, animations_enabled
from ui.styles import tokens


class SlidePill(QWidget):
    def __init__(
        self,
        parent: QWidget,
        rect_provider: Callable[[QWidget], QRect | None],
        busy_provider: Callable[[], bool],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("slide_pill")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

        self._rect_for = rect_provider
        self._layout_busy = busy_provider
        self._row: QWidget | None = None
        self._from = QRect()
        self._t = 1.0

        self._animation = QVariantAnimation(self)
        self._animation.setDuration(PILL_MS)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(self._on_progress)

        # While anything is moving, follow the target row's live position.
        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._tick)

    # ---------------------------------------------------------- API

    def row(self) -> QWidget | None:
        return self._row

    def is_animating(self) -> bool:
        return self._animation.state() == QVariantAnimation.State.Running

    def set_row(self, row: QWidget | None) -> None:
        """Point the pill at a row (or nowhere). Glides if it was showing."""
        if row is self._row:
            self.track()
            return

        previous = QRect(self.geometry()) if self.isVisible() else None
        self._row = row
        self._animation.stop()

        target = self._rect_for(row) if row is not None else None
        if target is None:
            self.hide()
            self._timer.stop()
            return

        if previous is None or not animations_enabled():
            self._from = target
            self._t = 1.0
            self.setGeometry(target)
            self.show()
        else:
            self._from = previous
            self._t = 0.0
            self.show()
            self._animation.start()

        self.track()

    def track(self) -> None:
        """Start following the row (layout changes, resizes, scrolling)."""
        self.sync()
        if not self._timer.isActive():
            self._timer.start()

    def sync(self) -> None:
        if self._row is None:
            return

        live = self._rect_for(self._row)
        if live is None:
            self.hide()
            return

        t = self._t
        if t >= 1.0 or self._from.isNull():
            rect = live
        else:
            def mix(a: int, b: int) -> int:
                return round(a + (b - a) * t)

            rect = QRect(
                mix(self._from.x(), live.x()),
                mix(self._from.y(), live.y()),
                mix(self._from.width(), live.width()),
                mix(self._from.height(), live.height()),
            )

        if rect != self.geometry():
            self.setGeometry(rect)
        if not self.isVisible():
            self.show()

    # ---------------------------------------------------------- internals

    def _on_progress(self, value) -> None:
        self._t = float(value)
        self.sync()

    def _tick(self) -> None:
        self.sync()
        if not self.is_animating() and not self._layout_busy():
            self._t = 1.0
            self.sync()
            self._timer.stop()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.PRIMARY))
        painter.drawRoundedRect(self.rect(), RADIUS, RADIUS)
        painter.end()
