from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit

from ui.components.icons import IconLabel
from ui.components.surfaces import NeuButton, NeuSurface
from ui.styles import tokens

IDLE_PLACEHOLDER = "Ask me anything...  (Ctrl+K)"
BUSY_PLACEHOLDER = "Chui-Mui is replying… you can ask again in a moment"


class GlobalCommandBar(NeuSurface):
    """The always-available "Ask me anything" bar at the top of the shell.

    Enter starts a new chat with the text. Esc clears and leaves the bar.
    Disabled while a reply is generating so a request is never dropped.
    """

    submitted = Signal(str)

    def __init__(self) -> None:
        super().__init__(radius=tokens.RADIUS_FIELD + 2, depth=tokens.DEPTH_LOW)
        self.setObjectName("top_command")
        # Lets the bar hold focus while its input is disabled.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 3, 6, 3)
        layout.setSpacing(12)

        layout.addWidget(IconLabel("sparkle", 20, tokens.PRIMARY))

        self.input = QLineEdit()
        self.input.setObjectName("top_command_input")
        self.input.setMaxLength(200_000)  # default 32,767 silently truncates pastes
        self.input.setPlaceholderText(IDLE_PLACEHOLDER)
        self.input.returnPressed.connect(self._submit)
        layout.addWidget(self.input, 1)

        self._hint = QLabel("Enter ↵")
        self._hint.setObjectName("top_command_hint")
        self._hint.hide()
        layout.addWidget(self._hint)

        self.send_button = NeuButton(icon="send", variant="ghost", icon_size=16)
        self.send_button.setObjectName("top_command_send")
        self.send_button.setFixedSize(40, 40)
        self.send_button.setToolTip("Ask in a new chat")
        self.send_button.clicked.connect(self._submit)
        layout.addWidget(self.send_button)

        self.input.textChanged.connect(self._update_hint)

    def focus_input(self) -> None:
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.input.selectAll()

    def set_busy(self, busy: bool) -> None:
        if busy and self.input.hasFocus():
            self.setFocus()

        self.input.setEnabled(not busy)
        self.send_button.setEnabled(not busy)
        self.input.setPlaceholderText(BUSY_PLACEHOLDER if busy else IDLE_PLACEHOLDER)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.input.clear()
            self.input.clearFocus()
            return
        super().keyPressEvent(event)

    def _update_hint(self, text: str) -> None:
        self._hint.setVisible(bool(text.strip()))

    def _submit(self) -> None:
        if not self.input.isEnabled():
            return

        text = self.input.text().strip()

        if text:
            self.input.clear()
            self.input.clearFocus()
            self.submitted.emit(text)
