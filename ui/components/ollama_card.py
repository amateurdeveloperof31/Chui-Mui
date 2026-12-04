"""A card in the conversation that offers to turn Ollama on.

It appears when you send a message and Ollama isn't running. It asks, shows
that it is starting, then settles: on, or couldn't start (with a way to try
again). Like the action cards, its colour and icon say where it is.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.components.icons import paint_icon
from ui.components.surfaces import NeuButton
from ui.styles import tokens

MIN_WIDTH = 320
MAX_WIDTH = 560
DISC = 30

# state -> (colour, icon)
STATES = {
    "ask": (tokens.WARNING, "bell"),
    "starting": (tokens.PRIMARY, "bolt"),
    "up": (tokens.SUCCESS, "check"),
    "failed": (tokens.DANGER, "close"),
}


class OllamaCard(QWidget):
    turn_on = Signal()
    not_now = Signal()

    def __init__(self, waiting_text: str = "") -> None:
        super().__init__()
        self.setObjectName("ollama_card")
        self.state = "ask"
        self.setMinimumWidth(MIN_WIDTH)
        self.setMaximumWidth(MAX_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14 + DISC + 12, 12, 14, 12)
        outer.setSpacing(8)

        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet(f"color: {tokens.TEXT}; font-size: 14px; font-weight: 600; background: transparent;")
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet(f"color: {tokens.TEXT_MUTED}; font-size: 12px; background: transparent;")
        outer.addWidget(self.title)
        outer.addWidget(self.detail)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 2, 0, 0)
        buttons.setSpacing(8)
        self.primary_button = NeuButton("Turn it on", variant="primary")
        self.primary_button.clicked.connect(self.turn_on)
        self.secondary_button = NeuButton("Not now", variant="pill")
        self.secondary_button.clicked.connect(self.not_now)
        buttons.addWidget(self.primary_button)
        buttons.addWidget(self.secondary_button)
        buttons.addStretch(1)
        outer.addLayout(buttons)

        self.waiting_text = ""
        self.set_waiting_text(waiting_text)
        self.set_state("ask")

    # ------------------------------------------------------------ content

    def set_waiting_text(self, text: str) -> None:
        self.waiting_text = text.strip()
        if self.state == "ask":
            self._write_ask()

    def _preview(self) -> str:
        text = " ".join(self.waiting_text.split())
        return text if len(text) <= 70 else text[:67] + "…"

    def _write_ask(self) -> None:
        self.detail.setText(f"Your message is waiting: “{self._preview()}”" if self.waiting_text else "")
        self.detail.setVisible(bool(self.waiting_text))

    def set_state(self, state: str, message: str = "") -> None:
        if state not in STATES:
            state = "failed"
        self.state = state
        if state == "ask":
            self.title.setText("Ollama isn't running. Want me to turn it on?")
            self._write_ask()
            self.primary_button.setText("Turn it on")
            self.primary_button.show()
            self.secondary_button.setText("Not now")
            self.secondary_button.show()
        elif state == "starting":
            self.title.setText("Turning Ollama on…")
            self.detail.setText("Your message goes out as soon as it's ready.")
            self.detail.show()
            self.primary_button.hide()
            self.secondary_button.hide()
        elif state == "up":
            self.title.setText("Ollama is on")
            self.detail.setText("")
            self.detail.hide()
            self.primary_button.hide()
            self.secondary_button.hide()
        else:
            self.title.setText("Couldn't turn Ollama on")
            self.detail.setText(message or "Something went wrong while starting it.")
            self.detail.show()
            self.primary_button.setText("Try again")
            self.primary_button.show()
            self.secondary_button.setText("Not now")
            self.secondary_button.show()
        self.update()

    # ------------------------------------------------------------ painting

    def paintEvent(self, event) -> None:  # noqa: N802
        color = QColor(STATES[self.state][0])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.SURFACE_BUBBLE))
        painter.drawRoundedRect(rect, 16, 16)
        edge = QColor(color)
        edge.setAlpha(70)
        painter.setPen(QPen(edge, 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 16, 16)

        disc = QRectF(rect.left() + 14, rect.top() + 12, DISC, DISC)
        soft = QColor(color)
        soft.setAlpha(36)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(soft)
        painter.drawEllipse(disc)
        paint_icon(painter, STATES[self.state][1], disc.adjusted(7, 7, -7, -7), color, 2.0)
