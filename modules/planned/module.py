from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from modules.base import ChuiModule, ModuleContext, ModulePage
from ui.components.icons import IconLabel
from ui.components.surfaces import NeuButton, NeuSurface
from ui.components.page_scroll import PageScroll
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens

CARD_MAX_WIDTH = 680
CARD_MIN_WIDTH = 460


class ComingSoonPage(ModulePage):
    """An honest placeholder for a module that is not built yet."""

    def __init__(self, module: "PlannedModule", ctx: ModuleContext) -> None:
        super().__init__()
        self.setObjectName("coming_soon_page")

        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll()
        page.addWidget(self.scroll)

        outer = self.scroll.content_layout
        outer.addStretch(1)

        card = NeuSurface(radius=tokens.RADIUS_PANEL, depth=tokens.DEPTH_MID)
        card.setObjectName("coming_soon_card")
        card.setMinimumWidth(CARD_MIN_WIDTH)
        card.setMaximumWidth(CARD_MAX_WIDTH)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(48, 36, 48, 36)
        layout.setSpacing(14)

        icon = IconLabel(
            module.icon,
            30,
            tokens.PRIMARY,
            badge=tokens.SURFACE_SOFT,
            badge_size=64,
            stroke=1.9,
        )

        title = QLabel(module.label)
        title.setObjectName("coming_soon_title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        badge = QLabel("Coming soon")
        badge.setObjectName("coming_soon_badge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        summary = WrapLabel(module.summary)
        summary.setObjectName("coming_soon_text")
        summary.setAlignment(Qt.AlignmentFlag.AlignCenter)

        chat_button = NeuButton("Ask Chui-Mui in Chat", icon="chat", variant="pill")
        chat_button.clicked.connect(lambda: ctx.navigator.go("chat", new=True))

        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(4)
        layout.addWidget(title)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(summary)
        layout.addSpacing(6)
        layout.addWidget(chat_button, 0, Qt.AlignmentFlag.AlignHCenter)

        # Centred with stretches, not an alignment flag: an aligned widget is
        # sized from its size hint and its wrapped text gets clipped.
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(card, 4)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)


class PlannedModule(ChuiModule):
    status = "planned"

    def __init__(self, module_id: str, label: str, icon: str, order: int, summary: str) -> None:
        self.id = module_id
        self.label = label
        self.icon = icon
        self.order = order
        self.summary = summary

    def create_page(self, ctx: ModuleContext) -> QWidget:
        return ComingSoonPage(self, ctx)


def planned_modules() -> list[PlannedModule]:
    return [
        PlannedModule(
            "files", "Files", "files", 30,
            "Find, open, organise and summarise files in the folders you allow "
            "Chui-Mui to see.",
        ),
        PlannedModule(
            "productivity", "Productivity", "bolt", 50,
            "Focus timers, routines and small automations for your day.",
        ),
        PlannedModule(
            "calendar", "Calendar", "calendar", 60,
            "Reminders and events Chui-Mui can set for you and remind you about.",
        ),
        PlannedModule(
            "notes", "Notes", "notes", 70,
            "Quick notes you can write yourself or ask Chui-Mui to capture from "
            "a conversation.",
        ),
    ]
