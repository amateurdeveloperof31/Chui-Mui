"""The sidebar: New chat, a compact menu, Recents, and a status footer.

Layout (top to bottom):
    brand
    + New chat
    pinned menu items (Home, Notes, Files)
    (current hidden module, while More is closed)
    More ⌄            → slides open the other modules
    Recents ⌄    🔍   → every chat, newest first (the list scrolls)
      [search]        → slides open under the header; searching shows
                        one flat list of every matching chat
    ── footer: status well + Settings gear

The panel is docked to the window's left, top and bottom edges. The
middle part scrolls when the window is short, so rows are never
squeezed, with a fade at the bottom when more is below. "Where you are"
is always visible: if the open page or chat is inside a closed section,
it is shown on its own, above the More button or just below Recents.

Compact mode is an icon rail: every module is an icon, Recents is a
popup menu, and the status sits above the gear. The shell switches to it
on narrow windows; the « button switches to it by choice.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QRect, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from modules.base import ModuleContext
from modules.registry import ModuleRegistry
from ui.components.fade_overlay import FadeOverlay
from ui.components.icons import IconLabel
from ui.components.menu import ChuiMenu, chat_options_menu
from ui.components.nav_row import ChatNavRow, NavRow, SectionToggle
from ui.components.slide_pill import SlidePill
from ui.components.slide_section import SlideSection
from ui.components.surfaces import DockedPanel, NeuButton, NeuSurface
from ui.shell.motion import MODE_MS, animations_enabled
from ui.shell.ui_state import UiState
from ui.styles import tokens
from ui.time_format import short_label

PINNED_MODULES = ("home", "notes", "files")
NOT_IN_MENU = {"chat", "settings"}  # chat → New chat + Recents; settings → gear
RAIL_MENU_LIMIT = 15
COMPACT_WIDTH = 76          # visible rail width (the shadow is extra)
BOTTOM_FADE_HEIGHT = 40
FADE_PHASE = 0.38           # share of the collapse/expand sequence spent fading text

STATE_MORE = "sidebar/more_expanded"
STATE_RECENTS = "sidebar/recents_expanded"
STATE_COLLAPSED = "sidebar/collapsed"


def _vbox(spacing: int = 2) -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    widget.setObjectName("sidebar_group")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    return widget, layout


def _clear(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


class Sidebar(DockedPanel):
    collapse_changed = Signal(bool)  # the user pressed « / »

    def __init__(self, registry: ModuleRegistry, ctx: ModuleContext) -> None:
        super().__init__(radius=tokens.RADIUS_PANEL, depth=tokens.DEPTH_HIGH)
        self.setObjectName("sidebar")

        self._ctx = ctx
        self._state = UiState(ctx.core.config.data_dir)

        self._current_module = ""
        self._current_chat_id: int | None = None
        self._busy_chat_id: int | None = None

        self._menu_rows: dict[str, NavRow] = {}
        self._extra_ids: list[str] = []
        self._chat_rows: dict[int, ChatNavRow] = {}
        self._refresh_pending = False
        self._compact = False
        self._collapsed = self._state.flag(STATE_COLLAPSED, False)
        self._search_saved: bool | None = None  # Recents' open state before a search

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 20, 14, 14)
        root.setSpacing(10)
        self._root = root

        root.addWidget(self._build_brand())

        scroll = QScrollArea()
        self.scroll = scroll
        scroll.setObjectName("sidebar_scroll")
        scroll.viewport().setObjectName("sidebar_viewport")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # rows take focus, not the scroller

        body = QWidget()
        body.setObjectName("sidebar_body")
        self._body = body
        self._body_layout = QVBoxLayout(body)
        self._body_layout.setContentsMargins(0, 0, 4, 0)
        self._body_layout.setSpacing(2)

        # The selection highlight: one pill behind the rows (created first,
        # so it stays at the bottom of the stack).
        self._pill = SlidePill(body, self._row_rect, self._layout_busy)
        body.installEventFilter(self)

        self._build_menu(registry)
        self._build_rail_recents()
        self._body_layout.addSpacing(12)
        self._build_recents()
        self._body_layout.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        root.addLayout(self._build_footer())

        self._bottom_fade = FadeOverlay(self, direction="up")
        self._bottom_fade.setObjectName("sidebar_bottom_fade")
        self._bottom_fade.hide()
        bar = scroll.verticalScrollBar()
        bar.valueChanged.connect(self._update_fade)
        bar.rangeChanged.connect(lambda *_a: self._update_fade())

        self._search_shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        self._search_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._search_shortcut.activated.connect(self.open_search)

        for section in (self.recents_section, self.search_section, *([self.more_section] if self.more_section else [])):
            section.toggled.connect(lambda _e: self._pill.track())

        # Collapse / expand sequence (see apply_mode).
        self._want_compact = False
        self._want_forced = False
        self._want_width = 296
        self._anim_to_compact = False
        self._anim_start_width = 296
        self._phase_switched = False
        self._mode_animation = QVariantAnimation(self)
        self._mode_animation.setDuration(MODE_MS)
        self._mode_animation.setStartValue(0.0)
        self._mode_animation.setEndValue(1.0)
        self._mode_animation.valueChanged.connect(self._on_mode_progress)
        self._mode_animation.finished.connect(self._finish_transition)

        self.set_panel_width(296)

        ctx.events.chats_changed.connect(self._schedule_refresh)
        ctx.events.current_chat_changed.connect(self._on_current_chat_changed)
        ctx.events.busy_changed.connect(self._on_busy_changed)

        self.refresh_chats()
        self._sync_highlight()

    # ================================================================ build

    def _build_brand(self) -> QWidget:
        box = QWidget()
        box.setObjectName("sidebar_brand")
        row = QHBoxLayout(box)
        row.setContentsMargins(4, 0, 0, 0)
        row.setSpacing(12)

        self._logo = IconLabel("sparkle", 34, tokens.PRIMARY, stroke=1.6)

        self._brand_text = QWidget()
        brand = QVBoxLayout(self._brand_text)
        brand.setContentsMargins(0, 0, 0, 0)
        brand.setSpacing(0)

        name = QLabel(self._ctx.core.config.app_name)
        name.setObjectName("brand_name")
        tagline = QLabel("Your AI Desktop Assistant")
        tagline.setObjectName("brand_tagline")

        brand.addWidget(name)
        brand.addWidget(tagline)

        self.collapse_button = NeuButton(icon="chevron_left", variant="ghost", icon_size=16)
        self.collapse_button.setObjectName("sidebar_collapse")
        self.collapse_button.setFixedSize(32, 32)
        self.collapse_button.clicked.connect(self.toggle_collapsed)

        # The outer stretches only take space in the rail (text hidden),
        # where they centre the logo / expand button.
        row.addStretch(0)
        row.addWidget(self._logo)
        row.addWidget(self._brand_text, 1)
        row.addWidget(self.collapse_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(0)
        self._brand_row = row
        return box

    def _build_menu(self, registry: ModuleRegistry) -> None:
        self.new_chat_row = NavRow("New chat", "plus")
        self.new_chat_row.setObjectName("new_chat_row")
        self.new_chat_row.set_pill_managed(True)
        self.new_chat_row.clicked.connect(lambda: self._ctx.navigator.go("chat", new=True))
        self._body_layout.addWidget(self.new_chat_row)

        menu_modules = [m for m in registry if m.id not in NOT_IN_MENU]
        pinned = [m for pid in PINNED_MODULES for m in menu_modules if m.id == pid]
        extras = [m for m in menu_modules if m.id not in PINNED_MODULES]
        self._extra_ids = [m.id for m in extras]

        for module in pinned:
            self._body_layout.addWidget(self._make_menu_row(module.id, module.label, module.icon))

        if not extras:
            self.more_section = None
            self.more_row = None
            self._more_current = None
            return

        expanded = self._state.flag(STATE_MORE, False)
        self.more_row = NavRow("Less" if expanded else "More", "dots", chevron="up" if expanded else "down")
        self.more_row.setObjectName("more_row")
        self.more_row.clicked.connect(self._toggle_more)

        # The extra modules come first and the toggle closes the list from
        # below, so it always sits at the end of what it controls.
        more_box, more_layout = _vbox()
        for module in extras:
            more_layout.addWidget(self._make_menu_row(module.id, module.label, module.icon))

        self.more_section = SlideSection(more_box, expanded=expanded)
        self.more_section.setObjectName("more_section")
        self.more_section.finished.connect(lambda _e: self._sync_highlight())
        self.more_section.toggled.connect(self._on_more_toggled)
        self._body_layout.addWidget(self.more_section)

        # "You are here" stand-in while More is closed. It sits above the More
        # button: More hides the other modules, so the one you are on stays in
        # view and More stays at the end of what it controls.
        self._more_current = NavRow("", "dots")
        self._more_current.setObjectName("more_current_row")
        self._more_current.set_pill_managed(True)
        self._more_current.clicked.connect(
            lambda: self._ctx.navigator.go(self._more_current.property("module_id"))
        )
        self._more_current.hide()
        self._body_layout.addWidget(self._more_current)
        self._body_layout.addWidget(self.more_row)

    def _build_rail_recents(self) -> None:
        """Recents as one icon (compact rail only); opens a chat menu."""
        self.recents_button = NavRow("Recent chats", "clock")
        self.recents_button.setObjectName("rail_recents")
        self.recents_button.set_pill_managed(True)
        self.recents_button.set_compact(True)
        self.recents_button.clicked.connect(self._show_rail_recents)
        self.recents_button.hide()
        self._body_layout.addWidget(self.recents_button)

    def _make_menu_row(self, module_id: str, label: str, icon: str) -> NavRow:
        row = NavRow(label, icon)
        row.setObjectName("menu_row")
        row.setProperty("module_id", module_id)
        row.set_pill_managed(True)
        row.setToolTip(label)
        row.clicked.connect(lambda checked=False, mid=module_id: self._ctx.navigator.go(mid))
        self._menu_rows[module_id] = row
        return row

    def _build_recents(self) -> None:
        recents_open = self._state.flag(STATE_RECENTS, True)

        self.recents_toggle = SectionToggle("Recents")
        self.recents_toggle.setObjectName("recents_toggle")
        self.recents_toggle.set_expanded(recents_open)
        self.recents_toggle.clicked.connect(self._toggle_recents)

        self.search_button = NeuButton(icon="search", variant="ghost", icon_size=14)
        self.search_button.setObjectName("chat_search_button")
        self.search_button.setFixedSize(30, 30)
        self.search_button.setToolTip("Search chats (Ctrl+F)")
        self.search_button.clicked.connect(self.toggle_search)

        self.recents_header = QWidget()
        self.recents_header.setObjectName("recents_header")
        header = QHBoxLayout(self.recents_header)
        header.setContentsMargins(0, 0, 4, 0)
        header.setSpacing(4)
        header.addWidget(self.recents_toggle, 1)
        header.addWidget(self.search_button)
        self._body_layout.addWidget(self.recents_header)

        search_box, search_box_layout = _vbox()
        search_box_layout.setContentsMargins(2, 2, 4, 6)

        search_frame = NeuSurface(variant="inset", radius=14)
        search_frame.setObjectName("chat_search_frame")
        search_layout = QHBoxLayout(search_frame)
        search_layout.setContentsMargins(12, 0, 8, 0)
        search_layout.setSpacing(6)
        search_layout.addWidget(IconLabel("search", 14, tokens.TEXT_MUTED))
        self.chat_search = QLineEdit()
        self.chat_search.setObjectName("chat_search")
        self.chat_search.setPlaceholderText("Search chats")
        self.chat_search.setClearButtonEnabled(True)
        self.chat_search.textChanged.connect(self._apply_search)
        self.chat_search.installEventFilter(self)
        search_layout.addWidget(self.chat_search, 1)
        search_box_layout.addWidget(search_frame)

        self._search_empty = QLabel("No chats match.")
        self._search_empty.setObjectName("recents_empty")
        self._search_empty.hide()
        search_box_layout.addWidget(self._search_empty)

        self.search_section = SlideSection(search_box, expanded=False)
        self.search_section.setObjectName("chat_search_section")
        self._body_layout.addWidget(self.search_section)

        recents_box, recents_layout = _vbox()

        chats_box, self._chat_layout = _vbox()
        recents_layout.addWidget(chats_box)

        self._recents_empty = QLabel("No chats yet. Start one with New chat.")
        self._recents_empty.setObjectName("recents_empty")
        recents_layout.addWidget(self._recents_empty)

        self.recents_section = SlideSection(recents_box, expanded=recents_open)
        self.recents_section.setObjectName("recents_section")
        self.recents_section.finished.connect(lambda _e: self._sync_highlight())
        self.recents_section.toggled.connect(self.recents_toggle.set_expanded)
        self._body_layout.addWidget(self.recents_section)

        # "You are here" stand-in while Recents is closed.
        self._chat_current = ChatNavRow(-1, "")
        self._chat_current.setObjectName("chat_current_row")
        self._chat_current.set_pill_managed(True)
        self._chat_current.clicked.connect(
            lambda: self._ctx.navigator.go("chat", chat_id=self._chat_current.chat_id)
        )
        self._chat_current.options_requested.connect(self._show_chat_menu)
        self._chat_current.hide()
        self._body_layout.addWidget(self._chat_current)

    def _build_footer(self) -> QVBoxLayout:
        footer = QVBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(6)

        # Rail only: the status well's dot, above the gear.
        self._status_dot = QLabel("●")
        self._status_dot.setObjectName("online_status")
        self._status_dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status_dot.hide()
        footer.addWidget(self._status_dot)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self._status_well = NeuSurface(variant="inset", radius=18)
        status = self._status_well
        status.setObjectName("sidebar_status")
        status_layout = QVBoxLayout(status)
        status_layout.setContentsMargins(14, 9, 10, 9)
        status_layout.setSpacing(2)

        self._status_title = QLabel("●  Chui-Mui is awake..")
        self._status_title.setObjectName("online_status")
        self._status_text = QLabel("Ready when you are...")
        self._status_text.setObjectName("sidebar_status_text")
        status_layout.addWidget(self._status_title)
        status_layout.addWidget(self._status_text)

        self.settings_button = NeuButton(icon="settings", variant="icon", icon_size=19)
        self.settings_button.setObjectName("settings_gear")
        self.settings_button.setToolTip("Settings")
        self.settings_button.setFixedSize(48, 49)
        self._gear_open = False
        self.settings_button.clicked.connect(lambda: self._ctx.navigator.go("settings"))

        # Stretches only take space when the status well is hidden (rail),
        # which centres the gear.
        row.addStretch(0)
        row.addWidget(status, 1)
        row.addWidget(self.settings_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(0)
        footer.addLayout(row)
        self._sync_status_tooltip()
        return footer

    # ================================================================ width / rail

    def set_panel_width(self, width: int) -> None:
        """Visible width of the panel; the right-hand shadow is added."""
        self.setFixedWidth(int(width) + self._shadow_extent()[2])

    def panel_width(self) -> int:
        return self.width() - self._shadow_extent()[2]

    def is_collapsed(self) -> bool:
        """The user's « / » choice (the shell may also force the rail)."""
        return self._collapsed

    def is_compact(self) -> bool:
        return self._compact

    def toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        self._state.set_flag(STATE_COLLAPSED, self._collapsed)
        self.collapse_changed.emit(self._collapsed)

    def set_compact(self, compact: bool, *, forced: bool = False, animate_sections: bool = False) -> None:
        """Switch between the full panel and the icon rail.

        ``forced``: the window is too narrow for the full panel, so the
        expand button is hidden rather than offering something it can't do.
        """
        compact = bool(compact)
        self.collapse_button.setVisible(not (compact and forced))
        self.collapse_button.set_icon_name("sidebar" if compact else "chevron_left")
        self.collapse_button.setToolTip("Expand sidebar" if compact else "Collapse sidebar")
        self._logo.setVisible(not compact or forced)

        if compact == self._compact:
            return

        self._compact = compact

        if compact and self.chat_search.text():
            self.close_search()

        self._root.setContentsMargins(*((8, 18, 8, 14) if compact else (14, 20, 14, 14)))
        self._body_layout.setContentsMargins(0, 0, 0 if compact else 4, 0)
        self._brand_row.setContentsMargins(0 if compact else 4, 0, 0, 0)
        self._brand_text.setVisible(not compact)

        for row in [self.new_chat_row, *self._menu_rows.values()]:
            row.set_compact(compact)

        # The rail lists every module, so "More" folds away.
        if self.more_section is not None:
            self.more_row.setVisible(not compact)
            if compact:
                self.more_section.set_expanded(True, animate=animate_sections)
            else:
                self.more_section.set_expanded(self._state.flag(STATE_MORE, False), animate=animate_sections)

        self.recents_button.setVisible(compact)
        for widget in (self.recents_header, self.search_section, self.recents_section):
            widget.setVisible(not compact)

        self._status_well.setVisible(not compact)
        self._status_dot.setVisible(compact)
        self._sync_status_tooltip()

        self._sync_highlight()
        QTimer.singleShot(0, self._update_fade)

    # ================================================================ motion

    def target_compact(self) -> bool:
        """The mode the sidebar is in or sliding towards."""
        return self._want_compact

    def is_transitioning(self) -> bool:
        return self._mode_animation.state() == QVariantAnimation.State.Running

    def _layout_busy(self) -> bool:
        sections = (self.recents_section, self.search_section, self.more_section)
        return self.is_transitioning() or any(x is not None and x.is_animating() for x in sections)

    def apply_mode(self, compact: bool, *, forced: bool, width: int, animate: bool) -> None:
        """Move to the full panel or the icon rail, and to ``width``.

        Animated, it is a short sequence, so nothing is ever squashed
        mid-slide:
          collapse: text fades out, then the width glides to the rail
          expand:   the width glides open, then the text fades in
        Without animation (first show, tests, ``CHUI_ANIMATIONS=0``) it is
        immediate. A new request mid-slide turns around from where it is.
        """
        compact, forced, width = bool(compact), bool(forced), int(width)
        self._want_compact, self._want_forced, self._want_width = compact, forced, width

        if not animate or not animations_enabled() or not self.isVisible():
            self._stop_transition()
            self.set_compact(compact, forced=forced)
            self.set_panel_width(width)
            return

        if self.is_transitioning():
            if compact == self._anim_to_compact:
                return  # same destination: the glide picks up the new width
            self._stop_transition(keep_width=True)
        elif compact == self._compact:
            # Same mode: just follow the window (live dragging stays instant).
            self.set_compact(compact, forced=forced)
            self.set_panel_width(width)
            return

        self._anim_to_compact = compact
        self._anim_start_width = self.panel_width()
        self._phase_switched = False
        self._mode_animation.start()
        self._pill.track()

    def _stop_transition(self, keep_width: bool = False) -> None:
        self._mode_animation.stop()
        self._clear_fades()
        if not keep_width:
            self._phase_switched = False

    def _fade_widgets(self) -> list[QWidget]:
        return [self._brand_text, self.recents_header, self.search_section, self.recents_section, self._status_well]

    def _fade_rows(self) -> list[NavRow]:
        rows = [self.new_chat_row, *self._menu_rows.values()]
        if self.more_row is not None:
            rows.append(self.more_row)
        return rows

    def _set_fade(self, opacity: float) -> None:
        opacity = max(0.0, min(1.0, opacity))
        for widget in self._fade_widgets():
            effect = widget.graphicsEffect()
            if not isinstance(effect, QGraphicsOpacityEffect):
                effect = QGraphicsOpacityEffect(widget)
                widget.setGraphicsEffect(effect)
            effect.setOpacity(opacity)
        for row in self._fade_rows():
            row.set_text_alpha(opacity)

    def _clear_fades(self) -> None:
        for widget in self._fade_widgets():
            if widget.graphicsEffect() is not None:
                widget.setGraphicsEffect(None)
        for row in self._fade_rows():
            row.set_text_alpha(1.0)

    def _on_mode_progress(self, value) -> None:
        p = float(value)
        ease = QEasingCurve(QEasingCurve.Type.OutCubic)

        def glide(q: float) -> None:
            e = ease.valueForProgress(max(0.0, min(1.0, q)))
            width = self._anim_start_width + (self._want_width - self._anim_start_width) * e
            self.set_panel_width(round(width))

        if self._anim_to_compact:
            if p < FADE_PHASE:
                self._set_fade(1.0 - p / FADE_PHASE)
                return
            if not self._phase_switched:
                self._phase_switched = True
                self._clear_fades()
                self.set_compact(True, forced=self._want_forced, animate_sections=True)
            glide((p - FADE_PHASE) / (1.0 - FADE_PHASE))
        else:
            glide_end = 1.0 - FADE_PHASE
            if not self._phase_switched:
                self._phase_switched = True
                self._set_fade(0.0)
                self.set_compact(False, forced=self._want_forced, animate_sections=True)
            if p < glide_end:
                glide(p / glide_end)
            else:
                self.set_panel_width(self._want_width)
                self._set_fade((p - glide_end) / FADE_PHASE)

    def _finish_transition(self) -> None:
        self._clear_fades()
        self.set_compact(self._want_compact, forced=self._want_forced)
        self.set_panel_width(self._want_width)
        self._phase_switched = False
        self._pill.track()

    def _row_rect(self, row: QWidget) -> QRect | None:
        """Where the pill should sit for ``row``, in body coordinates."""
        if row is None or not row.isVisible():
            return None

        origin = row.mapTo(self._body, QPoint(0, 0))
        rect = QRect(origin.x(), origin.y() + 2, row.width(), max(0, row.height() - 4))

        # A row inside a closing/opening section is only partly revealed.
        node = row.parentWidget()
        while node is not None and node is not self._body:
            if isinstance(node, SlideSection):
                rect = rect.intersected(QRect(node.mapTo(self._body, QPoint(0, 0)), node.size()))
            node = node.parentWidget()

        return rect

    def _show_rail_recents(self) -> None:
        menu = ChuiMenu(self)
        menu.setObjectName("rail_recents_menu")
        chats = list(self._ctx.core.chats.list_chats(limit=RAIL_MENU_LIMIT))

        if not chats:
            menu.add_item("No chats yet", key=None, enabled=False)

        for chat in chats:
            chat_id = int(chat["id"])
            title = str(chat["title"])
            menu.add_item(
                title if len(title) <= 40 else title[:39] + "…",
                key=("chat", chat_id),
                checked=self._current_module == "chat" and chat_id == self._current_chat_id,
            )

        menu.add_separator()
        menu.add_item("New chat", key=("new", 0), icon="plus")

        button = self.recents_button
        chosen = self._exec_menu(menu, button.mapToGlobal(QPoint(button.width() + 6, 0)))
        menu.deleteLater()

        if chosen is None:
            return
        kind, chat_id = chosen
        if kind == "chat":
            self._ctx.navigator.go("chat", chat_id=chat_id)
        else:
            self._ctx.navigator.go("chat", new=True)

    def _exec_menu(self, menu: ChuiMenu, position: QPoint):
        """Runs a popup menu (a seam for tests, which can't click menus)."""
        return menu.exec(position)

    # ================================================================ fade

    def _update_fade(self) -> None:
        bar = self.scroll.verticalScrollBar()
        more_below = bar.maximum() > 0 and bar.value() < bar.maximum()
        geometry = self.scroll.geometry()
        self._bottom_fade.setGeometry(
            geometry.left(),
            geometry.bottom() + 1 - BOTTOM_FADE_HEIGHT,
            geometry.width() - (bar.width() if bar.isVisible() else 0),
            BOTTOM_FADE_HEIGHT,
        )
        self._bottom_fade.setVisible(more_below)
        if more_below:
            self._bottom_fade.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self._update_fade)

    # ================================================================ search

    def open_search(self) -> None:
        """Ctrl+F / 🔍: slide the search field open under Recents."""
        if self._compact:
            return
        self.search_section.set_expanded(True)
        self.search_button.set_highlighted(True)
        self.chat_search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.chat_search.selectAll()

    def close_search(self) -> None:
        self.chat_search.clear()
        self.search_section.set_expanded(False)
        self.search_button.set_highlighted(False)

    def toggle_search(self) -> None:
        if self.search_section.is_expanded():
            self.close_search()
            self.search_button.setFocus()
        else:
            self.open_search()

    def is_searching(self) -> bool:
        return self._search_saved is not None

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self._body:
            if event.type() == QEvent.Type.Resize and hasattr(self, "_pill"):
                self._pill.sync()
            return super().eventFilter(watched, event)
        if (
            watched is getattr(self, "chat_search", None)
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
        ):
            self.close_search()
            self.search_button.setFocus()
            return True
        return super().eventFilter(watched, event)

    # ================================================================ sections

    def _on_more_toggled(self, expanded: bool) -> None:
        self.more_row.set_chevron("up" if expanded else "down")
        self.more_row.setText("Less" if expanded else "More")

    def _toggle_more(self) -> None:
        if self.more_section is None:
            return
        expanded = not self.more_section.is_expanded()
        self._state.set_flag(STATE_MORE, expanded)

        if expanded:
            self._more_current.hide()
        self.more_section.set_expanded(expanded)

    def _toggle_recents(self) -> None:
        # Toggling mid-search ends the search first, so what you see and
        # what is saved never disagree.
        if self.is_searching():
            self.close_search()
        expanded = not self.recents_section.is_expanded()
        self._state.set_flag(STATE_RECENTS, expanded)

        if expanded:
            self._chat_current.hide()
        self.recents_section.set_expanded(expanded)

    # ================================================================ chats

    def _schedule_refresh(self) -> None:
        """Coalesce bursts of ``chats_changed`` (a message and its reply
        fire several) into one refresh on the next event-loop turn."""
        if not self._refresh_pending:
            self._refresh_pending = True
            QTimer.singleShot(0, self._run_scheduled_refresh)

    def _run_scheduled_refresh(self) -> None:
        self._refresh_pending = False
        self.refresh_chats()

    def refresh_chats(self) -> None:
        chats = list(self._ctx.core.chats.list_chats())

        # Reuse rows by chat id; only new chats get new widgets.
        previous = self._chat_rows
        rows: dict[int, ChatNavRow] = {}

        for chat in chats:
            chat_id = int(chat["id"])
            row = previous.pop(chat_id, None)
            title = str(chat["title"])
            tooltip = f"{title}\nLast active {short_label(chat['updated_at'])}"

            if row is None:
                row = self._make_chat_row(chat_id, title, tooltip)
            else:
                if row.text() != title:
                    row.setText(title)
                row.setToolTip(tooltip)

            rows[chat_id] = row

        for row in previous.values():  # chats that no longer exist
            row.hide()
            row.deleteLater()

        while self._chat_layout.count():
            self._chat_layout.takeAt(0)

        for chat in chats:
            self._chat_layout.addWidget(rows[int(chat["id"])])

        self._chat_rows = rows
        for chat_id, row in rows.items():
            row.set_busy(chat_id == self._busy_chat_id)

        self._recents_empty.setVisible(not chats and not self.is_searching())

        self._apply_search(self.chat_search.text())
        self._sync_tab_order()
        self._sync_highlight()

    def _make_chat_row(self, chat_id: int, title: str, tooltip: str) -> ChatNavRow:
        row = ChatNavRow(chat_id, title, tooltip)
        row.set_pill_managed(True)
        row.clicked.connect(lambda checked=False, cid=chat_id: self._ctx.navigator.go("chat", chat_id=cid))
        row.options_requested.connect(self._show_chat_menu)
        return row

    def _layout_rows(self, layout: QVBoxLayout) -> list[ChatNavRow]:
        rows = []
        for index in range(layout.count()):
            widget = layout.itemAt(index).widget()
            if isinstance(widget, ChatNavRow):
                rows.append(widget)
        return rows

    def _sync_tab_order(self) -> None:
        """Rows created after startup land at the end of the window's Tab
        chain; put them back in reading order inside the sidebar."""
        chain = [
            self.collapse_button,
            self.new_chat_row,
            *[self._menu_rows[m] for m in PINNED_MODULES if m in self._menu_rows],
        ]

        if self.more_section is not None:
            chain += [*[self._menu_rows[m] for m in self._extra_ids], self._more_current, self.more_row]

        chain += [
            self.recents_button,
            self.recents_toggle,
            self.search_button,
            self.chat_search,
            *self._layout_rows(self._chat_layout),
            self._chat_current,
            self.settings_button,
        ]

        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)

    def _apply_search(self, text: str) -> None:
        """Searching shows one flat list of every matching chat: Recents
        opens (without touching its saved state) while there's a query.
        Clearing the search puts things back."""
        needle = " ".join(str(text or "").split()).casefold()

        if needle and self._search_saved is None:
            self._search_saved = self.recents_section.is_expanded()
            self.recents_section.set_expanded(True, animate=False)
        elif not needle and self._search_saved is not None:
            was_open, self._search_saved = self._search_saved, None
            self.recents_section.set_expanded(was_open, animate=False)

        matches = 0
        for row in self._layout_rows(self._chat_layout):
            match = not needle or needle in row.text().casefold()
            row.setVisible(match)
            matches += int(match)

        self._recents_empty.setVisible(not needle and not self._chat_rows)
        self._search_empty.setVisible(bool(needle) and matches == 0)
        self._sync_highlight()

    def _show_chat_menu(self, chat_id: int, global_pos: QPoint) -> None:
        menu = chat_options_menu(self, can_delete=chat_id != self._busy_chat_id)

        chosen = self._exec_menu(menu, global_pos)
        menu.deleteLater()

        if chosen == "rename":
            self._ctx.events.chat_rename_requested.emit(chat_id)
        elif chosen == "delete":
            self._ctx.events.chat_delete_requested.emit(chat_id)

    # ================================================================ state

    def set_active(self, module_id: str) -> None:
        """Called by the shell when the visible page changes."""
        self._current_module = module_id
        self._sync_highlight()

    def _on_current_chat_changed(self, chat_id) -> None:
        self._current_chat_id = chat_id

        # A brand-new chat may not be listed yet.
        if chat_id is not None and chat_id not in self._chat_rows:
            self.refresh_chats()
        else:
            self._sync_highlight()

    def _on_busy_changed(self, busy: bool) -> None:
        self._busy_chat_id = self._current_chat_id if busy else None

        if busy:
            self._status_title.setText("●  Chui-Mui is thinking..")
            self._status_text.setText("Working on a reply...")
        else:
            self._status_title.setText("●  Chui-Mui is awake..")
            self._status_text.setText("Ready when you are...")

        for cid, row in self._chat_rows.items():
            row.set_busy(cid == self._busy_chat_id)
        self._chat_current.set_busy(self._chat_current.chat_id == self._busy_chat_id)
        self._sync_status_tooltip()

    def _sync_status_tooltip(self) -> None:
        text = self._status_title.text().lstrip("● ").strip()
        busy = self._busy_chat_id is not None
        self._status_dot.setStyleSheet(f"color: {tokens.WARNING if busy else tokens.SUCCESS};")
        self._status_dot.setToolTip(text)
        self.settings_button.setToolTip(f"Settings — {text}" if self._compact else "Settings")

    def _sync_highlight(self) -> None:
        module = self._current_module
        on_chat = module == "chat"

        self.new_chat_row.set_active(on_chat and self._current_chat_id is None)

        for mid, row in self._menu_rows.items():
            row.set_active(mid == module)

        for cid, row in self._chat_rows.items():
            row.set_active(on_chat and cid == self._current_chat_id)

        on_settings = module == "settings"
        if on_settings != self._gear_open:
            self._gear_open = on_settings
            # Opening turns the gear one way; leaving turns it back the other way.
            self.settings_button.spin_icon_to(360.0 if on_settings else 0.0)
        self.settings_button.set_highlighted(on_settings)

        self.recents_button.set_active(self._compact and on_chat and self._current_chat_id is not None)

        # More closed while its page is open → show that page below it.
        if self.more_section is not None:
            show = (
                not self._compact
                and module in self._extra_ids
                and not self.more_section.is_expanded()
                and not self.more_section.is_animating()
            )
            if show:
                source = self._menu_rows[module]
                self._more_current.setText(source.text())
                self._more_current.set_icon(source.icon_name())
                self._more_current.setProperty("module_id", module)
                self._more_current.set_active(True)
            self._more_current.setVisible(show)

        # Recents closed while a chat is open → show that chat below it.
        show_chat = (
            on_chat
            and not self._compact
            and self._current_chat_id is not None
            and not self.recents_section.is_expanded()
            and not self.recents_section.is_animating()
            and self._current_chat_id in self._chat_rows
        )
        if show_chat:
            source = self._chat_rows[self._current_chat_id]
            self._chat_current.chat_id = source.chat_id
            self._chat_current.setText(source.text())
            self._chat_current.setToolTip(source.toolTip())
            self._chat_current.set_active(True)
            self._chat_current.set_busy(source.chat_id == self._busy_chat_id)
        self._chat_current.setVisible(show_chat)

        # One pill, gliding to whichever visible row is the active one.
        candidates = [
            self.new_chat_row,
            *self._menu_rows.values(),
            *self._chat_rows.values(),
            self._more_current,
            self._chat_current,
            self.recents_button,
        ]
        target = next((r for r in candidates if r is not None and r.is_active() and r.isVisible()), None)
        self._pill.set_row(target)

    # ================================================================ helpers

    def chat_row(self, chat_id: int) -> ChatNavRow | None:
        return self._chat_rows.get(chat_id)

    def menu_row(self, module_id: str) -> NavRow | None:
        return self._menu_rows.get(module_id)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._sync_highlight)
