from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.services.chat_repository import ChatRepository
from ui.components.chat_row import ChatRow
from ui.components.icons import IconLabel
from ui.components.surfaces import NeuButton, NeuSurface
from ui.styles import tokens
from ui.time_format import short_label


class ConversationPanel(NeuSurface):
    """Full conversation list for the Chat module: search, select, manage."""

    chat_selected = Signal(int)
    new_chat_requested = Signal()
    rename_requested = Signal(int)
    delete_requested = Signal(int)

    def __init__(self, repository: ChatRepository) -> None:
        super().__init__(radius=tokens.RADIUS_PANEL, depth=tokens.DEPTH_MID)
        self.setObjectName("conversation_panel")
        self.setFixedWidth(300)

        self._repository = repository
        self._rows: dict[int, ChatRow] = {}
        self._current: int | None = None
        self._busy_chat: int | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Conversations")
        title.setObjectName("panel_title")

        new_button = NeuButton(icon="plus", variant="icon", icon_size=14)
        new_button.setObjectName("conversation_new_button")
        new_button.setFixedSize(36, 37)
        new_button.setToolTip("New chat")
        new_button.clicked.connect(self.new_chat_requested.emit)

        header.addWidget(title)
        header.addStretch()
        header.addWidget(new_button)
        layout.addLayout(header)

        search_frame = NeuSurface(variant="inset", radius=16)
        search_layout = QHBoxLayout(search_frame)
        search_layout.setContentsMargins(12, 2, 8, 2)
        search_layout.setSpacing(6)

        search_layout.addWidget(IconLabel("search", 15, tokens.TEXT_MUTED))

        self.search = QLineEdit()
        self.search.setObjectName("conversation_search")
        self.search.setPlaceholderText("Search chats")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        search_layout.addWidget(self.search, 1)

        layout.addWidget(search_frame)

        scroll = QScrollArea()
        scroll.setObjectName("conversation_scroll")
        scroll.viewport().setObjectName("conversation_viewport")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._list = QWidget()
        self._list.setObjectName("conversation_list")
        self._list_layout = QVBoxLayout(self._list)
        self._list_layout.setContentsMargins(0, 0, 4, 0)
        self._list_layout.setSpacing(3)

        self._empty = QLabel("No chats yet.\nStart one with the + button.")
        self._empty.setObjectName("conversation_empty")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._list_layout.addWidget(self._empty)
        self._list_layout.addStretch(1)

        scroll.setWidget(self._list)
        layout.addWidget(scroll, 1)

        self.refresh()

    # ---------------------------------------------------------- API

    def refresh(self) -> None:
        for row in self._rows.values():
            self._list_layout.removeWidget(row)
            row.hide()
            row.deleteLater()

        self._rows.clear()

        for chat in self._repository.list_chats():
            chat_id = int(chat["id"])
            row = ChatRow(chat_id, str(chat["title"]), short_label(chat["updated_at"]))
            row.setChecked(chat_id == self._current)
            row.set_busy(chat_id == self._busy_chat)
            row.clicked.connect(lambda checked=False, cid=chat_id: self.chat_selected.emit(cid))
            row.context_menu_requested.connect(
                lambda pos, cid=chat_id: self._show_menu(cid, pos)
            )
            self._rows[chat_id] = row
            self._list_layout.insertWidget(self._list_layout.count() - 1, row)

        self._apply_filter(self.search.text())

    def set_current(self, chat_id: int | None) -> None:
        self._current = chat_id

        for cid, row in self._rows.items():
            row.setChecked(cid == chat_id)

    def set_busy_chat(self, chat_id: int | None) -> None:
        self._busy_chat = chat_id

        for cid, row in self._rows.items():
            row.set_busy(cid == chat_id)

    # ---------------------------------------------------------- internals

    def _apply_filter(self, text: str) -> None:
        needle = " ".join(str(text or "").split()).casefold()
        visible = 0

        for row in self._rows.values():
            match = not needle or needle in row.text().casefold()
            row.setVisible(match)
            visible += int(match)

        if not self._rows:
            self._empty.setText("No chats yet.\nStart one with the + button.")
        else:
            self._empty.setText("No chats match your search.")

        self._empty.setVisible(visible == 0)

    def _show_menu(self, chat_id: int, global_pos: QPoint) -> None:
        menu = QMenu(self)
        rename = menu.addAction("Rename")
        delete = menu.addAction("Delete")

        if chat_id == self._busy_chat:
            delete.setEnabled(False)
            delete.setText("Delete (replying…)")

        chosen = menu.exec(global_pos)
        menu.deleteLater()

        if chosen is rename:
            self.rename_requested.emit(chat_id)
        elif chosen is delete:
            self.delete_requested.emit(chat_id)
