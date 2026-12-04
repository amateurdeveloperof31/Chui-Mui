from __future__ import annotations

from PySide6.QtCore import QSize, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import logging
import threading

from app.core.errors import ChuiError
from app.core.context import CoreContext, build_core_context
from modules.base import ModuleContext
from modules.registry import ModuleRegistry, default_registry
from ui.components.fade_overlay import FadeOverlay
from ui.components.global_command_bar import GlobalCommandBar
from ui.components.sidebar import COMPACT_WIDTH, Sidebar
from ui.shell.stop_hotkey import StopHotkey
from ui.shell.events import AppEvents
from ui.shell.navigator import Navigator
from ui.theme import APP_STYLE, apply_light_palette

HOME_MODULE = "home"

CHAT_MODULE = "chat"

# Pages that have their own input; the global bar hides there.
PAGES_WITHOUT_TOP_BAR = {HOME_MODULE, CHAT_MODULE}

# Responsive breakpoints (window width, logical px).
WIDE_MIN = 1400      # wide: Home keeps its right rail
NARROW_BELOW = 1100  # narrow: the sidebar becomes the icon rail
SIDEBAR_RATIO = 0.22
SIDEBAR_MIN, SIDEBAR_MAX = 260, 320

# The smallest window the narrow layout is allowed to be, whatever the
# measured minimum comes out as.
MIN_FLOOR = QSize(860, 600)

TOP_BAR_SIDE = 28
TOP_BAR_TOP = 16
TOP_FADE_EXTRA = 26


def layout_mode(width: int) -> str:
    if width >= WIDE_MIN:
        return "wide"
    if width >= NARROW_BELOW:
        return "medium"
    return "narrow"


def sidebar_width(width: int) -> int:
    return max(SIDEBAR_MIN, min(SIDEBAR_MAX, round(width * SIDEBAR_RATIO)))


class ContentArea(QWidget):
    """Pages fill the whole area, edge to edge; the top bar floats above
    them with a fade, so page scrollers still reach the window edges."""

    def __init__(self, pages: QStackedWidget, top_bar: GlobalCommandBar) -> None:
        super().__init__()
        self.setObjectName("content_area")
        self.pages = pages
        self.top_bar = top_bar

        # Pages are the only widget in the layout (so their minimum size
        # reaches the window); the top bar and its fade float on top.
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(pages)

        self.top_fade = FadeOverlay(self, direction="down")
        self.top_fade.setObjectName("top_bar_fade")
        top_bar.setParent(self)

    def set_top_bar_visible(self, visible: bool) -> None:
        self.top_bar.setVisible(visible)
        self.top_fade.setVisible(visible)
        self._place()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        width = self.width()
        bar_height = self.top_bar.sizeHint().height()
        self.top_bar.setGeometry(TOP_BAR_SIDE, TOP_BAR_TOP, max(0, width - 2 * TOP_BAR_SIDE), bar_height)
        # Leave the page's scrollbar uncovered.
        self.top_fade.setGeometry(0, 0, max(0, width - 14), TOP_BAR_TOP + bar_height + TOP_FADE_EXTRA)
        self.top_fade.raise_()
        self.top_bar.raise_()


log = logging.getLogger("chui.window")


class MainWindow(QMainWindow):
    """The shell: docked sidebar, floating top bar, one page per module.

    Layout adapts to the window instead of scaling text: the sidebar is
    a share of the width (or an icon rail when narrow), pages pick their
    own arrangement from the mode, and the window can't be made smaller
    than the narrow layout actually needs.
    """

    def __init__(
        self,
        core: CoreContext | None = None,
        registry: ModuleRegistry | None = None,
    ) -> None:
        super().__init__()

        self.core = core or build_core_context()
        self.registry = registry or default_registry()
        self.navigator = Navigator(self)
        self.events = AppEvents(self)

        # Phone activity refreshes the chat list; the bridge starts only if you turned it on.
        bridge = self.core.bridge
        if bridge is not None:
            bridge.add_listener(self.events.chats_changed.emit)
            if self.core.config.bridge_enabled:
                try:
                    bridge.start()
                except ChuiError:
                    log.warning("The mobile bridge could not start", exc_info=True)
        if self.core.agent is not None:
            for module in self.registry:
                try:
                    self.core.agent.add_tools(module.tools())
                except ChuiError:
                    log.warning("Tools from module %s were not added", module.id, exc_info=True)
        self._autostart_ollama()
        self.module_context = ModuleContext(
            core=self.core,
            navigator=self.navigator,
            events=self.events,
            modules=tuple(self.registry),
        )

        apply_light_palette(QApplication.instance())
        self.setWindowTitle(self.core.config.app_name)
        self.setStyleSheet(APP_STYLE)

        self.pages_by_id: dict[str, QWidget] = {}
        self._mode = ""

        self._build_ui()
        self.sidebar.collapse_changed.connect(lambda _c: self._apply_responsive())

        self.minimum_window = self._measure_minimum()
        self.setMinimumSize(self.minimum_window)
        self.resize(self._default_size())
        self._apply_responsive()

        self.navigator.requested.connect(self._route)
        self.navigator.current_changed.connect(self.sidebar.set_active)
        self.navigator.current_changed.connect(self._update_top_bar)
        self.navigator.current_changed.connect(self._update_joint)
        self.events.busy_changed.connect(self.top_bar.set_busy)

        self._command_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._command_shortcut.activated.connect(self.focus_command)

        # Ctrl+Alt+Esc stops Chui-Mui from any window (Windows).
        self._stop_hotkey = StopHotkey(self.events.stop_requested.emit)
        if self.core.agent is not None and self._stop_hotkey.register():
            QApplication.instance().installNativeEventFilter(self._stop_hotkey)
            QApplication.instance().aboutToQuit.connect(self._stop_hotkey.unregister)

        self.navigator.go(HOME_MODULE)

    # ---------------------------------------------------------- ollama

    def _autostart_ollama(self) -> None:
        """Opens Ollama in the background when the setting is on. Never blocks
        the window and never raises; a failure is logged and shown in Settings."""
        launcher = self.core.launcher
        if launcher is None or not self.core.config.ollama_autostart:
            return

        def work() -> None:
            try:
                state = launcher.open()
                log.info("Ollama at startup: %s %s", state.kind, state.message)
            except Exception:  # noqa: BLE001 - startup must never fail because of this
                log.warning("Opening Ollama at startup failed", exc_info=True)

        threading.Thread(target=work, name="ChuiMuiOllamaOpen", daemon=True).start()

    # ---------------------------------------------------------- building

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("app_shell")
        self.setCentralWidget(central)

        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar(self.registry, self.module_context)
        root.addWidget(self.sidebar)

        self.pages = QStackedWidget()
        self.pages.setObjectName("main_pages")

        for module in self.registry:
            page = module.create_page(self.module_context)
            page.setProperty("module_id", module.id)
            self.pages.addWidget(page)
            self.pages_by_id[module.id] = page

        self.content = ContentArea(self.pages, self._build_top_bar())
        root.addWidget(self.content, 1)

    # ---------------------------------------------------------- responsive

    def _measure_minimum(self) -> QSize:
        """Lay everything out as the narrow layout and ask for its minimum."""
        self._set_mode("narrow")
        self.sidebar.set_compact(True, forced=True)
        self.sidebar.set_panel_width(COMPACT_WIDTH)
        central = self.centralWidget()

        central.layout().activate()
        width = max(MIN_FLOOR.width(), central.minimumSizeHint().width())

        # Pages arrange themselves for that width before the height is
        # measured (Home's columns change how tall it needs to be).
        for page in self.pages_by_id.values():
            prepare = getattr(page, "layout_for_width", None)
            if callable(prepare):
                prepare(width - self.sidebar.width())

        for page in self.pages_by_id.values():
            page.updateGeometry()  # drops the layout's cached size for it
        for widget in (self.pages, self.content, central):
            widget.updateGeometry()
            widget.layout().invalidate()
        central.layout().activate()
        hint = central.minimumSizeHint()
        return QSize(max(width, hint.width()), max(MIN_FLOOR.height(), hint.height()))

    def _default_size(self) -> QSize:
        """1500×900, or less on smaller screens (never below the minimum)."""
        size = QSize(1500, 900)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            size = size.boundedTo(QSize(area.width() - 40, area.height() - 60))
        return size.expandedTo(self.minimum_window)

    def layout_mode(self) -> str:
        return self._mode

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        for page in self.pages_by_id.values():
            setter = getattr(page, "set_window_mode", None)
            if callable(setter):
                setter(mode)

    def _apply_responsive(self) -> None:
        width = self.width()
        mode = layout_mode(width)
        narrow = mode == "narrow"
        compact = narrow or self.sidebar.is_collapsed()
        target = COMPACT_WIDTH if compact else sidebar_width(width)

        # Switching between the panel and the rail glides; following the
        # window while you drag its edge stays instant.
        switching = compact != self.sidebar.target_compact()
        self.sidebar.apply_mode(compact, forced=narrow, width=target, animate=switching and self.isVisible())

        if mode != self._mode:
            self._set_mode(mode)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_responsive()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_responsive)

    def _build_top_bar(self) -> GlobalCommandBar:
        self.top_bar = GlobalCommandBar()
        self.top_bar.submitted.connect(
            lambda text: self.navigator.go("chat", new=True, text=text)
        )
        return self.top_bar

    def _update_joint(self, module_id: str) -> None:
        page = self.pages_by_id.get(module_id)
        self.sidebar.set_joint(int(getattr(page, "joint_height", 0) or 0))

    def _update_top_bar(self, module_id: str) -> None:
        self.content.set_top_bar_visible(module_id not in PAGES_WITHOUT_TOP_BAR)

    def focus_command(self) -> None:
        """Ctrl+K: jump to the nearest "ask" input."""
        current = self.navigator.current
        page = self.pages_by_id.get(current)

        if current == HOME_MODULE and page is not None:
            page.command_bar.focus_input()
        elif current == CHAT_MODULE and page is not None:
            page.view.focus_input()
        else:
            self.top_bar.focus_input()

    # ---------------------------------------------------------- routing

    def page(self, module_id: str) -> QWidget | None:
        return self.pages_by_id.get(module_id)

    def _route(self, module_id: str, params: dict) -> None:
        page = self.pages_by_id.get(module_id)

        if page is None:
            return

        self.pages.setCurrentWidget(page)
        self.navigator.mark_current(module_id)

        activate = getattr(page, "activate", None)

        if callable(activate):
            activate(params)
