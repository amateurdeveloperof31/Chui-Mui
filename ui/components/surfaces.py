"""Painted neumorphic surfaces and buttons.

Shadows are painted inside each widget's own bounds instead of using
``QGraphicsDropShadowEffect``. Graphics effects re-render the whole
subtree off-screen on every repaint, glitch when nested, and break
scrolling caches; painted shadows cost a few rounded rects.

Each surface reserves its shadow room through ``contentsMargins``, so a
layout set on it is automatically placed on the visible surface.
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QWidget

from ui.components.icons import paint_icon
from ui.styles import tokens

_SHADOW_STEPS = 10


def _rgba(rgb: tuple[int, int, int], alpha: float) -> QColor:
    return QColor(rgb[0], rgb[1], rgb[2], max(0, min(255, int(alpha))))


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def paint_soft_shadow(
    painter: QPainter,
    surface: QRectF,
    radius: float,
    offset: QPointF,
    blur: float,
    color: tuple[int, int, int],
    alpha: float,
) -> None:
    """Approximate a blurred drop shadow with stacked translucent rects.

    Equal-alpha layers of growing spread overlap most at the edge and fade
    linearly outward, which reads as a soft blur without any off-screen
    rendering.
    """
    layer_alpha = alpha / _SHADOW_STEPS
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_rgba(color, layer_alpha))

    for i in range(_SHADOW_STEPS):
        spread = blur * (i + 1) / _SHADOW_STEPS
        layer = surface.translated(offset).adjusted(-spread, -spread, spread, spread)
        painter.drawRoundedRect(layer, radius + spread, radius + spread)


def paint_inner_shadow(
    painter: QPainter,
    surface: QRectF,
    radius: float,
    offset: QPointF,
    blur: float,
    color: tuple[int, int, int],
    alpha: float,
) -> None:
    """Shadow cast inward from the edges, clipped to the surface."""
    clip = QPainterPath()
    clip.addRoundedRect(surface, radius, radius)

    painter.save()
    painter.setClipPath(clip)
    painter.setPen(Qt.PenStyle.NoPen)

    outer = QPainterPath()
    outer.addRect(surface.adjusted(-40, -40, 40, 40))

    for i in range(_SHADOW_STEPS):
        t = i / (_SHADOW_STEPS - 1)
        spread = blur * t
        hole_rect = surface.translated(offset).adjusted(spread, spread, -spread, -spread)
        hole = QPainterPath()
        hole_radius = max(2.0, radius - spread)
        hole.addRoundedRect(hole_rect, hole_radius, hole_radius)
        painter.setBrush(_rgba(color, alpha / _SHADOW_STEPS * (1.25 - t)))
        painter.drawPath(outer.subtracted(hole))

    painter.restore()


class NeuSurface(QFrame):
    """A soft raised (or pressed-in) panel in the Chui-Mui style.

    variant:
        ``raised`` – lifted off the background (cards, panels)
        ``inset``  – pressed into the background (fields, status wells)
        ``flat``   – same fill and edge, no depth
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        variant: str = "raised",
        radius: float = tokens.RADIUS_CARD,
        depth: float = tokens.DEPTH_MID,
        fill: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._variant = variant
        self._radius = float(radius)
        self._depth = float(depth)
        self._fill = QColor(
            fill or (tokens.SURFACE_INSET if variant == "inset" else tokens.SURFACE)
        )
        self._hover = 0.0
        self._press = 0.0

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._apply_shadow_margins()

    # ---------------------------------------------------------- geometry

    def _shadow_extent(self) -> tuple[int, int, int, int]:
        if self._variant != "raised":
            return (1, 1, 1, 1)

        dark = int(round(self._depth * 1.0 + self._depth * 1.6))
        light = int(round(self._depth * 0.6 + self._depth * 1.0))
        return (light, light, dark, dark)

    def _apply_shadow_margins(self) -> None:
        left, top, right, bottom = self._shadow_extent()
        self.setContentsMargins(left, top, right, bottom)

    def surface_rect(self) -> QRectF:
        left, top, right, bottom = self._shadow_extent()
        return QRectF(self.rect()).adjusted(left, top, -right, -bottom)

    # ---------------------------------------------------------- setters

    def set_fill(self, color: str | QColor) -> None:
        self._fill = QColor(color)
        self.update()

    def set_depth(self, depth: float) -> None:
        self._depth = float(depth)
        self._apply_shadow_margins()
        self.update()

    # ---------------------------------------------------------- painting

    def current_fill(self) -> QColor:
        return self._fill

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        surface = self.surface_rect()
        radius = min(self._radius, surface.height() / 2.0, surface.width() / 2.0)

        if surface.width() <= 2 or surface.height() <= 2:
            painter.end()
            return

        depth = self._depth * (1.0 + 0.25 * self._hover) * (1.0 - 0.45 * self._press)

        if self._variant == "raised":
            paint_soft_shadow(
                painter, surface, radius,
                QPointF(-depth * 0.6, -depth * 0.6), depth * 1.0,
                tokens.SHADOW_LIGHT, 230,
            )
            paint_soft_shadow(
                painter, surface, radius,
                QPointF(depth, depth), depth * 1.6,
                tokens.SHADOW_DARK, 105,
            )

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.current_fill())
        painter.drawRoundedRect(surface, radius, radius)

        if self._variant == "inset":
            paint_inner_shadow(
                painter, surface, radius,
                QPointF(2.2, 2.2), 5.0, tokens.SHADOW_DARK, 95,
            )
            paint_inner_shadow(
                painter, surface, radius,
                QPointF(-2.0, -2.0), 4.0, tokens.SHADOW_LIGHT, 210,
            )
        elif self._variant == "raised":
            edge = QColor(*tokens.HIGHLIGHT_EDGE)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(edge, 1.0))
            painter.drawRoundedRect(surface.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        painter.end()


class NeuCard(NeuSurface):
    """A clickable raised surface with a gentle hover lift."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None, **kwargs) -> None:
        super().__init__(parent, **kwargs)
        self._base_fill = QColor(self._fill)

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(160)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._set_hover)

    def current_fill(self) -> QColor:
        return _mix(self._base_fill, QColor(tokens.SURFACE_HOVER), self._hover)

    def _set_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _animate_hover(self, target: float) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(float(target))
        self._hover_anim.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(0.0)
        self._press = 0.0
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = 1.0
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was_pressed = self._press > 0
        self._press = 0.0
        self.update()

        if (
            was_pressed
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()

        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().focusOutEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)

        if not self.hasFocus():
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        focus = QColor(tokens.PRIMARY)
        focus.setAlpha(140)
        painter.setPen(QPen(focus, 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        surface = self.surface_rect().adjusted(1, 1, -1, -1)
        radius = max(1.0, min(self._radius, surface.height() / 2.0) - 1)
        painter.drawRoundedRect(surface, radius, radius)
        painter.end()


class NeuButton(QAbstractButton):
    """Painted button.

    variant:
        ``primary`` – filled brand colour (send, main actions)
        ``pill``    – soft raised chip with icon + text (shortcuts)
        ``icon``    – small soft raised square/circle, icon only
        ``ghost``   – no surface until hovered
    """

    _MARGIN = (2, 2, 4, 5)  # left, top, right, bottom shadow room

    def __init__(
        self,
        text: str = "",
        parent: QWidget | None = None,
        *,
        icon: str | None = None,
        variant: str = "pill",
        icon_size: int = 16,
        radius: float | None = None,
    ) -> None:
        super().__init__(parent)
        self.setText(text)
        self._icon = icon
        self._variant = variant
        self._icon_size = icon_size
        self._radius = radius
        self._hover = 0.0
        self._press = 0.0
        self._highlighted = False
        self._on_primary = False
        self._danger = False
        self._icon_angle = 0.0
        self._spin: QVariantAnimation | None = None

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_hover)

        self.pressed.connect(lambda: self._set_press(1.0))
        self.released.connect(lambda: self._set_press(0.0))

    # ---------------------------------------------------------- API

    def set_icon_name(self, name: str | None) -> None:
        self._icon = name
        self.updateGeometry()
        self.update()

    def icon_angle(self) -> float:
        return self._icon_angle

    def set_icon_angle(self, degrees: float) -> None:
        self._icon_angle = float(degrees)
        self.update()

    def spin_icon_to(self, degrees: float, duration: int = 520) -> None:
        """Turn the icon to ``degrees`` (0 = upright). Starts from wherever it
        is now, so reversing mid-turn is smooth. Instant when animations are off."""
        from ui.shell.motion import animations_enabled

        if self._spin is not None:
            self._spin.stop()
        if not animations_enabled() or self.width() == 0 or not self.isVisible():
            self.set_icon_angle(degrees)
            return
        distance = abs(degrees - self._icon_angle)
        if distance < 0.5:
            self.set_icon_angle(degrees)
            return
        spin = QVariantAnimation(self)
        spin.setStartValue(self._icon_angle)
        spin.setEndValue(float(degrees))
        spin.setDuration(max(120, int(duration * min(1.0, distance / 360.0))))
        spin.setEasingCurve(QEasingCurve.Type.InOutCubic)
        spin.valueChanged.connect(lambda v: self.set_icon_angle(float(v)))
        self._spin = spin
        spin.start()

    def set_variant(self, variant: str) -> None:
        self._variant = variant
        self.update()

    def set_danger(self, danger: bool) -> None:
        """Primary buttons for destructive actions (red)."""
        self._danger = bool(danger)
        self.update()

    def set_on_primary(self, on_primary: bool) -> None:
        """Ghost buttons sitting on a brand-coloured surface: white content."""
        self._on_primary = bool(on_primary)
        self.update()

    def set_highlighted(self, highlighted: bool) -> None:
        """Show the button as "you are here" (e.g. the Settings gear)."""
        self._highlighted = bool(highlighted)
        self.update()

    # ---------------------------------------------------------- sizing

    def sizeHint(self) -> QSize:  # noqa: N802
        left, top, right, bottom = self._MARGIN
        metrics = QFontMetrics(self.font())
        text_width = metrics.horizontalAdvance(self.text()) if self.text() else 0
        icon_width = self._icon_size if self._icon else 0
        gap = 9 if (self._icon and self.text()) else 0
        padding = 32 if self.text() else 22
        width = text_width + icon_width + gap + padding
        height = max(38, metrics.height() + 18)

        if not self.text():
            width = height

        return QSize(width + left + right, height + top + bottom)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    # ---------------------------------------------------------- states

    def _set_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _set_press(self, value: float) -> None:
        self._press = value
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(1.0)
        self._anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(event)

    # ---------------------------------------------------------- painting

    def _surface(self) -> QRectF:
        left, top, right, bottom = self._MARGIN
        return QRectF(self.rect()).adjusted(left, top, -right, -bottom)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        surface = self._surface()
        radius = self._radius if self._radius is not None else surface.height() / 2.0
        radius = min(radius, surface.height() / 2.0)
        enabled = self.isEnabled()

        if self._variant == "primary":
            brand = tokens.DANGER if self._danger else tokens.PRIMARY
            hover = "#E26677" if self._danger else tokens.PRIMARY_HOVER
            pressed = "#BF4255" if self._danger else tokens.PRIMARY_PRESSED
            base = QColor(brand if enabled else tokens.PRIMARY_DISABLED)
            fill = _mix(base, QColor(hover), self._hover * 0.9)
            fill = _mix(fill, QColor(pressed), self._press)
            content = QColor(tokens.TEXT_ON_PRIMARY)

            if enabled:
                paint_soft_shadow(
                    painter, surface, radius,
                    QPointF(0, 3.0 - 1.5 * self._press), 4.0,
                    (50, 120, 232), 70 + 30 * self._hover,
                )
        elif self._variant == "ghost" and self._on_primary:
            fill = _mix(QColor(255, 255, 255, 0), QColor(255, 255, 255, 60), self._hover)
            content = QColor(tokens.TEXT_ON_PRIMARY)
        elif self._variant == "ghost":
            fill = _mix(QColor(0, 0, 0, 0), QColor(tokens.SURFACE_SELECTED), self._hover)
            content = QColor(tokens.PRIMARY_TEXT if self._hover > 0.5 else tokens.TEXT_SECONDARY)
        else:  # pill / icon
            fill = _mix(QColor(tokens.SURFACE_INSET), QColor(tokens.SURFACE_HOVER), self._hover)
            fill = _mix(fill, QColor(tokens.SURFACE_SELECTED), self._press)
            content = _mix(QColor(tokens.TEXT_BODY), QColor(tokens.PRIMARY_TEXT), self._hover)

            if self._highlighted:
                fill = QColor(tokens.SURFACE_SELECTED)
                content = QColor(tokens.PRIMARY_TEXT)

            if not enabled:
                content = QColor(tokens.TEXT_FAINT)

            depth = 2.6 * (1.0 - 0.7 * self._press)
            paint_soft_shadow(
                painter, surface, radius,
                QPointF(-depth * 0.6, -depth * 0.6), depth,
                tokens.SHADOW_LIGHT, 220,
            )
            paint_soft_shadow(
                painter, surface, radius,
                QPointF(depth, depth), depth * 1.4,
                tokens.SHADOW_DARK, 95,
            )

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(surface, radius, radius)

        if self._variant in ("pill", "icon"):
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(*tokens.HIGHLIGHT_EDGE), 1.0))
            painter.drawRoundedRect(surface.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            focus = QColor("#FFFFFF" if self._variant == "primary" else tokens.PRIMARY)
            focus.setAlpha(200 if self._variant == "primary" else 140)
            painter.setPen(QPen(focus, 1.5))
            inset = 3 if self._variant == "primary" else 1
            painter.drawRoundedRect(
                surface.adjusted(inset, inset, -inset, -inset),
                max(1.0, radius - inset),
                max(1.0, radius - inset),
            )

        self._paint_content(painter, surface, content)
        painter.end()

    def _paint_content(self, painter: QPainter, surface: QRectF, color: QColor) -> None:
        metrics = QFontMetrics(self.font())
        text = self.text()
        icon_width = self._icon_size if self._icon else 0
        gap = 9 if (self._icon and text) else 0
        text_width = metrics.horizontalAdvance(text) if text else 0
        total = icon_width + gap + text_width
        x = surface.center().x() - total / 2.0

        if self._icon:
            icon_rect = QRectF(
                x,
                surface.center().y() - self._icon_size / 2.0,
                self._icon_size,
                self._icon_size,
            )
            stroke = 2.0 if self._variant == "primary" else 1.7
            if self._icon_angle:
                painter.save()
                painter.translate(icon_rect.center())
                painter.rotate(self._icon_angle)
                painter.translate(-icon_rect.center())
                paint_icon(painter, self._icon, icon_rect, color, stroke)
                painter.restore()
            else:
                paint_icon(painter, self._icon, icon_rect, color, stroke)
            x += icon_width + gap

        if text:
            painter.setPen(color)
            painter.setFont(self.font())
            text_rect = QRectF(x, surface.top(), text_width + 2, surface.height())
            painter.drawText(
                text_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                text,
            )


JOINT_RADIUS = 18       # inward curve where a title bar meets the panel
JOINT_SHADOW = 14       # how far a joined title bar's shadow falls downwards


class DockedPanel(NeuSurface):
    """A raised panel docked flush to the window's left, top and bottom.

    Square corners against the window frame; the right edge keeps the
    neumorphic treatment: rounded corners, a soft shadow falling to the
    right and a light highlight along the edge.

    ``set_joint(height)`` turns the panel into an L: the top ``height``
    pixels run on across the whole widget (through the shadow strip) so a
    title bar beside it continues the same surface, with an inward curve
    where the two meet.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        radius: float = tokens.RADIUS_PANEL,
        depth: float = tokens.DEPTH_HIGH,
    ) -> None:
        super().__init__(parent, variant="raised", radius=radius, depth=depth)
        self._joint = 0

    def _shadow_extent(self) -> tuple[int, int, int, int]:
        return (0, 0, int(round(self._depth * 2.4)), 0)

    def joint_height(self) -> int:
        return self._joint

    def set_joint(self, height: int) -> None:
        height = max(0, int(height))
        if height != self._joint:
            self._joint = height
            self.update()

    def _fillet(self, surface: QRectF, radius: float) -> float:
        if self._joint <= 0:
            return 0.0
        room = self.width() - surface.right()
        return max(0.0, min(JOINT_RADIUS, room, surface.bottom() - self._joint - radius))

    def _panel_path(self, surface: QRectF, radius: float) -> QPainterPath:
        left, top, right, bottom = surface.left(), surface.top(), surface.right(), surface.bottom()
        diameter = radius * 2
        path = QPainterPath()
        path.moveTo(left, top)

        band = top + self._joint
        fillet = self._fillet(surface, radius)

        if fillet > 1:
            path.lineTo(self.width(), top)
            path.lineTo(self.width(), band)
            path.lineTo(right + fillet, band)
            path.arcTo(QRectF(right, band, fillet * 2, fillet * 2), 90, 90)
        else:
            path.lineTo(right - radius, top)
            path.arcTo(QRectF(right - diameter, top, diameter, diameter), 90, -90)

        path.lineTo(right, bottom - radius)
        path.arcTo(QRectF(right - diameter, bottom - diameter, diameter, diameter), 0, -90)
        path.lineTo(left, bottom)
        path.closeSubpath()
        return path

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        surface = self.surface_rect()
        if surface.width() <= 2 or surface.height() <= 2:
            painter.end()
            return

        radius = min(self._radius, surface.height() / 2.0, surface.width() / 2.0)
        path = self._panel_path(surface, radius)
        reach = self._shadow_extent()[2]
        fillet = self._fillet(surface, radius)
        joined = fillet > 1

        # Shadow to the right only: the panel shape shifted right in steps.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_rgba(tokens.SHADOW_DARK, 120 / _SHADOW_STEPS))
        for i in range(_SHADOW_STEPS):
            painter.drawPath(path.translated(reach * (i + 1) / _SHADOW_STEPS, 0))

        if joined:
            # The title bar's shadow, carried across the strip so it meets
            # the bar's own without a seam.
            strip = QPainterPath()
            strip.addRect(QRectF(surface.right(), 0, self.width() - surface.right(), self._joint))
            for i in range(_SHADOW_STEPS):
                painter.drawPath(strip.translated(0, JOINT_SHADOW * (i + 1) / _SHADOW_STEPS))

        painter.setBrush(self.current_fill())
        painter.drawPath(path)

        # Highlight along the right edge.
        edge = QPainterPath()
        if joined:
            band = self._joint
            edge.moveTo(self.width(), band - 0.5)
            edge.lineTo(surface.right() + fillet, band - 0.5)
            edge.arcTo(QRectF(surface.right() - 0.5, band - 0.5, fillet * 2 + 1, fillet * 2 + 1), 90, 90)
        else:
            edge.moveTo(surface.right() - radius, surface.top() + 0.5)
            edge.arcTo(
                QRectF(surface.right() - radius * 2 - 0.5, surface.top() + 0.5, radius * 2, radius * 2), 90, -90
            )
        edge.lineTo(surface.right() - 0.5, surface.bottom() - radius)
        edge.arcTo(
            QRectF(surface.right() - radius * 2 - 0.5, surface.bottom() - radius * 2 - 0.5, radius * 2, radius * 2),
            0, -90,
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(*tokens.HIGHLIGHT_EDGE), 1.2))
        painter.drawPath(edge)
        painter.end()
