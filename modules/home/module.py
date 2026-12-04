from __future__ import annotations

import logging

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from modules.base import ChuiModule, ModuleContext, ModulePage
from ui.components.activity_card import ListCard, ListItem
from ui.components.assistant_visual import AssistantVisual
from ui.components.command_bar import CommandBar
from ui.components.icons import IconLabel
from ui.components.section_header import SectionHeader
from ui.components.surfaces import NeuCard
from ui.components.system_card import SystemStatusCard
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens
from ui.time_format import relative_label

ACTIVITY_LIMIT = 20

# Responsive rules (logical px of the page itself, not the window).
WIDE_MIN_WIDTH = 1060      # room for main column + right rail
QUICK_4_MIN_WIDTH = 720    # quick actions / pills 4 across, else 2×2

# She stands on the command bar: her lower part tucks behind its top edge,
# so only (1 - OVERLAP) of her height needs room above the bar. She never
# hides; she only scales between these two sizes.
PORTRAIT_FULL = 290
PORTRAIT_FLOOR = 104
PORTRAIT_OVERLAP = 0.30
PORTRAIT_EDGE = 34         # distance from the bar's right edge
HERO_FULL = round(PORTRAIT_FULL * (1 - PORTRAIT_OVERLAP))
HERO_FLOOR = round(PORTRAIT_FLOOR * (1 - PORTRAIT_OVERLAP))
HERO_COMFORT = 120         # below this, quick-card descriptions give way first
RAIL_RATIO = 0.27
RAIL_MIN, RAIL_MAX = 300, 400
BOTTOM_ROW_MIN = 160
ACTIVITY_REFRESH_MS = 60_000

# Shortcut pills: prompt starters, or a module to open.
SHORTCUTS = {
    "ask": ("prefill", "Help me understand "),
    "summarize": ("prefill", "Summarize this: "),
    "write": ("prefill", "Write "),
    "open_app": ("navigate", "apps"),
}

QUICK_ACTIONS = [
    # icon, title, description, target module
    ("files", "Open Files", "Find and manage your files", "files"),
    ("notes", "Take Notes", "Capture your thoughts", "notes"),
    ("bell", "Set a Reminder", "Never miss anything", "calendar"),
    ("settings", "Control System", "Adjust system settings", "apps"),
]


class HomePage(ModulePage):
    """Home. Never scrolls as a page: the layout adapts to the window.

    * wide:   main column + right rail (System, Activity, Modules)
    * narrow: the three cards sit in a row under the main column
    * Quick Actions and shortcut pills go 4 across or 2×2
    * she stands on the command bar and scales with the free height; she
      never hides. On short windows the quick-card descriptions go first,
      then the intro line; the window's minimum height is measured from
      the layout with her at her smallest
    * the Activity and Modules cards scroll their own rows
    """

    def __init__(self, ctx: ModuleContext) -> None:
        super().__init__()
        self.setObjectName("home_page")
        self._ctx = ctx
        self._busy = False
        self._wide: bool | None = None
        self._window_mode: str | None = None
        self._relayout_pending = False
        self._fitting = False
        self._quick_columns = 0
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        self._activity_timer = QTimer(self)
        self._activity_timer.setInterval(ACTIVITY_REFRESH_MS)
        self._activity_timer.timeout.connect(self.refresh_activity)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 18, 8, 8)
        root.setSpacing(14)

        self.main_column = self._build_main_column()
        root.addWidget(self.main_column, 1)

        self.system_card = SystemStatusCard()
        self.activity_card = ListCard(
            "clock",
            "Recent Activity",
            "Nothing yet. Start a chat and it will show up here.",
        )
        self.modules_card = ListCard("tools", "Modules")

        self.right_rail = QWidget()
        self.right_rail.setObjectName("home_right_rail")
        self._rail_layout = QVBoxLayout(self.right_rail)
        self._rail_layout.setContentsMargins(0, 0, 0, 0)
        self._rail_layout.setSpacing(2)
        root.addWidget(self.right_rail)

        ctx.events.activity_logged.connect(self.refresh_activity)
        ctx.events.busy_changed.connect(self._on_busy_changed)

        self._fill_modules_card(ctx.modules)
        self.refresh_activity()
        self._apply_layout(self.width() or 1400)

    # ---------------------------------------------------------- main column

    def _build_main_column(self) -> QWidget:
        column = QWidget()
        column.setObjectName("home_main")
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.hero = self._build_hero()
        layout.addWidget(self.hero)

        self.command_bar = CommandBar()
        self.command_bar.command_submitted.connect(self._start_chat)
        for key, button in self.command_bar.shortcut_buttons.items():
            button.clicked.connect(lambda checked=False, k=key: self._run_shortcut(k))
        layout.addWidget(self.command_bar)

        # Child of the column, not the hero: it overlaps the bar, which is
        # stacked above it so the bar's edge is the crop line.
        self.portrait = AssistantVisual(column)
        self.portrait.stackUnder(self.command_bar)
        column.installEventFilter(self)

        self.quick_title = SectionHeader("bolt", "Quick Actions", icon_color="#F2994A")
        self.quick_title.setContentsMargins(12, 6, 0, 0)
        layout.addWidget(self.quick_title)

        quick = QWidget()
        quick.setObjectName("home_quick")
        # Never taller than the cards need; spare height goes elsewhere.
        quick.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._quick_layout = QGridLayout(quick)
        self._quick_layout.setContentsMargins(0, 0, 0, 0)
        self._quick_layout.setHorizontalSpacing(4)
        self._quick_layout.setVerticalSpacing(2)

        self.quick_cards: dict[str, NeuCard] = {}
        self._quick_descriptions: list[QLabel] = []
        self._descriptions_shown = True
        for icon, title, description, target in QUICK_ACTIONS:
            card = self._build_quick_card(icon, title, description)
            card.clicked.connect(lambda t=target: self._ctx.navigator.go(t))
            card.setToolTip(f"Opens {target.title()}")
            self.quick_cards[target] = card

        layout.addWidget(quick)

        self.bottom_row = QWidget()
        self.bottom_row.setObjectName("home_bottom_row")
        self._bottom_layout = QHBoxLayout(self.bottom_row)
        self._bottom_layout.setContentsMargins(0, 0, 0, 0)
        self._bottom_layout.setSpacing(4)
        layout.addWidget(self.bottom_row, 1)

        self._main_stretch = QWidget()
        self._main_stretch.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._main_stretch, 1)
        return column

    def _build_hero(self) -> QFrame:
        config = self._ctx.core.config

        hero = QFrame()
        hero.setObjectName("hero")
        hero.setFixedHeight(HERO_FULL)
        hero.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._hero_layout = QHBoxLayout(hero)
        self._hero_layout.setContentsMargins(12, 0, PORTRAIT_FULL + PORTRAIT_EDGE, 0)
        self._hero_layout.setSpacing(0)

        greeting_area = QVBoxLayout()
        greeting_area.setContentsMargins(0, 6, 0, 2)
        greeting_area.setSpacing(8)

        greeting = QLabel(f"Ufufu, {config.user_name} 🫦")
        greeting.setObjectName("greeting")
        self.greeting = greeting
        self._ctx.events.settings_changed.connect(
            lambda: greeting.setText(f"Ufufu, {self._ctx.core.config.user_name} 🫦")
        )

        self.intro = WrapLabel(
            f"I'm {config.app_name}, your com---.....hmmm.... assistant.\n"
            "What would you like to do today?"
        )
        self.intro.setObjectName("intro")

        greeting_area.addStretch(1)
        greeting_area.addWidget(greeting)
        greeting_area.addWidget(self.intro)
        greeting_area.addStretch(1)
        self._greeting_area = greeting_area

        self._hero_layout.addLayout(greeting_area, 1)
        return hero

    def _build_quick_card(self, icon: str, title: str, description: str) -> NeuCard:
        card = NeuCard(radius=tokens.RADIUS_CARD, depth=tokens.DEPTH_LOW + 1)
        card.setObjectName("quick_card")
        # Preferred (not Fixed) height: cards in a row share the tallest height.
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 14, 16)
        layout.setSpacing(6)

        badge = IconLabel(icon, 19, tokens.PRIMARY, badge=tokens.SURFACE_SOFT, badge_size=40)

        title_label = QLabel(title)
        title_label.setObjectName("quick_card_title")

        description_label = WrapLabel(description)
        description_label.setObjectName("quick_card_description")
        description_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._quick_descriptions.append(description_label)

        layout.addWidget(badge)
        layout.addSpacing(4)
        layout.addWidget(title_label)
        layout.addWidget(description_label)
        layout.addStretch(1)
        return card

    # ---------------------------------------------------------- responsive

    def set_window_mode(self, mode: str) -> None:
        """Set by the shell: "wide" keeps the right rail; "medium" and
        "narrow" move the three cards under the main column."""
        self._window_mode = mode
        self._apply_layout(self.width())
        self._fit_hero(self.height())
        self._schedule_relayout()

    def _schedule_relayout(self) -> None:
        """Re-check once the shell has finished resizing: while the sidebar
        changes width, the page briefly sees an in-between size."""
        if not self._relayout_pending:
            self._relayout_pending = True
            QTimer.singleShot(0, self._relayout)

    def _relayout(self) -> None:
        self._relayout_pending = False
        self._apply_layout(self.width())
        self._fit_hero(self.height())

    def layout_for_width(self, width: int) -> None:
        """Arrange for a page this wide (the shell measures the minimum)."""
        self._apply_layout(width)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_layout(event.size().width())
        self._fit_hero(event.size().height())
        self._schedule_relayout()

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        margins = self.layout().contentsMargins()
        spacing = self.main_column.layout().spacing()
        quick = self._quick_layout.minimumSize()
        quick.setHeight(quick.height() - self._description_extra())  # optional on short windows
        command = self.command_bar.minimumSizeHint()
        title = self.quick_title.sizeHint()

        width = max(command.width(), quick.width())
        height = HERO_FLOOR + command.height() + title.height() + quick.height() + spacing * 3

        if self._wide:
            rail = self.right_rail.minimumSizeHint()
            width += self.right_rail.width() + self.layout().spacing()
            height = max(height, rail.height())
        else:
            bottom = self.bottom_row.minimumSizeHint()
            width = max(width, bottom.width())
            height += spacing + self._bottom_row_need()

        return QSize(
            width + margins.left() + margins.right(),
            height + margins.top() + margins.bottom(),
        )

    def _apply_layout(self, width: int) -> None:
        if self._window_mode is not None:
            wide = self._window_mode == "wide"
        else:
            wide = width >= WIDE_MIN_WIDTH

        if wide != self._wide:
            self._wide = wide
            cards = (self.system_card, self.activity_card, self.modules_card)
            for card in cards:
                card.setParent(None)

            if wide:
                self._rail_layout.addWidget(self.system_card)
                self._rail_layout.addWidget(self.activity_card, 1)
                self._rail_layout.addWidget(self.modules_card, 1)
            else:
                self._bottom_layout.addWidget(self.system_card, 1, Qt.AlignmentFlag.AlignTop)
                self._bottom_layout.addWidget(self.activity_card, 1)
                self._bottom_layout.addWidget(self.modules_card, 1)

            for card in cards:
                card.show()

            self.right_rail.setVisible(wide)
            self.bottom_row.setVisible(not wide)
            self._main_stretch.setVisible(wide)
            self.bottom_row.setMinimumHeight(0 if wide else BOTTOM_ROW_MIN)
            self.main_column.layout().invalidate()
            self.layout().invalidate()
            self.updateGeometry()

        if wide:
            rail = max(RAIL_MIN, min(RAIL_MAX, int(width * RAIL_RATIO)))
            self.right_rail.setFixedWidth(rail)
            main_width = width - rail - 22
        else:
            main_width = width - 8

        columns = 4 if main_width >= QUICK_4_MIN_WIDTH else 2
        if columns != self._quick_columns:
            self._quick_columns = columns
            for index, card in enumerate(self.quick_cards.values()):
                self._quick_layout.removeWidget(card)
                self._quick_layout.addWidget(card, index // columns, index % columns)
            for column in range(4):
                self._quick_layout.setColumnStretch(column, 1 if column < columns else 0)
            self._quick_layout.invalidate()
            self.command_bar.set_shortcut_columns(columns)
            self.main_column.layout().invalidate()
            self.layout().invalidate()
            self.updateGeometry()


    def _bottom_row_need(self) -> int:
        """The bottom row's height budget. From stable parts only (not the
        row's live hint, which shifts with what it shows), so the same
        window size always gives the same layout, whatever came before."""
        return max(BOTTOM_ROW_MIN, self.system_card.sizeHint().height())

    def _tallest_description(self) -> int:
        """Height the tallest description needs at its card's current
        width. Measured from the card, not the label: hidden labels aren't
        resized, so their own width goes stale."""
        tallest = 0
        for label in self._quick_descriptions:
            card = label.parentWidget()
            margins = card.layout().contentsMargins()
            width = max(1, card.contentsRect().width() - margins.left() - margins.right())
            # Font metrics, not label.heightForWidth(): a hidden QLabel
            # answers from a stale layout.
            box = label.fontMetrics().boundingRect(
                QRect(0, 0, width, 10_000),
                int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft),
                label.text(),
            )
            need = box.height() + 4  # QLabel adds a little over the raw text box
            if label.isVisible():
                need = max(need, label.minimumHeight())  # WrapLabel's own exact pin
            tallest = max(tallest, need)
        return tallest

    def _description_extra(self) -> int:
        """Height the quick-card descriptions add (0 while hidden)."""
        if not self._quick_descriptions or not self._descriptions_shown:
            return 0
        # What the layout really added: the labels' own pinned heights.
        shown = max(label.sizeHint().height() if label.minimumHeight() <= 0 else label.minimumHeight()
                    for label in self._quick_descriptions)
        return max(0, shown) + 6  # + the card layout's spacing

    def _fit_hero(self, height: int) -> None:
        if self._fitting:
            return  # re-entered via a resize caused by the fit itself
        self._fitting = True
        try:
            self._fit_hero_now(height)
        finally:
            self._fitting = False

    def _fit_hero_now(self, height: int) -> None:
        """Share out the height. Order of giving way as the window gets
        shorter: her size, then the quick-card descriptions, then the intro
        line; the bottom row keeps its minimum. She never hides."""
        margins = self.layout().contentsMargins()
        spacing = self.main_column.layout().spacing()
        quick_bare = self._quick_layout.parentWidget().sizeHint().height() - self._description_extra()
        fixed = (
            self.command_bar.sizeHint().height()
            + self.quick_title.sizeHint().height()
            + quick_bare
            + (0 if self._wide else self._bottom_row_need())
            + spacing * 4
        )
        room = height - margins.top() - margins.bottom() - fixed
        extra = self._tallest_description() + 6

        show_descriptions = room - extra - 8 >= HERO_COMFORT  # 8 px slack: estimates run a hair short
        if show_descriptions != self._descriptions_shown:
            # Showing/hiding can resize the page and re-enter here, so the
            # state is recorded first and every label follows it.
            self._descriptions_shown = show_descriptions
            for label in self._quick_descriptions:
                label.setVisible(show_descriptions)

        hero_height = room - (extra if show_descriptions else 0)
        hero_height = max(HERO_FLOOR, min(HERO_FULL, hero_height))

        # The intro line gives way before she shrinks past her floor.
        # (Measured live: the stylesheet's fonts aren't known at build time.)
        full_greeting = self.greeting.sizeHint().height() + self.intro.sizeHint().height() + 8 + 8
        self.intro.setVisible(hero_height >= full_greeting)
        self.hero.setFixedHeight(hero_height)

        side = round(hero_height / (1 - PORTRAIT_OVERLAP))
        self.portrait.set_side(max(PORTRAIT_FLOOR, min(PORTRAIT_FULL, side)))
        # The greeting wraps before it can run under her.
        self._hero_layout.setContentsMargins(12, 0, self.portrait.width() + PORTRAIT_EDGE + 8, 0)
        self._place_portrait()

    def _place_portrait(self) -> None:
        """Right end of the command bar, her lower part behind its edge.
        Computed from the layout rules (hero is at y=0), not from live
        geometry, so it is right even before the layout has run."""
        spacing = self.main_column.layout().spacing()
        surface_top = self.command_bar.surface_rect().top()
        bar_top = self.hero.height() + spacing + surface_top
        side = self.portrait.height()
        x = self.main_column.width() - side - PORTRAIT_EDGE
        y = round(bar_top + PORTRAIT_OVERLAP * side - side)
        self.portrait.move(max(0, x), y)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == event.Type.Resize and watched is getattr(self, "main_column", None) and hasattr(self, "hero"):
            self._place_portrait()
        return super().eventFilter(watched, event)

    # ---------------------------------------------------------- live data

    def activate(self, params: dict) -> None:
        self.refresh_activity()
        self.command_bar.set_busy(self._busy)

    # Sampling follows real visibility, so it also resumes after the
    # window is minimised and restored (not only after navigation).
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh_activity()
        self.system_card.start()
        self._activity_timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        try:
            self.system_card.stop()
            self._activity_timer.stop()
        except RuntimeError:
            # At app shutdown Qt may hide this page after its timers are gone.
            pass
        super().hideEvent(event)

    def refresh_activity(self) -> None:
        try:
            rows = self._ctx.core.activity.recent(ACTIVITY_LIMIT)
        except Exception:  # noqa: BLE001 - a broken log must not break Home
            logging.getLogger("chui.home").exception("Could not read activity")
            rows = []

        self.activity_card.set_items(
            [
                ListItem(
                    icon=str(row["kind"]),
                    title=str(row["title"]),
                    detail=str(row["detail"] or ""),
                    meta=relative_label(row["created_at"]),
                )
                for row in rows
            ]
        )

    def _fill_modules_card(self, modules) -> None:
        self.modules_card.set_items(
            [
                ListItem(
                    icon=module.icon,
                    title=module.label,
                    detail="Ready" if module.is_ready else "Coming soon",
                    on_click=lambda mid=module.id: self._ctx.navigator.go(mid),
                )
                for module in modules
                # Chat lives in the sidebar (New chat + Recents), not as a module.
                if module.id not in ("home", "chat")
            ]
        )

    def _on_busy_changed(self, busy: bool) -> None:
        self._busy = busy
        self.command_bar.set_busy(busy)

    # ---------------------------------------------------------- actions

    def _start_chat(self, text: str) -> None:
        self._ctx.navigator.go("chat", new=True, text=text)

    def _run_shortcut(self, key: str) -> None:
        action, value = SHORTCUTS[key]

        if action == "navigate":
            self._ctx.navigator.go(value)
        else:
            self.command_bar.prefill(value)


class HomeModule(ChuiModule):
    id = "home"
    label = "Home"
    icon = "home"
    order = 10
    summary = "Your starting point."

    def create_page(self, ctx: ModuleContext) -> QWidget:
        return HomePage(ctx)
