"""Painted sidebar rows: menu items, chats and section toggles.

Every row has a fixed height that layouts cannot squeeze, and paints its
own hover/active pill, so menu items and chats share one consistent look:
same height, same font size, same left edge for icon and text.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from ui.components.icons import paint_icon
from ui.components.surfaces import NeuButton, _mix
from ui.shell.motion import PILL_MS, animations_enabled
from ui.styles import tokens

ROW_HEIGHT = 44
SMALL_ROW_HEIGHT = 34
ICON_SIZE = 19
ICON_LEFT = 16
TEXT_LEFT = ICON_LEFT + ICON_SIZE + 14
RADIUS = 14

ICON_COLOR = "#5C79A0"
CHAT_ICON_COLOR = "#9AABC2"


class NavRow(QAbstractButton):
    """One sidebar row: icon + elided text, optional trailing chevron.

    ``active`` paints the brand pill ("you are here"). ``chevron`` is
    ``None``, ``"down"`` or ``"up"`` for rows that open a section.
    """

    def __init__(
        self,
        text: str,
        icon: str | None = None,
        *,
        small: bool = False,
        icon_color: str = ICON_COLOR,
        chevron: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setText(text)
        self._icon = icon
        self._icon_color = icon_color
        self._chevron = chevron
        self._small = small
        self._active = False
        self._hovered = False
        self._compact = False
        self._pill_managed = False   # the sidebar's sliding pill paints "active"
        self._amount = 0.0           # 0 = inactive colours, 1 = active colours
        self._amount_animation: QVariantAnimation | None = None
        self._text_alpha = 1.0       # sidebar collapse fades the text

        self.setFixedHeight(SMALL_ROW_HEIGHT if small else ROW_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    # ---------------------------------------------------------- state

    def set_active(self, active: bool) -> None:
        if bool(active) == self._active:
            return

        self._active = bool(active)
        target = 1.0 if self._active else 0.0

        # Colours cross-fade while the pill glides in or out.
        if self._amount_animation is not None:
            self._amount_animation.stop()

        if self.isVisible() and animations_enabled():
            animation = self._amount_animation
            if animation is None:
                animation = QVariantAnimation(self)
                animation.setDuration(PILL_MS)
                animation.setEasingCurve(QEasingCurve.Type.OutCubic)
                animation.valueChanged.connect(self._set_amount)
                self._amount_animation = animation
            animation.setStartValue(self._amount)
            animation.setEndValue(target)
            animation.start()
        else:
            self._amount = target
            self.update()

    def _set_amount(self, value) -> None:
        self._amount = float(value)
        self.update()

    def set_pill_managed(self, managed: bool) -> None:
        self._pill_managed = bool(managed)
        self.update()

    def set_text_alpha(self, alpha: float) -> None:
        alpha = max(0.0, min(1.0, float(alpha)))
        if alpha != self._text_alpha:
            self._text_alpha = alpha
            self.update()

    def is_active(self) -> bool:
        return self._active

    def set_compact(self, compact: bool) -> None:
        """Icon-only mode for the narrow sidebar rail (text moves to the tooltip)."""
        self._compact = bool(compact)
        if self._compact and not self.toolTip():
            self.setToolTip(self.text())
        self.update()

    def set_icon(self, icon: str | None) -> None:
        self._icon = icon
        self.update()

    def icon_name(self) -> str | None:
        return self._icon

    def set_chevron(self, chevron: str | None) -> None:
        self._chevron = chevron
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(44 if self._compact else 220, self.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, self.height())

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Buttons only react to Space by default; rows also take Enter.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().focusOutEvent(event)

    # ---------------------------------------------------------- painting

    def trailing_width(self) -> int:
        """Space reserved on the right (chevron, buttons in subclasses)."""
        return 30 if self._chevron else 0

    def base_text_color(self) -> QColor:
        if self._hovered:
            return QColor(tokens.PRIMARY_TEXT)
        return QColor(tokens.TEXT_MUTED if self._small else tokens.TEXT_SECONDARY)

    def text_color(self) -> QColor:
        return _mix(self.base_text_color(), QColor(tokens.TEXT_ON_PRIMARY), self._amount)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        area = QRectF(self.rect()).adjusted(0.5, 2, -0.5, -2)

        if self._active and not self._pill_managed:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.PRIMARY))
            painter.drawRoundedRect(area, RADIUS, RADIUS)
        elif self._hovered and not (self._pill_managed and self._amount > 0.5):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.SURFACE_SELECTED))
            painter.drawRoundedRect(area, RADIUS, RADIUS)

        if self.hasFocus():
            focus = QColor(tokens.TEXT_ON_PRIMARY if self._active else tokens.PRIMARY)
            focus.setAlpha(160)
            painter.setPen(QPen(focus, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(area.adjusted(1, 1, -1, -1), RADIUS - 1, RADIUS - 1)

        color = self.text_color()

        if self._icon:
            icon_color = QColor(tokens.PRIMARY_TEXT if self._hovered else self._icon_color)
            icon_color = _mix(icon_color, QColor("#FFFFFF"), self._amount)
            size = 15 if self._small else ICON_SIZE
            left = (self.width() - size) / 2 if self._compact else ICON_LEFT + (ICON_SIZE - size) / 2
            icon_rect = QRectF(left, area.center().y() - size / 2, size, size)
            paint_icon(painter, self._icon, icon_rect, icon_color, 1.8)

        if self._compact:
            painter.end()
            return

        right = self.width() - 12 - self.trailing_width()
        painter.setOpacity(self._text_alpha)

        if self._chevron:
            chevron_rect = QRectF(self.width() - 34, area.center().y() - 8, 16, 16)
            paint_icon(
                painter,
                "chevron_up" if self._chevron == "up" else "chevron_down",
                chevron_rect,
                color,
                1.8,
            )

        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold if self._amount > 0.5 else QFont.Weight.Normal)
        metrics = QFontMetrics(font)
        available = max(0, int(right - TEXT_LEFT))
        text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, available)

        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(
            QRectF(TEXT_LEFT, area.top(), available, area.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            text,
        )
        self.paint_trailing(painter, area)
        painter.end()

    def paint_trailing(self, painter: QPainter, area: QRectF) -> None:
        """Hook for subclasses."""


class ChatNavRow(NavRow):
    """A chat in Recents: faint chat icon, title, ⋯ options, busy dot.

    The ⋯ button shows on hover and on the open chat; while Chui-Mui is
    replying in this chat a dot shows instead (until hovered).
    """

    options_requested = Signal(int, QPoint)  # chat_id, global position

    def __init__(self, chat_id: int, title: str, tooltip: str = "", parent: QWidget | None = None) -> None:
        super().__init__(title, "chat", icon_color=CHAT_ICON_COLOR, parent=parent)
        self.chat_id = chat_id
        self._busy = False
        self.setToolTip(tooltip or title)
        self.setObjectName("chat_nav_row")

        self.options_button = NeuButton(icon="dots", variant="ghost", icon_size=16, parent=self)
        self.options_button.setObjectName("chat_options_button")
        self.options_button.setToolTip("Chat options")
        self.options_button.setFixedSize(32, 32)
        self.options_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.options_button.clicked.connect(self._open_options_from_button)
        self.options_button.hide()

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.options_requested.emit(self.chat_id, self.mapToGlobal(pos))
        )

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._sync_options()
        self.update()

    def set_active(self, active: bool) -> None:
        super().set_active(active)
        self._sync_options()

    def trailing_width(self) -> int:
        return 32

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self._sync_options()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self._sync_options()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.options_button.move(self.width() - self.options_button.width() - 6, (self.height() - self.options_button.height()) // 2)

    def _show_options(self) -> bool:
        if self._hovered:
            return True
        return self._active and not self._busy

    def _sync_options(self) -> None:
        self.options_button.set_on_primary(self._active)
        self.options_button.setVisible(self._show_options())

    def base_text_color(self) -> QColor:
        return QColor(tokens.PRIMARY_TEXT if self._hovered else tokens.TEXT_BODY)

    def paint_trailing(self, painter: QPainter, area: QRectF) -> None:
        if not self._busy or self._show_options():
            return

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFFFFF" if self._active else tokens.PRIMARY))
        painter.drawEllipse(QRectF(self.width() - 26, area.center().y() - 4, 8, 8))

    def _open_options_from_button(self) -> None:
        button = self.options_button
        self.options_requested.emit(self.chat_id, button.mapToGlobal(QPoint(0, button.height())))


class SectionToggle(QAbstractButton):
    """Small caption header that opens/closes a section ("Recents ⌄")."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self._expanded = True
        self._hovered = False
        self.setFixedHeight(30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Buttons only react to Space by default; rows also take Enter.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, 30)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor(tokens.PRIMARY_TEXT if self._hovered else tokens.TEXT_MUTED)

        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        text_width = metrics.horizontalAdvance(self.text())

        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(
            QRectF(ICON_LEFT, 0, text_width + 2, self.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self.text(),
        )
        paint_icon(
            painter,
            "chevron_down" if self._expanded else "chevron_right",
            QRectF(ICON_LEFT + text_width + 6, self.height() / 2 - 7, 14, 14),
            color,
            1.8,
        )

        if self.hasFocus():
            focus = QColor(tokens.PRIMARY)
            focus.setAlpha(140)
            painter.setPen(QPen(focus, 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(4, 2, -4, -2), 8, 8)

        painter.end()
