"""The pinned-facts panel: add, edit and remove, in a scrollable list."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from app.core.errors import ContextError
from ui.components import dialogs
from ui.components.dialogs import ChuiDialog
from ui.components.surfaces import NeuButton, NeuSurface
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens


class PinsDialog(ChuiDialog):
    """``engine`` supplies list_pins / add_pin / edit_pin / remove_pin."""

    def __init__(self, parent: QWidget | None, engine, chat_id: int) -> None:
        super().__init__(
            parent,
            title="Pinned facts",
            message="Chui-Mui keeps these in mind for this whole chat, even after older messages are summarised.",
            icon="notes",
            accept_text="Done",
            reject_text=None,
        )
        self._engine = engine
        self._chat_id = chat_id

        panel = self.findChild(NeuSurface, "dialog_panel")
        layout: QVBoxLayout = panel.layout()
        insert_at = layout.count() - 1          # just above the button row

        add_row = QHBoxLayout()
        field = NeuSurface(variant="inset", radius=16)
        field_layout = QHBoxLayout(field)
        field_layout.setContentsMargins(14, 2, 10, 2)
        self.new_input = QLineEdit()
        self.new_input.setObjectName("dialog_input")
        self.new_input.setPlaceholderText("Pin something new…")
        self.new_input.returnPressed.connect(self._add)
        field_layout.addWidget(self.new_input)
        add_row.addWidget(field, 1)
        self.add_button = NeuButton("Pin", variant="pill")
        self.add_button.setObjectName("pins_add")
        self.add_button.clicked.connect(self._add)
        add_row.addWidget(self.add_button)
        layout.insertLayout(insert_at, add_row)

        self.error_label = WrapLabel("")
        self.error_label.setObjectName("dialog_detail")
        self.error_label.setStyleSheet(f"color: {tokens.DANGER};")
        self.error_label.hide()
        layout.insertWidget(insert_at + 1, self.error_label)

        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(8)
        scroll = QScrollArea()
        scroll.setObjectName("pins_scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedHeight(220)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        scroll.setWidget(self.list_host)
        layout.insertWidget(insert_at + 2, scroll)

        self.new_input.setFocus()
        self._reload()

    # ------------------------------------------------------------ rows

    def _reload(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

        pins = self._engine.list_pins(self._chat_id)
        if not pins:
            empty = QLabel("Nothing pinned yet.")
            empty.setObjectName("dialog_detail")
            self.list_layout.addWidget(empty)

        for pin_id, text in pins:
            self.list_layout.addWidget(self._row(pin_id, text))
        self.list_layout.addStretch(1)

    def _row(self, pin_id: int, text: str) -> QWidget:
        row = QWidget()
        row.setObjectName(f"pin_row_{pin_id}")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)

        label = WrapLabel(text)
        label.setObjectName("dialog_message")
        row_layout.addWidget(label, 1)

        edit = NeuButton("Edit", variant="pill")
        edit.setObjectName(f"pin_edit_{pin_id}")
        edit.clicked.connect(lambda _=False, i=pin_id, t=text: self._edit(i, t))
        remove = NeuButton("Remove", variant="pill")
        remove.setObjectName(f"pin_remove_{pin_id}")
        remove.clicked.connect(lambda _=False, i=pin_id: self._remove(i))
        row_layout.addWidget(edit)
        row_layout.addWidget(remove)
        return row

    # ------------------------------------------------------------ actions

    def _fail(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    def _add(self) -> None:
        text = self.new_input.text().strip()
        if not text:
            return
        try:
            self._engine.add_pin(self._chat_id, text)
        except ContextError as error:
            self._fail(str(error))
            return
        self._fail("")
        self.new_input.clear()
        self._reload()

    def _edit(self, pin_id: int, current: str) -> None:
        text, accepted = self.ask_edit(current)
        if not accepted:
            return
        try:
            self._engine.edit_pin(self._chat_id, pin_id, text)
        except ContextError as error:
            self._fail(str(error))
            return
        self._fail("")
        self._reload()

    def ask_edit(self, current: str) -> tuple[str, bool]:
        return dialogs.ask_text(self, "Edit pinned fact", "Pinned fact", current)

    def _remove(self, pin_id: int) -> None:
        self._engine.remove_pin(pin_id)
        self._fail("")
        self._reload()
