from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ui.components.icons import IconLabel
from ui.components.section_header import SectionHeader
from ui.components.surfaces import NeuCard, NeuSurface
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens


@dataclass(frozen=True)
class ListItem:
    icon: str
    title: str
    detail: str = ""
    meta: str = ""
    on_click: Callable[[], None] | None = None


class ListCard(NeuSurface):
    """A titled card holding a list of rows; rows can be clickable.

    Used for Recent Activity and Modules on Home. The card takes whatever
    height the page gives it and scrolls its own rows when they don't
    fit; the header stays in place. ``set_items`` replaces the rows; an
    empty list shows ``empty_text``.
    """

    MIN_VISIBLE_HEIGHT = 96  # header + about one row

    def __init__(self, icon: str, title: str, empty_text: str = "Nothing here yet.") -> None:
        super().__init__(radius=tokens.RADIUS_CARD, depth=tokens.DEPTH_MID)
        self.setObjectName("activity_card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 10, 12)
        layout.setSpacing(6)
        layout.addWidget(SectionHeader(icon, title, level="panel"))

        self.scroll = QScrollArea()
        self.scroll.setObjectName("card_scroll")
        self.scroll.viewport().setObjectName("card_scroll_viewport")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(48)

        body = QWidget()
        body.setObjectName("card_body")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 6, 0)
        body_layout.setSpacing(0)

        self._rows_layout = QVBoxLayout()
        self._rows_layout.setSpacing(0)
        body_layout.addLayout(self._rows_layout)

        self._empty = WrapLabel(empty_text)
        self._empty.setObjectName("activity_empty")
        body_layout.addWidget(self._empty)
        body_layout.addStretch(1)

        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)

        self._row_widgets: list[QWidget] = []

    def set_items(self, items: list[ListItem]) -> None:
        for widget in self._row_widgets:
            self._rows_layout.removeWidget(widget)
            widget.hide()
            widget.deleteLater()

        self._row_widgets.clear()

        for item in items:
            row = self._build_row(item)
            self._rows_layout.addWidget(row)
            self._row_widgets.append(row)

        self._empty.setVisible(not items)

    def row_count(self) -> int:
        return len(self._row_widgets)

    @staticmethod
    def _build_row(item: ListItem) -> QWidget:
        if item.on_click is not None:
            row = NeuCard(variant="flat", radius=12, fill=tokens.SURFACE)
            row.setToolTip(f"Open {item.title}")
            row.clicked.connect(item.on_click)
        else:
            row = QWidget()

        row.setObjectName("activity_row")

        layout = QHBoxLayout(row)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(10)

        layout.addWidget(
            IconLabel(item.icon, 15, tokens.PRIMARY, badge=tokens.SURFACE_SOFT, badge_size=30),
            0,
            Qt.AlignmentFlag.AlignTop,
        )

        text = QVBoxLayout()
        text.setSpacing(1)

        name = WrapLabel(item.title)
        name.setObjectName("activity_name")
        text.addWidget(name)

        if item.detail:
            detail = WrapLabel(item.detail)
            detail.setObjectName("activity_time")
            text.addWidget(detail)

        layout.addLayout(text, 1)

        if item.meta:
            meta = QLabel(item.meta)
            meta.setObjectName("activity_meta")
            meta.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            layout.addWidget(meta)

        return row
