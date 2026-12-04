"""Painted line icons.

Every icon is drawn with QPainter on a 24×24 design grid and scaled to the
target rect, so icons stay crisp at any size and never depend on which
emoji/symbol glyphs a font happens to have.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.styles import tokens

IconPainter = Callable[[QPainter], None]

_ICONS: dict[str, IconPainter] = {}


def _icon(name: str):
    def register(fn: IconPainter) -> IconPainter:
        _ICONS[name] = fn
        return fn

    return register


def icon_names() -> list[str]:
    return sorted(_ICONS)


def paint_icon(
    painter: QPainter,
    name: str,
    rect: QRectF,
    color: QColor | str,
    stroke: float = 1.8,
) -> None:
    """Draw ``name`` centred in ``rect``. Unknown names draw a dot grid."""
    fn = _ICONS.get(name, _ICONS["dots"])
    side = min(rect.width(), rect.height())
    scale = side / 24.0

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(
        rect.center().x() - side / 2.0,
        rect.center().y() - side / 2.0,
    )
    painter.scale(scale, scale)

    pen = QPen(QColor(color))
    pen.setWidthF(stroke / scale if scale > 0 else stroke)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    fn(painter)
    painter.restore()


def _dot(painter: QPainter, x: float, y: float, r: float = 1.25) -> None:
    color = painter.pen().color()
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(QPointF(x, y), r, r)
    painter.restore()


# ------------------------------------------------------------------ icons


@_icon("home")
def _home(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(4, 11)
    path.lineTo(12, 4)
    path.lineTo(20, 11)
    p.drawPath(path)
    body = QPainterPath()
    body.moveTo(6, 9.6)
    body.lineTo(6, 19.5)
    body.lineTo(18, 19.5)
    body.lineTo(18, 9.6)
    p.drawPath(body)
    p.drawLine(QPointF(10, 19.5), QPointF(10, 14.5))
    p.drawLine(QPointF(10, 14.5), QPointF(14, 14.5))
    p.drawLine(QPointF(14, 14.5), QPointF(14, 19.5))


@_icon("chat")
def _chat(p: QPainter) -> None:
    path = QPainterPath()
    path.addRoundedRect(QRectF(3.5, 4.5, 17, 12.5), 4, 4)
    p.drawPath(path)
    tail = QPainterPath()
    tail.moveTo(8, 17)
    tail.lineTo(6.5, 20.5)
    tail.lineTo(11.5, 17)
    p.drawPath(tail)
    for x in (8.5, 12, 15.5):
        _dot(p, x, 10.8, 1.1)


@_icon("files")
def _files(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(3.5, 7)
    path.quadTo(3.5, 5, 5.5, 5)
    path.lineTo(9.5, 5)
    path.lineTo(11.5, 7.2)
    path.lineTo(18.5, 7.2)
    path.quadTo(20.5, 7.2, 20.5, 9.2)
    path.lineTo(20.5, 17)
    path.quadTo(20.5, 19, 18.5, 19)
    path.lineTo(5.5, 19)
    path.quadTo(3.5, 19, 3.5, 17)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(3.5, 10), QPointF(20.5, 10))


@_icon("apps")
def _apps(p: QPainter) -> None:
    for x, y in ((4, 4), (13.5, 4), (4, 13.5), (13.5, 13.5)):
        p.drawRoundedRect(QRectF(x, y, 6.5, 6.5), 2, 2)


@_icon("bolt")
def _bolt(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(13.5, 3)
    path.lineTo(5.5, 13.5)
    path.lineTo(11.5, 13.5)
    path.lineTo(10.5, 21)
    path.lineTo(18.5, 10.5)
    path.lineTo(12.5, 10.5)
    path.closeSubpath()
    p.drawPath(path)


@_icon("calendar")
def _calendar(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(4, 5.5, 16, 14.5), 3, 3)
    p.drawLine(QPointF(4, 10), QPointF(20, 10))
    p.drawLine(QPointF(8.5, 3.5), QPointF(8.5, 7))
    p.drawLine(QPointF(15.5, 3.5), QPointF(15.5, 7))
    for x in (8.5, 12, 15.5):
        _dot(p, x, 14, 1.0)
    _dot(p, 8.5, 17, 1.0)


@_icon("notes")
def _notes(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(5, 3.5, 14, 17), 3, 3)
    p.drawLine(QPointF(8.5, 8.5), QPointF(15.5, 8.5))
    p.drawLine(QPointF(8.5, 12), QPointF(15.5, 12))
    p.drawLine(QPointF(8.5, 15.5), QPointF(12.5, 15.5))


@_icon("settings")
def _settings(p: QPainter) -> None:
    centre = QPointF(12, 12)
    outer, inner, teeth = 8.2, 6.0, 8
    path = QPainterPath()
    for i in range(teeth * 2):
        angle = math.pi * 2 * i / (teeth * 2) - math.pi / 2
        radius = outer if i % 2 == 0 else inner
        for spread in (-0.16, 0.16):
            a = angle + spread
            point = QPointF(
                centre.x() + math.cos(a) * radius,
                centre.y() + math.sin(a) * radius,
            )
            if path.elementCount() == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
    path.closeSubpath()
    p.drawPath(path)
    p.drawEllipse(centre, 2.7, 2.7)


@_icon("plus")
def _plus(p: QPainter) -> None:
    p.drawLine(QPointF(12, 5.5), QPointF(12, 18.5))
    p.drawLine(QPointF(5.5, 12), QPointF(18.5, 12))


@_icon("send")
def _send(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(4, 4.5)
    path.lineTo(20.5, 12)
    path.lineTo(4, 19.5)
    path.lineTo(6.8, 12)
    path.closeSubpath()
    p.save()
    p.setBrush(p.pen().color())
    p.drawPath(path)
    p.restore()


@_icon("search")
def _search(p: QPainter) -> None:
    p.drawEllipse(QPointF(10.5, 10.5), 6, 6)
    p.drawLine(QPointF(15, 15), QPointF(20, 20))


@_icon("summarize")
def _summarize(p: QPainter) -> None:
    for y, end in ((6, 19), (10, 19), (14, 14), (18, 11)):
        p.drawLine(QPointF(5, y), QPointF(end, y))
    _sparkle_at(p, 18, 16.5, 3.2)


@_icon("pen")
def _pen(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(5, 19)
    path.lineTo(6, 15)
    path.lineTo(15.5, 5.5)
    path.lineTo(18.5, 8.5)
    path.lineTo(9, 18)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(13.5, 7.5), QPointF(16.5, 10.5))


def _sparkle_at(p: QPainter, cx: float, cy: float, r: float) -> None:
    path = QPainterPath()
    path.moveTo(cx, cy - r)
    path.quadTo(cx, cy, cx + r, cy)
    path.quadTo(cx, cy, cx, cy + r)
    path.quadTo(cx, cy, cx - r, cy)
    path.quadTo(cx, cy, cx, cy - r)
    p.save()
    p.setBrush(p.pen().color())
    p.drawPath(path)
    p.restore()


@_icon("sparkle")
def _sparkle(p: QPainter) -> None:
    _sparkle_at(p, 11, 12.5, 8)
    _sparkle_at(p, 18.5, 5, 2.4)


@_icon("mic")
def _mic(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(9, 3.5, 6, 11), 3, 3)
    path = QPainterPath()
    path.moveTo(5.5, 11)
    path.cubicTo(5.5, 19, 18.5, 19, 18.5, 11)
    p.drawPath(path)
    p.drawLine(QPointF(12, 17.5), QPointF(12, 20.5))


@_icon("clock")
def _clock(p: QPainter) -> None:
    p.drawEllipse(QPointF(12, 12), 8, 8)
    p.drawLine(QPointF(12, 7.5), QPointF(12, 12))
    p.drawLine(QPointF(12, 12), QPointF(15, 14))


@_icon("pulse")
def _pulse(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(3, 12.5)
    path.lineTo(7, 12.5)
    path.lineTo(9.5, 6)
    path.lineTo(13.5, 18.5)
    path.lineTo(16, 12.5)
    path.lineTo(21, 12.5)
    p.drawPath(path)


@_icon("cpu")
def _cpu(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(6.5, 6.5, 11, 11), 2.2, 2.2)
    p.drawRect(QRectF(9.7, 9.7, 4.6, 4.6))
    for v in (9.5, 14.5):
        p.drawLine(QPointF(v, 3.5), QPointF(v, 6.5))
        p.drawLine(QPointF(v, 17.5), QPointF(v, 20.5))
        p.drawLine(QPointF(3.5, v), QPointF(6.5, v))
        p.drawLine(QPointF(17.5, v), QPointF(20.5, v))


@_icon("memory")
def _memory(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(3.5, 7, 17, 9), 2, 2)
    for x in (7, 10.5, 14, 17.5):
        p.drawLine(QPointF(x, 16), QPointF(x, 19))
    p.drawRect(QRectF(6.5, 9.8, 4, 3.4))
    p.drawRect(QRectF(13.5, 9.8, 4, 3.4))


@_icon("disk")
def _disk(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(3.5, 6, 17, 12), 3, 3)
    p.drawLine(QPointF(3.5, 13), QPointF(20.5, 13))
    _dot(p, 16.5, 15.6, 1.1)


@_icon("tools")
def _tools(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(4, 4, 7, 7), 2, 2)
    p.drawRoundedRect(QRectF(13, 4, 7, 7), 3.5, 3.5)
    p.drawRoundedRect(QRectF(4, 13, 7, 7), 3.5, 3.5)
    p.drawRoundedRect(QRectF(13, 13, 7, 7), 2, 2)


@_icon("close")
def _close(p: QPainter) -> None:
    p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5))
    p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))


@_icon("dots")
def _dots(p: QPainter) -> None:
    for x in (6.5, 12, 17.5):
        _dot(p, x, 12, 1.5)


@_icon("chevron_right")
def _chevron_right(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(9.5, 6)
    path.lineTo(15.5, 12)
    path.lineTo(9.5, 18)
    p.drawPath(path)


@_icon("chevron_left")
def _chevron_left(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(14.5, 6)
    path.lineTo(8.5, 12)
    path.lineTo(14.5, 18)
    p.drawPath(path)


@_icon("sidebar")
def _sidebar(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 3, 3)
    p.drawLine(QPointF(9.5, 4.5), QPointF(9.5, 19.5))


@_icon("chevron_down")
def _chevron_down(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(6.5, 9.5)
    path.lineTo(12, 15)
    path.lineTo(17.5, 9.5)
    p.drawPath(path)


@_icon("chevron_up")
def _chevron_up(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(6.5, 14.5)
    path.lineTo(12, 9)
    path.lineTo(17.5, 14.5)
    p.drawPath(path)


@_icon("check")
def _check(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(5, 12.5)
    path.lineTo(10, 17.5)
    path.lineTo(19, 7)
    p.drawPath(path)


@_icon("trash")
def _trash(p: QPainter) -> None:
    p.drawLine(QPointF(4.5, 7), QPointF(19.5, 7))
    p.drawLine(QPointF(9.5, 7), QPointF(10, 4.5))
    p.drawLine(QPointF(10, 4.5), QPointF(14, 4.5))
    p.drawLine(QPointF(14, 4.5), QPointF(14.5, 7))
    path = QPainterPath()
    path.moveTo(6.5, 7)
    path.lineTo(7.5, 19.5)
    path.lineTo(16.5, 19.5)
    path.lineTo(17.5, 7)
    p.drawPath(path)


@_icon("edit")
def _edit(p: QPainter) -> None:
    _pen(p)


@_icon("bell")
def _bell(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(5.5, 16.5)
    path.lineTo(18.5, 16.5)
    path.cubicTo(16.5, 14.5, 17.5, 11.5, 17, 9.5)
    path.cubicTo(16.3, 6.3, 14.3, 4.8, 12, 4.8)
    path.cubicTo(9.7, 4.8, 7.7, 6.3, 7, 9.5)
    path.cubicTo(6.5, 11.5, 7.5, 14.5, 5.5, 16.5)
    p.drawPath(path)
    p.drawLine(QPointF(10.3, 19.3), QPointF(13.7, 19.3))


@_icon("info")
def _info(p: QPainter) -> None:
    p.drawEllipse(QPointF(12, 12), 8, 8)
    p.drawLine(QPointF(12, 11), QPointF(12, 16))
    _dot(p, 12, 8, 1.1)


@_icon("link")
def _link(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(3.5, 9, 9, 6), 3, 3)
    p.drawRoundedRect(QRectF(11.5, 9, 9, 6), 3, 3)


# ----------------------------------------------------------------- widget


class IconLabel(QWidget):
    """A fixed-size painted icon, optionally on a soft rounded badge."""

    def __init__(
        self,
        name: str,
        size: int = 20,
        color: str = tokens.TEXT_SECONDARY,
        *,
        stroke: float = 1.8,
        badge: str | None = None,
        badge_size: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._name = name
        self._icon_size = size
        self._color = QColor(color)
        self._stroke = stroke
        self._badge = QColor(badge) if badge else None

        side = badge_size if (badge and badge_size) else size
        self.setFixedSize(QSize(side, side))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_color(self, color: str | QColor) -> None:
        self._color = QColor(color)
        self.update()

    def set_icon(self, name: str) -> None:
        self._name = name
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        area = QRectF(self.rect())

        if self._badge is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._badge)
            radius = min(tokens.RADIUS_BADGE, area.width() / 2.6)
            painter.drawRoundedRect(area, radius, radius)

        icon_rect = QRectF(0, 0, self._icon_size, self._icon_size)
        icon_rect.moveCenter(area.center())
        paint_icon(painter, self._name, icon_rect, self._color, self._stroke)
        painter.end()
