from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from ui.components.icons import IconLabel
from ui.components.surfaces import NeuButton, NeuSurface
from ui.styles import tokens


class CommandBar(NeuSurface):
    command_submitted = Signal(str)

    def __init__(self) -> None:
        super().__init__(radius=tokens.RADIUS_PANEL, depth=tokens.DEPTH_MID)

        self.setObjectName("command_panel")
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        # Main input, pressed into the panel.
        input_frame = NeuSurface(variant="inset", radius=tokens.RADIUS_FIELD)
        input_frame.setObjectName("command_input_frame")

        input_layout = QHBoxLayout(input_frame)
        input_layout.setContentsMargins(14, 5, 6, 5)
        input_layout.setSpacing(8)

        icon = IconLabel("sparkle", 20, tokens.PRIMARY)

        self.input = QLineEdit()
        self.input.setPlaceholderText("Type your request here...")
        self.input.setObjectName("command_input")
        self.input.setMaxLength(200_000)  # default 32,767 silently truncates pastes

        self.send_button = NeuButton(icon="send", variant="primary", icon_size=18)
        self.send_button.setObjectName("command_send")
        self.send_button.setToolTip("Send")
        self.send_button.setFixedSize(52, 53)

        self.send_button.clicked.connect(self._submit)
        self.input.returnPressed.connect(self._submit)

        input_layout.addWidget(icon)
        input_layout.addWidget(self.input, 1)
        input_layout.addWidget(self.send_button)

        layout.addWidget(input_frame)

        # Shortcuts: 4 across, or 2×2 when narrow (set_shortcut_columns).
        actions = QGridLayout()
        actions.setHorizontalSpacing(10)
        actions.setVerticalSpacing(6)
        self._actions_layout = actions
        self._shortcut_columns = 4

        self.shortcut_buttons: dict[str, NeuButton] = {}

        for key, icon_name, text, tooltip in (
            (
                "ask",
                "search",
                "Look something up",
                "Ask a question. Chui-Mui answers from what its local model "
                "knows; live web search arrives with the agent tools.",
            ),
            ("summarize", "summarize", "Summarize this", "Paste text to summarize"),
            ("write", "pen", "Write something", "Draft a message, note or post"),
            ("open_app", "apps", "Open an app", "Go to Apps"),
        ):
            button = NeuButton(text, icon=icon_name, variant="pill")
            button.setObjectName("quick_action")
            button.setToolTip(tooltip)
            actions.addWidget(button, 0, len(self.shortcut_buttons))
            self.shortcut_buttons[key] = button

        layout.addLayout(actions)

    def set_shortcut_columns(self, columns: int) -> None:
        columns = 2 if columns <= 2 else 4
        if columns == self._shortcut_columns:
            return

        self._shortcut_columns = columns
        for index, button in enumerate(self.shortcut_buttons.values()):
            self._actions_layout.removeWidget(button)
            self._actions_layout.addWidget(button, index // columns, index % columns)

        for column in range(4):
            self._actions_layout.setColumnStretch(column, 1 if column < columns else 0)
        self._actions_layout.invalidate()
        self.layout().invalidate()
        self.updateGeometry()

    def prefill(self, text: str) -> None:
        """Put a prompt starter in the input and place the cursor after it."""
        self.input.setText(text)
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)
        self.input.end(False)

    def focus_input(self) -> None:
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def set_busy(self, busy: bool) -> None:
        if busy and self.input.hasFocus():
            self.setFocus()

        self.input.setEnabled(not busy)
        self.send_button.setEnabled(not busy)
        self.input.setPlaceholderText(
            "Chui-Mui is replying… one moment"
            if busy
            else "Type your request here..."
        )

    def _submit(self) -> None:
        if not self.input.isEnabled():
            return

        text = self.input.text().strip()

        if not text:
            return

        self.command_submitted.emit(text)
        self.input.clear()
