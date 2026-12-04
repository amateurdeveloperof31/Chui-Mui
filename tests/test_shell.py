"""Responsive shell test (Batch 4.2): docked sidebar, breakpoints, icon
rail, collapse toggle, edge-to-edge pages, floating top bar and composer,
Home without page scroll, card scrolling, sidebar fade, themed dialogs
and readable text under a dark system palette.

Runs headless with a stubbed model; never touches your real data.

    python tests/test_shell.py .              (from the project root)
    python tests/test_shell.py . shots/v42    (also saves screenshots)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = sys.argv[1]
SHOT = sys.argv[2] if len(sys.argv) > 2 else None
DATA = tempfile.mkdtemp()
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_DATA_DIR"] = DATA
os.environ["OLLAMA_MODEL"] = "fake-model"
sys.path.insert(0, ROOT)

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QScrollArea  # noqa: E402

app = QApplication(sys.argv)

# Simulate Windows dark mode before the app starts.
dark = QPalette()
for role, color in {
    QPalette.ColorRole.Window: "#202020",
    QPalette.ColorRole.WindowText: "#F0F0F0",
    QPalette.ColorRole.Base: "#1B1B1B",
    QPalette.ColorRole.Text: "#F0F0F0",
    QPalette.ColorRole.Button: "#2B2B2B",
    QPalette.ColorRole.ButtonText: "#F0F0F0",
    QPalette.ColorRole.Highlight: "#0A64AD",
}.items():
    dark.setColor(role, QColor(color))
app.setPalette(dark)

import app.services.ollama_client as svc  # noqa: E402


def fake_chat(self, messages):
    time.sleep(0.1)
    return f"echo: {messages[-1]['content']}"


svc.OllamaClient.chat = fake_chat
svc.OllamaClient.chat_with_usage = lambda self, messages, **kw: __import__('app.services.ollama_client', fromlist=['ChatResult']).ChatResult(content=self.chat(messages))

from ui.components import dialogs  # noqa: E402
from ui.components.sidebar import COMPACT_WIDTH  # noqa: E402
from ui.main_window import SIDEBAR_MAX, SIDEBAR_MIN, MainWindow  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.25):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(0.01)


def rect_in_window(widget):
    return QRect(widget.mapTo(w, QPoint(0, 0)), widget.size())


def luminance(color: QColor) -> float:
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(color.red()) + 0.7152 * channel(color.green()) + 0.0722 * channel(color.blue())


def contrast(a: QColor, b: QColor) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def text_contrast(widget) -> float:
    """Contrast between a widget's background (its commonest colour) and
    its text (the pixel furthest from that background)."""
    # Grab through the top-level window: a child of a translucent dialog
    # has no background of its own.
    top = widget.window()
    image = top.grab(QRect(widget.mapTo(top, QPoint(0, 0)), widget.size())).toImage()
    counts = {}
    for y in range(0, image.height(), 1):
        for x in range(0, image.width(), 1):
            rgb = image.pixel(x, y) & 0xFFFFFF
            counts[rgb] = counts.get(rgb, 0) + 1
    background = QColor(max(counts, key=counts.get))
    text = max((QColor(rgb) for rgb in counts), key=lambda c: contrast(c, background))
    return contrast(text, background)


# ======================================================================
w = MainWindow()
w.show()
w.resize(1500, 900)
pump(0.4)
nav, sb, repo = w.navigator, w.sidebar, w.core.chats

for i in range(14):
    cid = repo.create_chat(f"Conversation {i}")
    repo.add_user_message(cid, f"hello {i}")
w.events.chats_changed.emit()
pump(0.2)

# ---- palette lock
check("light palette wins over a dark system palette", QApplication.palette().color(QPalette.ColorRole.Window).lightness() > 200)

# ---- docked sidebar
r = rect_in_window(sb)
check("sidebar docked to left/top/bottom", r.left() == 0 and r.top() == 0 and r.bottom() == w.height() - 1, r.getRect())
check("sidebar is a DockedPanel (square left, shadow right)", type(sb).__mro__[1].__name__ == "DockedPanel" and sb._shadow_extent()[0] == 0 and sb._shadow_extent()[2] > 0)

# ---- breakpoints and sidebar width
expected = {1500: max(SIDEBAR_MIN, min(SIDEBAR_MAX, round(1500 * 0.22)))}
check("wide: sidebar is ~22% of the window", sb.panel_width() == expected[1500] and w.layout_mode() == "wide", sb.panel_width())
w.resize(1250, 800)
pump(0.3)
check("medium: sidebar narrows, Home cards move under the main column",
      w.layout_mode() == "medium" and SIDEBAR_MIN <= sb.panel_width() <= SIDEBAR_MAX
      and not w.page("home").right_rail.isVisible() and w.page("home").bottom_row.isVisible())
w.resize(1000, 700)
pump(0.3)
check("narrow: sidebar becomes the icon rail", w.layout_mode() == "narrow" and sb.is_compact() and sb.panel_width() == COMPACT_WIDTH)
check("rail hides text parts, shows the recents icon and status dot",
      not sb.recents_header.isVisible() and not sb.recents_section.isVisible() and sb.recents_button.isVisible()
      and sb._status_dot.isVisible() and not sb._status_well.isVisible())
check("rail lists every module (More folds away)", not sb.more_row.isVisible() and all(sb.menu_row(m).isVisible() for m in sb._menu_rows))
check("rail rows paint icon-only and carry tooltips", sb.menu_row("home")._compact and sb.menu_row("home").toolTip() == "Home")
check("rail: expand button hidden when the window is too narrow", not sb.collapse_button.isVisible())

# rail recents popup
opened = []
sb._exec_menu = lambda menu, pos: opened.append(menu.item_texts())
sb.recents_button.click()
pump(0.05)
del sb._exec_menu
check("rail recents button opens the chat list", opened and opened[0][0] == "Conversation 13" and "New chat" in opened[0], opened[:1])

# ---- collapse toggle (persisted)
w.resize(1500, 900)
pump(0.3)
check("wide again: full panel", not sb.is_compact() and sb.collapse_button.isVisible())
sb.collapse_button.click()
pump(0.3)
check("« collapses to the rail at any width", sb.is_compact() and sb.panel_width() == COMPACT_WIDTH and sb.collapse_button.isVisible())
w2 = MainWindow()
w2.show()
w2.resize(1500, 900)
pump(0.3)
check("collapsed state persists", w2.sidebar.is_compact())
w2.sidebar.collapse_button.click()
pump(0.2)
w2.close()
sb.collapse_button.click()
pump(0.3)
check("» expands again", not sb.is_compact())

# ---- minimum size
m = w.minimum_window
w.resize(200, 200)
pump(0.3)
check("window can't shrink below the measured minimum", (w.width(), w.height()) == (m.width(), m.height()), (w.size().toTuple(), m.toTuple()))
check("minimum is the narrow layout's (≤ 900×640)", m.width() <= 900 and m.height() <= 640, m.toTuple())

# ---- Home fits the window
for size in ((m.width(), m.height()), (1100, 700), (1500, 900), (1920, 1080)):
    w.resize(*size)
    nav.go("home")
    pump(0.3)
    home = w.page("home")
    page_scrolls = [a for a in home.findChildren(QScrollArea) if a.isVisible() and a.objectName() != "card_scroll"]
    check(f"Home {size[0]}x{size[1]}: no page scroll, fits the window",
          not page_scrolls and rect_in_window(home).bottom() <= w.height() - 1 and home.height() == w.content.height())
w.resize(m.width(), m.height())
pump(0.3)
home = w.page("home")
check("short window: she stays (scaled down) with the greeting", home.hero.isVisible() and home.portrait.isVisible() and home.greeting.isVisible() and home.portrait.width() < 200)
w.resize(1500, 1000)
pump(0.3)
check("tall window: hero with portrait", home.hero.isVisible() and home.portrait.isVisible() and home.hero.height() > 180)

# card-level scrolling
w.resize(m.width(), m.height())
pump(0.3)
card = home.modules_card
check("Modules card scrolls its own rows when short", card.scroll.isVisible() and card.scroll.verticalScrollBar().maximum() > 0
      and rect_in_window(card).bottom() <= w.height() - 1, card.scroll.verticalScrollBar().maximum())

# ---- edge-to-edge pages and floating top bar
w.resize(1300, 800)
nav.go("settings")
pump(0.3)
settings = w.page("settings")
r = rect_in_window(settings.scroll)
check("Settings scroller reaches the window top/right/bottom", r.top() == 0 and r.right() == w.width() - 1 and r.bottom() == w.height() - 1, r.getRect())
check("top bar floats over the page", w.top_bar.isVisible() and w.top_bar.parentWidget() is w.content and rect_in_window(w.top_bar).top() > 0
      and rect_in_window(settings).top() == 0)
check("page content starts below the floating bar", settings.scroll.content_layout.contentsMargins().top() >= w.top_bar.geometry().bottom())
nav.go("notes")
pump(0.2)
r = rect_in_window(w.page("notes").scroll)
check("Coming soon scroller reaches the edges", r.top() == 0 and r.right() == w.width() - 1 and r.bottom() == w.height() - 1, r.getRect())

nav.go("chat", chat_id=int(repo.list_chats()[0]["id"]))
pump(0.3)
view = w.page("chat").view
r = rect_in_window(view.scroll)
check("chat messages scroll full height, edge to edge", r.top() == 0 and r.right() == w.width() - 1 and r.bottom() == w.height() - 1, r.getRect())
check("composer floats inside the window with bottom room", view.composer.parentWidget() is view and rect_in_window(view.composer).bottom() < w.height() - 8)
hg = view.header.geometry()
check("title bar is docked to the top and right edges over the messages", view.header.parentWidget() is view and hg.top() == 0 and hg.right() == view.width() - 1 and hg.height() == view.TITLE_BAR_HEIGHT and view._bottom_fade.isVisible())
check("message list padded to clear the composer",
      view.message_layout.contentsMargins().bottom() >= view.height() - view.composer.geometry().top())
check("no top bar on Chat", not w.top_bar.isVisible())

# ---- sidebar bottom fade
w.resize(1300, m.height())
pump(0.3)
bar = sb.scroll.verticalScrollBar()
bar.setValue(0)
pump(0.1)
check("sidebar fade shows when more is below", bar.maximum() > 0 and sb._bottom_fade.isVisible())
bar.setValue(bar.maximum())
pump(0.1)
check("fade hides at the bottom", not sb._bottom_fade.isVisible())

# ---- themed dialogs
source = "\n".join(p.read_text(encoding="utf-8") for p in Path(ROOT).rglob("*.py") if "tests" not in p.parts)
check("no native QMessageBox/QInputDialog calls left (startup fallback aside)",
      "QInputDialog" not in source.replace("QMessageBox/QInputDialog", "")
      and source.count("QMessageBox.") == 1)

shown = {}


def capture(dialog_type):
    def run(self):
        self.show()
        pump(0.1)
        shown[dialog_type] = self
        if SHOT:
            self.grab().save(f"{SHOT}_dialog_{dialog_type}.png")
        return 1 if dialog_type != "cancel" else 0
    return run


real_exec_dialog = dialogs.ChuiDialog.exec
dialogs.ChuiDialog.exec = capture("confirm")
ok = dialogs.confirm(w, "Delete chat", "Delete “Conversation 3”?", "This cannot be undone.", accept_text="Delete", destructive=True)
confirm_dialog = shown["confirm"]
check("confirm returns the choice", ok is True)
check("destructive confirm: red Delete, Cancel is the default", confirm_dialog.accept_button._danger and confirm_dialog.focusWidget() is confirm_dialog.reject_button)
check("dialog text readable under dark mode (≥ 4.5:1)",
      all(text_contrast(label) >= 4.5 for label in confirm_dialog.findChildren(QLabel) if label.isVisible() and label.text()),
      [round(text_contrast(label), 2) for label in confirm_dialog.findChildren(QLabel) if label.isVisible() and label.text()])

dialogs.ChuiDialog.exec = capture("rename")
text, accepted = dialogs.ask_text(w, "Rename chat", "Chat title", "Old title")
check("rename dialog returns its text", accepted and text == "Old title")
rename_dialog = shown["rename"]
check("rename field readable (≥ 4.5:1)", text_contrast(rename_dialog.input) >= 4.5, round(text_contrast(rename_dialog.input), 2))
dialogs.ChuiDialog.exec = real_exec_dialog

menu = QMenu(w)
menu.addAction("Rename")
menu.addAction("Delete")
menu.popup(w.mapToGlobal(QPoint(100, 100)))
pump(0.2)
check("menus readable under dark mode (≥ 4.5:1)", text_contrast(menu) >= 4.5, round(text_contrast(menu), 2))
menu.close()

# chat page uses the themed hooks
chat_page = w.page("chat")
called = []
dialogs.ChuiDialog.exec = lambda self: (called.append(self.windowTitle()), 0)[1]
chat_page.confirm_delete("x")
chat_page.ask_title("y")
chat_page.show_notice("Chat is busy", "z")
dialogs.ChuiDialog.exec = real_exec_dialog
check("chat delete/rename/busy use ChuiDialog", called == ["Delete chat", "Rename chat", "Chat is busy"], called)

# ---- review regressions
w.resize(1300, 800)
nav.go("home")
pump(0.3)
sb.open_search()
sb.chat_search.setText("Conversation 1")
pump(0.1)
sb.recents_toggle.click()
pump(0.4)
check("toggling Recents mid-search ends the search; shown == saved",
      not sb.is_searching() and sb.chat_search.text() == ""
      and sb.recents_section.is_expanded() == sb._state.flag("sidebar/recents_expanded", True))
sb.recents_toggle.click()
pump(0.4)

home = w.page("home")
fresh_window = MainWindow()
fresh_window.show()
fresh_window.resize(1100, 680)
pump(0.4)
expected = fresh_window.page("home")._quick_descriptions[0].isVisible()
fresh_window.close()
for start in ((1920, 1080), (1400, 600), (870, 600)):
    w.resize(*start)
    pump(0.3)
    w.resize(1100, 680)
    pump(0.4)
    shown_now = home._quick_descriptions[0].isVisible()
    check(f"quick descriptions don't depend on resize history ({start[0]}x{start[1]} → 1100x680)", shown_now == expected, (shown_now, expected))

import random  # noqa: E402

random.seed(7)
fresh_window = MainWindow()
fresh_window.show()
fresh_window.resize(1100, 600)
pump(0.4)
reference = (fresh_window.page("home")._quick_descriptions[0].isVisible(), fresh_window.page("home").bottom_row.height())
fresh_window.close()
mismatches = 0
for _ in range(15):
    for _ in range(random.randint(1, 6)):
        w.resize(random.randint(860, 1920), random.randint(600, 1080))
        if random.random() < 0.5:
            pump(0.03)
    w.resize(1100, 600)
    pump(0.3)
    state = (home._quick_descriptions[0].isVisible(), home.bottom_row.height())
    mismatches += state != reference
check("Home at 1100x600 is identical after random resize histories", mismatches == 0, mismatches)
check("all quick descriptions agree", len({label.isVisible() for label in home._quick_descriptions}) == 1)

w.move(-1200, 50)
pump(0.1)
placed = {}
dialogs.ChuiDialog.exec = lambda self: (self.show(), pump(0.1), placed.setdefault("g", self.frameGeometry()), 0)[-1]
dialogs.notice(w, "Off screen", "Where am I?")
dialogs.ChuiDialog.exec = real_exec_dialog
area = w.screen().availableGeometry()
check("dialog is clamped onto the screen", area.contains(placed["g"]), (placed["g"].getRect(), area.getRect()))
w.move(0, 0)

nav.go("chat", chat_id=int(repo.list_chats()[0]["id"]))
pump(0.3)
view = w.page("chat").view
check("title bar shadow lets the mouse through; wheel over the bar scrolls the chat", view._bar_shadow.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) and view.header.wheel_target is view.scroll.verticalScrollBar())
view.set_title("A very long title " * 10)
pump(0.05)
check("long chat titles are elided with a tooltip", view.title.text().endswith("…") and view.title.toolTip().startswith("A very long title")
      and view.title.fontMetrics().horizontalAdvance(view.title.text()) <= view.title.width())

if SHOT:
    for size in ((1500, 900), (1250, 800), (m.width(), m.height())):
        w.resize(*size)
        for page in ("home", "settings"):
            nav.go(page)
            pump(0.3)
            w.grab().save(f"{SHOT}_{page}_{size[0]}x{size[1]}.png")
        nav.go("chat", chat_id=int(repo.list_chats()[0]["id"]))
        pump(0.3)
        w.grab().save(f"{SHOT}_chat_{size[0]}x{size[1]}.png")

failed = [r for r in results if not r[1]]
for name, ok, detail in results:
    if not ok:
        print(f"FAIL {name}  [{detail}]")
print(f"SHELL: {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
