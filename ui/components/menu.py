"""Chui-Mui's own popup menu.

Qt's QMenu sits in a native window: on Windows that window has a square
backing and a hard square shadow behind the rounded corners. This menu
is a translucent frameless popup that paints its own rounded panel and
soft shadow, so there is nothing behind the corners, and it matches the
sidebar's rows (same height, font, hover pill).

Items are addressed by ``key``; ``exec`` returns the chosen key or None.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEventLoop, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QVBoxLayout, QWidget

from ui.components.icons import paint_icon
from ui.components.surfaces import NeuSurface
from ui.styles import tokens

ROW_HEIGHT = 40
MENU_MIN_WIDTH = 190
PADDING = 8
RADIUS = 12


@dataclass
class MenuItem:
    key: object
    text: str
    icon: str | None = None
    danger: bool = False
    enabled: bool = True
    checked: bool = False


class _Row(QAbstractButton):
    def __init__(self, item: MenuItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self._current = False
        self.setText(item.text)
        self.setEnabled(item.enabled)
        self.setFixedHeight(ROW_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor if item.enabled else Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)

    def set_current(self, current: bool) -> None:
        if current != self._current:
            self._current = current
            self.update()

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(15)
        return font

    def sizeHint(self) -> QSize:  # noqa: N802
        metrics = QFontMetrics(self._font())
        return QSize(46 + metrics.horizontalAdvance(self.text()) + 22, ROW_HEIGHT)

    def enterEvent(self, event) -> None:  # noqa: N802
        menu = self.window()
        if isinstance(menu, ChuiMenu) and self.item.enabled:
            menu.set_current_row(self)
        super().enterEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        area = QRectF(self.rect()).adjusted(0, 1, 0, -1)
        item = self.item

        if self._current and item.enabled:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.SURFACE_SELECTED))
            painter.drawRoundedRect(area, RADIUS, RADIUS)

        if not item.enabled:
            color = QColor(tokens.TEXT_FAINT)
        elif item.danger:
            color = QColor(tokens.DANGER)
        else:
            color = QColor(tokens.TEXT)

        if item.icon:
            icon_color = color if item.danger or not item.enabled else QColor("#5C79A0")
            paint_icon(painter, item.icon, QRectF(14, area.center().y() - 8, 16, 16), icon_color, 1.8)

        font = self._font()
        painter.setFont(font)
        painter.setPen(color)
        right = self.width() - (40 if item.checked else 16)
        painter.drawText(
            QRectF(42, area.top(), max(0, right - 42), area.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            QFontMetrics(font).elidedText(item.text, Qt.TextElideMode.ElideRight, int(max(0, right - 42))),
        )

        if item.checked:
            paint_icon(painter, "check", QRectF(self.width() - 32, area.center().y() - 8, 16, 16), QColor(tokens.PRIMARY), 2.0)
        painter.end()


class ChuiMenu(QWidget):
    """A themed popup. Up/Down move, Enter chooses, Esc or a click outside closes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chui_menu")
        self.setWindowFlags(
            Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._panel = NeuSurface(self, radius=16, depth=tokens.DEPTH_LOW)
        self._panel.setObjectName("chui_menu_panel")
        outer.addWidget(self._panel)

        self._layout = QVBoxLayout(self._panel)
        left, top, right, bottom = self._panel._shadow_extent()
        self._layout.setContentsMargins(left + PADDING, top + PADDING, right + PADDING, bottom + PADDING)
        self._layout.setSpacing(2)

        self._rows: list[_Row] = []
        self._current: _Row | None = None
        self._chosen: object = None
        self._loop: QEventLoop | None = None

    # ---------------------------------------------------------- building

    def add_item(
        self,
        text: str,
        *,
        key: object = None,
        icon: str | None = None,
        danger: bool = False,
        enabled: bool = True,
        checked: bool = False,
    ) -> MenuItem:
        item = MenuItem(key if key is not None else text, text, icon, danger, enabled, checked)
        row = _Row(item, self._panel)
        row.clicked.connect(lambda checked=False, r=row: self._choose(r))
        self._layout.addWidget(row)
        self._rows.append(row)
        return item

    def add_separator(self) -> None:
        line = QFrame(self._panel)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {tokens.SURFACE_SELECTED}; border: none; margin: 4px 10px;")
        self._layout.addWidget(line)

    def item_texts(self) -> list[str]:
        return [row.item.text for row in self._rows]

    def items(self) -> list[MenuItem]:
        return [row.item for row in self._rows]

    # ---------------------------------------------------------- behaviour

    def set_current_row(self, row: _Row | None) -> None:
        if self._current is not None:
            self._current.set_current(False)
        self._current = row
        if row is not None:
            row.set_current(True)

    def _move(self, step: int) -> None:
        enabled = [r for r in self._rows if r.item.enabled]
        if not enabled:
            return
        if self._current in enabled:
            index = (enabled.index(self._current) + step) % len(enabled)
        else:
            index = 0 if step > 0 else len(enabled) - 1
        self.set_current_row(enabled[index])

    def _choose(self, row: _Row) -> None:
        if not row.item.enabled:
            return
        self._chosen = row.item.key
        self.close()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Down:
            self._move(1)
        elif key == Qt.Key.Key_Up:
            self._move(-1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self._current is not None:
                self._choose(self._current)
        elif key == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if self._loop is not None:
            self._loop.quit()

    def exec(self, global_pos: QPoint):
        """Show at ``global_pos`` (kept fully on screen); returns the chosen key or None."""
        self._chosen = None
        margins = self._panel.contentsMargins()
        self.setMinimumWidth(MENU_MIN_WIDTH + margins.left() + margins.right() + 2 * PADDING)
        self.adjustSize()

        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        x, y = global_pos.x(), global_pos.y()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() + 1 - self.width()))
            if y + self.height() > area.bottom() + 1:  # no room below: open upwards
                y = global_pos.y() - self.height()
            y = max(area.top(), min(y, area.bottom() + 1 - self.height()))
        self.move(x, y)

        loop = QEventLoop(self)
        self._loop = loop
        self.show()
        self.setFocus()
        loop.exec()
        self._loop = None
        return self._chosen


def chat_options_menu(
    parent: QWidget | None, *, can_delete: bool = True, context_actions: bool = False, can_change: bool = True
) -> ChuiMenu:
    """Rename / Delete: the one menu used by the sidebar rows and the title bar.

    The title bar adds the context actions (reset, continue in a new chat).
    """
    menu = ChuiMenu(parent)
    menu.setObjectName("chat_options_menu")
    menu.add_item("Rename", key="rename", icon="edit")
    if context_actions:
        menu.add_item("Reset context", key="reset", icon="clock", enabled=can_change)
        menu.add_item("Pinned facts…", key="pins", icon="notes", enabled=can_change)
        menu.add_item("Continue in a new chat", key="continue", icon="plus", enabled=can_change)
    menu.add_item(
        "Delete" if can_delete else "Delete (replying…)",
        key="delete",
        icon="trash",
        danger=True,
        enabled=can_delete,
    )
    return menu
