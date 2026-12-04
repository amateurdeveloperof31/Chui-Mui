"""Small pieces of the context system's UI: the meter, the banner, the divider."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from ui.styles import tokens

BAND_COLORS = {"ok": tokens.SUCCESS, "warn": tokens.WARNING, "danger": tokens.DANGER}


class ContextMeter(QWidget):
    """A slim fill bar with the percentage of the chat's window in use."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("context_meter")
        self.setFixedSize(92, 28)
        self._percent = 0
        self._band = "ok"
        self.hide()

    def set_info(self, info) -> None:
        """``info`` is a ``ContextInfo`` (or None to hide the meter)."""
        if info is None:
            self.hide()
            return
        self._percent = info.percent
        self._band = info.band
        lines = [
            f"Context: {info.used_tokens:,} of {info.window:,} tokens ({info.percent}%)",
            "Estimated; adjusts itself after each reply.",
        ]
        if info.summarised:
            lines.append(f"Memory: {info.memory_tokens:,} tokens")
        if info.pins_tokens:
            lines.append(f"Pinned: {info.pins_tokens:,} tokens")
        if info.mode == "slots":
            filled = "●" * info.slots_used + "○" * max(0, info.slots - info.slots_used)
            lines.append(f"Memory {info.slots_used} of {info.slots} slots  {filled}")
        elif info.passes:
            lines.append(f"Summary rewritten {info.passes}×")
        self.setToolTip("\n".join(lines))
        self.show()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        track = QRectF(0, 9, self.width(), 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.SURFACE_INSET))
        painter.drawRoundedRect(track, 5, 5)

        fill = max(10.0, track.width() * self._percent / 100) if self._percent else 0
        if fill:
            painter.setBrush(QColor(BAND_COLORS.get(self._band, tokens.SUCCESS)))
            painter.drawRoundedRect(QRectF(0, 9, min(fill, track.width()), 10), 5, 5)

        font = QFont(self.font())
        font.setPixelSize(10)
        painter.setFont(font)
        painter.setPen(QColor(tokens.TEXT_SECONDARY))
        painter.drawText(QRectF(0, 20, self.width(), 8), Qt.AlignmentFlag.AlignCenter, f"{self._percent}%")
        painter.end()


class ContextPill(ContextMeter):
    """The same numbers as the meter, as a compact "Context 12%" pill for the
    chat header. Hover for the exact token counts."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("context_pill")
        self.setFixedSize(122, 30)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        body = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.SURFACE_INSET))
        painter.drawRoundedRect(body, body.height() / 2, body.height() / 2)

        painter.setBrush(QColor(BAND_COLORS.get(self._band, tokens.SUCCESS)))
        painter.drawEllipse(QRectF(13, self.height() / 2 - 4, 8, 8))

        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(tokens.TEXT_SECONDARY))
        painter.drawText(
            QRectF(28, 0, self.width() - 34, self.height()),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            f"Context {self._percent}%",
        )
        painter.end()


class ContextBanner(QFrame):
    """A slim dismissible notice with up to two actions, floating under the title bar."""

    action_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("context_banner")
        self.setStyleSheet(
            f"QFrame#context_banner {{ background: {tokens.SURFACE_BUBBLE}; border-radius: 14px;"
            f" border: 1px solid {tokens.SURFACE_SELECTED}; }}"
            f"QLabel {{ color: {tokens.TEXT_BODY}; background: transparent; border: none; }}"
            f"QPushButton {{ color: {tokens.PRIMARY_TEXT}; background: transparent; border: none;"
            f" padding: 4px 8px; font-weight: 600; }}"
        )
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(14, 6, 6, 6)
        self._layout.setSpacing(6)
        self._label = QLabel()
        self._label.setWordWrap(True)
        self._layout.addWidget(self._label, 1)
        self._buttons: list[QPushButton] = []
        self.kind = ""
        self.hide()

    def show_notice(self, kind: str, text: str, actions: list[tuple[str, str]] | None = None) -> None:
        for button in self._buttons:
            self._layout.removeWidget(button)
            button.deleteLater()
        self._buttons.clear()

        self.kind = kind
        self._label.setText(text)
        for key, label in [*(actions or []), ("dismiss", "Dismiss")]:
            button = QPushButton(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, k=key: self._clicked(k))
            self._layout.addWidget(button)
            self._buttons.append(button)
        self.show()
        self.raise_()

    def _clicked(self, key: str) -> None:
        self.hide()
        if key != "dismiss":
            self.action_clicked.emit(key)


class ChatDivider(QWidget):
    """A quiet centred line: 'Earlier messages summarised', 'Context reset', ..."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chat_divider")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 6)
        layout.setSpacing(10)
        label = QLabel(text)
        label.setStyleSheet(f"color: {tokens.TEXT_FAINT}; font-size: 12px; background: transparent;")
        for part in ("left", "label", "right"):
            if part == "label":
                layout.addWidget(label)
            else:
                rule = QFrame()
                rule.setFixedHeight(1)
                rule.setStyleSheet(f"background: {tokens.SURFACE_SELECTED}; border: none;")
                layout.addWidget(rule, 1)
