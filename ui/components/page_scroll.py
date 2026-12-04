"""Edge-to-edge page scroller.

The scroll area itself runs to the window's top, right and bottom edges
(and the sidebar on the left); the padding lives inside the content, so
nothing gets cut off by an app margin before it reaches the screen edge.
The top inset leaves room for the floating top bar.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

PAGE_TOP_INSET = 88      # floating top bar + breathing room
PAGE_SIDE_PADDING = 32
PAGE_BOTTOM_PADDING = 32


class PageScroll(QScrollArea):
    def __init__(self, parent: QWidget | None = None, *, top_inset: int = PAGE_TOP_INSET) -> None:
        super().__init__(parent)
        self.setObjectName("page_scroll")
        self.setProperty("page_scroll", True)
        self.viewport().setObjectName("page_scroll_viewport")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.content = QWidget()
        self.content.setObjectName("workspace")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(
            PAGE_SIDE_PADDING, top_inset, PAGE_SIDE_PADDING, PAGE_BOTTOM_PADDING
        )
        self.setWidget(self.content)
