"""Motion for the conversation: messages that slide into place, and a thinking
bubble that looks like it is thinking.

Everything here asks ``animations_enabled()`` and falls back to an instant
change, so tests (and people who switch animation off) see settled states.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QEasingCurve, QObject, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QGraphicsEffect, QGraphicsOpacityEffect, QHBoxLayout, QWidget

from ui.shell.motion import animations_enabled
from ui.styles import tokens

SLIDE_IN_MS = 480
COLLAPSE_MS = 260
NEAR_BOTTOM_PX = 90          # "at the bottom" for deciding whether to follow
NO_LIMIT = 16777215          # QWIDGETSIZE_MAX
RISE_PX = 38                 # how far below its place a new bubble starts
START_SCALE = 0.90


class SlideEffect(QGraphicsEffect):
    """One effect that fades, scales and lifts a bubble together.

    ``progress`` 0 = just sent (low, small, transparent), 1 = in place. A value
    a little over 1 is the spring overshoot, so it settles like iOS does.
    ``anchor_right`` picks the corner it grows from: your bubbles from their
    bottom-right, replies from their bottom-left.
    """

    def __init__(self, parent=None, anchor_right: bool = False) -> None:
        super().__init__(parent)
        self._progress = 0.0
        self._anchor_right = anchor_right

    def progress(self) -> float:
        return self._progress

    def set_progress(self, value: float) -> None:
        self._progress = float(value)
        self.updateBoundingRect()
        self.update()

    def boundingRectFor(self, rect):  # noqa: N802
        return rect.adjusted(-12, -12, 12, RISE_PX + 12)

    def draw(self, painter) -> None:
        pixmap = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, None, QGraphicsEffect.PixmapPadMode.NoPad)
        if pixmap.isNull():
            return
        offset = self.sourceBoundingRect(Qt.CoordinateSystem.LogicalCoordinates).topLeft()
        p = self._progress
        scale = START_SCALE + (1.0 - START_SCALE) * p
        lift = (1.0 - p) * RISE_PX
        opacity = max(0.0, min(1.0, p * 1.6))
        w, h = pixmap.width(), pixmap.height()
        origin = QPointF(w if self._anchor_right else 0.0, h)

        painter.save()
        painter.setOpacity(painter.opacity() * opacity)
        painter.translate(QPointF(offset) + origin + QPointF(0, lift))
        painter.scale(scale, scale)
        painter.translate(-origin)
        painter.drawPixmap(0, 0, pixmap)
        painter.restore()


class RowMotion(QObject):
    """Opens a message row from nothing (slide in) or closes it (slide out).

    The row's height is animated, so the messages above glide up to make room
    instead of jumping. The bubble itself rises, grows and fades in with a
    small spring at the end (see SlideEffect).
    """

    finished = Signal(object)

    def __init__(self, row: QWidget, bubble: QWidget, *, opening: bool, bar=None, follow: bool = False,
                 target: int | None = None, anchor_right: bool = False) -> None:
        super().__init__(row)
        self._row = row
        self._bubble = bubble
        self._bar = bar
        self._follow = follow
        self._opening = opening
        self.opening = opening
        self._done = False
        self._target = max(1, target if target is not None else row.sizeHint().height())

        # Two effects can't be nested on one widget tree in Qt (it blanks the
        # painting), so a bubble with its own effect puts it aside meanwhile.
        pause = getattr(bubble, "pause_effects", None)
        if pause is not None:
            pause()

        self._effect = SlideEffect(bubble, anchor_right=anchor_right)
        bubble.setGraphicsEffect(self._effect)

        layout = row.layout()
        if layout is not None:
            layout.setAlignment(bubble, Qt.AlignmentFlag.AlignBottom)

        self._height_curve = QEasingCurve(QEasingCurve.Type.InOutCubic)
        self._spring = QEasingCurve(QEasingCurve.Type.OutBack)
        self._spring.setOvershoot(1.15)
        self._ease_out = QEasingCurve(QEasingCurve.Type.InOutSine)

        self._apply(0.0)

        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(SLIDE_IN_MS if opening else COLLAPSE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._anim.valueChanged.connect(lambda v: self._apply(float(v)))
        self._anim.finished.connect(self.finish)

    def start(self) -> None:
        self._anim.start()

    def _apply(self, t: float) -> None:
        if self._opening:
            height = self._target * self._height_curve.valueForProgress(t)
            self._effect.set_progress(self._spring.valueForProgress(t))
        else:
            height = self._target * (1.0 - self._height_curve.valueForProgress(t))
            self._effect.set_progress(1.0 - self._ease_out.valueForProgress(t))
        self._row.setMaximumHeight(max(0, int(height)))
        if t > 0.0:
            self._stick()

    def _stick(self) -> None:
        if self._follow and self._bar is not None:
            # After the layout has taken the new height.
            QTimer.singleShot(0, lambda: self._bar.setValue(self._bar.maximum()))

    def finish(self) -> None:
        """Jump to the end (also used to settle a motion when another starts)."""
        if self._done:
            return
        self._done = True
        self._anim.stop()
        if self._opening:
            self._row.setMaximumHeight(NO_LIMIT)
            self._bubble.setGraphicsEffect(None)
            layout = self._row.layout()
            if layout is not None:
                layout.setAlignment(self._bubble, Qt.AlignmentFlag(0))
            resume = getattr(self._bubble, "resume_effects", None)
            if resume is not None:
                resume()
        else:
            self._row.setMaximumHeight(0)
        self._stick()
        self.finished.emit(self)


def near_bottom(bar) -> bool:
    return bar.maximum() - bar.value() <= NEAR_BOTTOM_PX


# --------------------------------------------------------------------------- thinking


class DotsWave(QWidget):
    """Three dots that rise and fall one after another."""

    PERIOD_MS = 1200

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("thinking_dots")
        self.setFixedSize(30, 18)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._t = 0.0

    def set_time(self, seconds: float) -> None:
        self._t = seconds
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        base = QColor(tokens.TEXT_SECONDARY)
        cycle = (self._t * 1000.0 / self.PERIOD_MS) if animations_enabled() else 0.0
        for i in range(3):
            phase = cycle - i * 0.16
            lift = max(0.0, math.sin(2 * math.pi * (phase % 1.0)))   # rises, falls, then rests
            colour = QColor(base)
            colour.setAlphaF(0.45 + 0.55 * lift)
            painter.setBrush(colour)
            painter.drawEllipse(QPointF(6 + i * 9, self.height() / 2 + 3 - 7 * lift), 2.8, 2.8)
        painter.end()


class Shimmer(QWidget):
    """A faint light band that crosses the bubble now and then."""

    CYCLE_MS = 3000
    SWEEP_MS = 1100

    def __init__(self, parent: QWidget, radius: float = 18.0) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._radius = radius
        self._t = 0.0

    def set_time(self, seconds: float) -> None:
        self._t = seconds
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not animations_enabled():
            return
        ms = (self._t * 1000.0) % self.CYCLE_MS
        if ms > self.SWEEP_MS:
            return
        progress = ms / self.SWEEP_MS
        w, h = self.width(), self.height()
        band = w * 0.45
        x = -band + (w + band) * progress
        gradient = QLinearGradient(x, 0, x + band, 0)
        clear = QColor(255, 255, 255, 0)
        glow = QColor(255, 255, 255, 120)
        gradient.setColorAt(0.0, clear)
        gradient.setColorAt(0.5, glow)
        gradient.setColorAt(1.0, clear)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(1, 1, w - 2, h - 2), self._radius, self._radius)
        painter.setClipPath(clip)
        painter.fillRect(self.rect(), gradient)
        painter.end()


class ThinkingClock(QObject):
    """One timer for everything that moves in a thinking bubble. Runs only
    while the bubble is showing, and not at all with animations off."""

    def __init__(self, bubble) -> None:
        super().__init__(bubble)
        self._bubble = bubble
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        if animations_enabled() and not self._timer.isActive():
            self._t0 = time.monotonic()
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._bubble.advance(time.monotonic() - self._t0)


def attach_pulse(label: QWidget) -> QGraphicsOpacityEffect:
    effect = QGraphicsOpacityEffect(label)
    effect.setOpacity(1.0)
    label.setGraphicsEffect(effect)
    return effect


def horizontal(parent_layout, *widgets) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    for w in widgets:
        row.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
    parent_layout.addLayout(row)
    return row
