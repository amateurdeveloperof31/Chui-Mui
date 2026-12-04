"""A card in the conversation for one action Chui-Mui takes on your computer.

It appears when the action starts (or is waiting for your answer), shows the
real action, and changes state in place: a soft pulse while it waits or
works, then a settled colour and icon for done, failed, said no or stopped.
Its height never changes, so nothing below it jumps when its state does.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.components.icons import paint_icon
from ui.shell.motion import animations_enabled
from ui.styles import tokens

CARD_HEIGHT = 66
MIN_WIDTH = 300
MAX_WIDTH = 560
COLOR_MS = 320

# state -> (colour, icon, words)
STATES = {
    "waiting": (tokens.WARNING, "bell", "Waiting for your answer"),
    "running": (tokens.PRIMARY, "bolt", "Working…"),
    "done": (tokens.SUCCESS, "check", "Done"),
    "failed": (tokens.DANGER, "close", "Didn't work"),
    "denied": (tokens.TEXT_MUTED, "close", "You said no"),
    "stopped": (tokens.TEXT_MUTED, "close", "Stopped"),
}
ACTIVE = {"waiting", "running"}


class JobCard(QWidget):
    def __init__(self, job_id: int, summary: str) -> None:
        super().__init__()
        self.setObjectName("job_card")
        self.job_id = job_id
        self.summary = summary
        self.state = "waiting"
        self.detail = ""
        self._color = QColor(STATES["waiting"][0])
        self._phase = 0.0
        self._anim: QVariantAnimation | None = None
        self.setFixedHeight(CARD_HEIGHT)
        self.setMinimumWidth(MIN_WIDTH)
        self.setMaximumWidth(MAX_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(summary)

        self._pulse = QTimer(self)
        self._pulse.setInterval(33)
        self._pulse.timeout.connect(self._tick)

    # ------------------------------------------------------------ state

    def set_state(self, state: str, detail: str = "") -> None:
        if state not in STATES:
            state = "failed"
        self.state = state
        self.detail = detail
        target = QColor(STATES[state][0])
        self.setToolTip(self.summary + ("\n" + detail if detail else ""))

        if self._anim is not None:
            self._anim.stop()
        if animations_enabled() and self.isVisible():
            self._anim = QVariantAnimation(self)
            self._anim.setStartValue(QColor(self._color))
            self._anim.setEndValue(target)
            self._anim.setDuration(COLOR_MS)
            self._anim.valueChanged.connect(self._set_color)
            self._anim.start()
        else:
            self._color = target
        if state in ACTIVE and animations_enabled():
            if not self._pulse.isActive():
                self._pulse.start()
        else:
            self._pulse.stop()
        self.update()

    def _set_color(self, value) -> None:
        self._color = QColor(value)
        self.update()

    def _tick(self) -> None:
        self._phase = (time.monotonic() * 1.4) % 1.0
        self.update()

    def status_text(self) -> str:
        words = STATES[self.state][2]
        if self.state in ("done", "failed") and self.detail:
            return f"{words} · {self.detail}"
        return words

    def settle(self) -> None:
        if self._anim is not None:
            self._anim.stop()
        self._color = QColor(STATES[self.state][0])
        self._pulse.stop()
        self.update()

    # ------------------------------------------------------------ painting

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        fill = QColor(tokens.SURFACE_BUBBLE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 16, 16)
        edge = QColor(self._color)
        edge.setAlpha(70)
        painter.setPen(QPen(edge, 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 16, 16)

        # status disc with the icon; a ring that breathes while it is active
        disc = QRectF(rect.left() + 14, rect.center().y() - 15, 30, 30)
        soft = QColor(self._color)
        soft.setAlpha(36)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(soft)
        painter.drawEllipse(disc)
        if self.state in ACTIVE and self._pulse.isActive():
            grow = 1.0 + 0.45 * self._phase
            ring = QColor(self._color)
            ring.setAlphaF(max(0.0, 0.5 * (1.0 - self._phase)))
            painter.setPen(QPen(ring, 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            c = disc.center()
            r = disc.width() / 2 * grow
            painter.drawEllipse(c, r, r)
        paint_icon(painter, STATES[self.state][1], disc.adjusted(7, 7, -7, -7), self._color, 2.0)

        text_left = int(disc.right()) + 12
        text_width = max(10, int(rect.right()) - text_left - 14)
        title_font = self.font()
        title_font.setPixelSize(14)
        title_font.setWeight(title_font.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(tokens.TEXT))
        title = QFontMetrics(title_font).elidedText(self.summary, Qt.TextElideMode.ElideMiddle, text_width)
        painter.drawText(QRectF(text_left, rect.top() + 11, text_width, 20), Qt.AlignmentFlag.AlignVCenter, title)

        small = self.font()
        small.setPixelSize(12)
        painter.setFont(small)
        painter.setPen(QColor(self._color).darker(112) if self.state in ("done", "failed", "running") else QColor(tokens.TEXT_MUTED))
        status = QFontMetrics(small).elidedText(self.status_text(), Qt.TextElideMode.ElideRight, text_width)
        painter.drawText(QRectF(text_left, rect.top() + 34, text_width, 18), Qt.AlignmentFlag.AlignVCenter, status)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._pulse.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        if self.state in ACTIVE and animations_enabled():
            self._pulse.start()
        super().showEvent(event)
