"""The chat's title bar.

A raised bar docked to the page's top and right edges. Its shadow falls
downwards and a light highlight runs along its bottom edge, the same
treatment as the sidebar's right edge, and it continues the sidebar's
surface (the sidebar draws the other half of the joint), so the two read
as one L-shaped piece rather than a strip laid over the chat.
"""

from __future__ import annotations

import html

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.components.context_ui import ContextPill
from ui.components.surfaces import JOINT_SHADOW, NeuButton, _rgba
from ui.styles import tokens

TITLE_BAR_HEIGHT = 72     # lines the title up with the sidebar's brand row
SHADOW_STEPS = 10


class BarShadow(QWidget):
    """The soft shadow under the bar. Never takes mouse input."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chat_bar_shadow")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_rgba(tokens.SHADOW_DARK, 120 / SHADOW_STEPS))
        shape = QPainterPath()
        shape.addRect(QRectF(0, -JOINT_SHADOW - 2, self.width(), JOINT_SHADOW + 2))
        for i in range(SHADOW_STEPS):
            painter.drawPath(shape.translated(0, JOINT_SHADOW * (i + 1) / SHADOW_STEPS))
        painter.end()


class ChatTitleBar(QWidget):
    options_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chat_title_bar")
        self.wheel_target = None
        self._full_title = "New Chat"

        layout = QHBoxLayout(self)
        layout.setContentsMargins(28, 0, 20, 0)
        layout.setSpacing(12)

        # Title with the Ollama status line under it.
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(1)
        left.addStretch(1)

        self.title = QLabel("New Chat")
        self.title.setObjectName("chat_title")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        left.addWidget(self.title)

        self.status_line = QLabel("")
        self.status_line.setObjectName("chat_status_line")
        self.status_line.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_line.setTextFormat(Qt.TextFormat.RichText)
        self.status_line.hide()
        left.addWidget(self.status_line)
        left.addStretch(1)
        layout.addLayout(left, 1)

        self.meter = ContextPill()
        layout.addWidget(self.meter, 0, Qt.AlignmentFlag.AlignVCenter)

        self.options_button = NeuButton(icon="dots", variant="ghost", icon_size=20)
        self.options_button.setObjectName("chat_options_button")
        self.options_button.setFixedSize(44, 44)
        self.options_button.setToolTip("Chat options")
        self.options_button.clicked.connect(self.options_clicked)
        layout.addWidget(self.options_button)

        self.setFixedHeight(TITLE_BAR_HEIGHT)

    # ------------------------------------------------------------ title

    def set_title(self, title: str) -> None:
        self._full_title = title
        self._elide()

    STATUS_DOT = {"ok": tokens.SUCCESS, "warn": tokens.WARNING, "off": tokens.DANGER}

    def set_status(self, kind: str, text: str, tooltip: str = "") -> None:
        """The line under the title, e.g. "● Ollama online · gemma". ``kind`` is
        ok / warn / off and only picks the dot colour; the words carry the meaning."""
        if not text:
            self.status_line.hide()
            return
        dot = self.STATUS_DOT.get(kind, tokens.TEXT_SECONDARY)
        self.status_line.setText(f'<span style="color:{dot};">●</span>&nbsp;&nbsp;{html.escape(text)}')
        self.status_line.setToolTip(tooltip)
        self.status_line.show()

    def full_title(self) -> str:
        return self._full_title

    def set_options_enabled(self, enabled: bool) -> None:
        self.options_button.setEnabled(enabled)
        self.options_button.setVisible(enabled)
        self._elide()

    def _elide(self) -> None:
        width = max(40, self.title.width())
        text = self.title.fontMetrics().elidedText(self._full_title, Qt.TextElideMode.ElideRight, width)
        self.title.setText(text)
        self.title.setToolTip(self._full_title if text != self._full_title else "")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._elide()

    # ------------------------------------------------------------ input

    def wheelEvent(self, event) -> None:  # noqa: N802
        # The wheel scrolls the messages beneath the bar.
        if self.wheel_target is not None:
            self.wheel_target.setValue(self.wheel_target.value() - event.angleDelta().y() // 2)
            event.accept()
        else:
            super().wheelEvent(event)

    # ------------------------------------------------------------ paint

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(tokens.SURFACE))

        line = QPainterPath()
        line.moveTo(QPointF(0, self.height() - 0.5))
        line.lineTo(QPointF(self.width(), self.height() - 0.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(*tokens.HIGHLIGHT_EDGE), 1.2))
        painter.drawPath(line)
        painter.end()
