from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from ui.styles import tokens


class ChatRow(QAbstractButton):
    """A painted, checkable conversation row: elided title + optional date.

    Painting the text directly means long titles always elide cleanly to
    the available width instead of being clipped.
    """

    context_menu_requested = Signal(object)  # QPoint (global)

    def __init__(
        self,
        chat_id: int,
        title: str,
        meta: str = "",
        *,
        compact: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.chat_id = chat_id
        self._meta = meta
        self._compact = compact
        self._hovered = False
        self._busy = False

        self.setText(title)
        self.setToolTip(title)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.context_menu_requested.emit(self.mapToGlobal(pos))
        )

    def set_meta(self, meta: str) -> None:
        self._meta = meta
        self.update()

    def set_busy(self, busy: bool) -> None:
        """Show a small dot while Chui-Mui is replying in this chat."""
        self._busy = bool(busy)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, 36 if self._compact else 44)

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
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        if self.isChecked():
            background = QColor(tokens.SURFACE_SELECTED)
            title_color = QColor(tokens.PRIMARY_TEXT)
        elif self._hovered:
            background = QColor(tokens.SURFACE_INSET)
            title_color = QColor(tokens.PRIMARY_TEXT)
        else:
            background = None
            title_color = QColor(tokens.TEXT_BODY)

        if background is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(background)
            painter.drawRoundedRect(area, 12, 12)

        if self.hasFocus():
            focus = QColor(tokens.PRIMARY)
            focus.setAlpha(130)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(focus)
            painter.drawRoundedRect(area, 12, 12)

        left = area.left() + 12
        right = area.right() - 12

        if self._busy:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.PRIMARY))
            painter.drawEllipse(QRectF(right - 7, area.center().y() - 3.5, 7, 7))
            right -= 14

        meta_font = QFont(self.font())

        # The stylesheet sets pixel sizes, for which pointSizeF() is -1.
        if meta_font.pixelSize() > 0:
            meta_font.setPixelSize(max(9, meta_font.pixelSize() - 2))
        else:
            meta_font.setPointSizeF(max(7.0, meta_font.pointSizeF() - 2))

        if self._meta:
            meta_metrics = QFontMetrics(meta_font)
            meta_width = meta_metrics.horizontalAdvance(self._meta)
            painter.setFont(meta_font)
            painter.setPen(QColor(tokens.TEXT_FAINT))
            painter.drawText(
                QRectF(right - meta_width, area.top(), meta_width, area.height()),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                self._meta,
            )
            right -= meta_width + 10

        title_font = QFont(self.font())
        title_font.setWeight(QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Normal)
        metrics = QFontMetrics(title_font)
        available = max(0, int(right - left))
        elided = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, available)

        painter.setFont(title_font)
        painter.setPen(title_color)
        painter.drawText(
            QRectF(left, area.top(), available, area.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elided,
        )
        painter.end()
