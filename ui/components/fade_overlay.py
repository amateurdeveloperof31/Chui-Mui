from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

from ui.styles import tokens


class FadeOverlay(QWidget):
    """A soft vertical fade from the surface colour to transparent.

    Placed over the edge of a scrolling area so content can run all the
    way to the window edge yet still reads cleanly where a floating bar
    sits on top of it, or hints that more is hidden below.
    """

    def __init__(self, parent: QWidget, *, direction: str = "up", color: str = tokens.SURFACE) -> None:
        super().__init__(parent)
        self._direction = direction  # "up": solid at the bottom; "down": solid at the top
        self._color = QColor(color)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        solid = QColor(self._color)
        clear = QColor(self._color)
        clear.setAlpha(0)

        if self._direction == "up":
            gradient = QLinearGradient(QPointF(0, 0), QPointF(0, self.height()))
        else:
            gradient = QLinearGradient(QPointF(0, self.height()), QPointF(0, 0))

        gradient.setColorAt(0.0, clear)
        gradient.setColorAt(0.55, QColor(solid.red(), solid.green(), solid.blue(), 215))
        gradient.setColorAt(1.0, solid)
        painter.fillRect(self.rect(), gradient)
        painter.end()
