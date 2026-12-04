"""Sidebar behaviour test (Batch 4.1, updated for 4.2): menu, More,
Recents (every chat, no Show all), header search, chat options, highlight rules,
persistence, top bar, Ctrl+K.

Runs headless with a stubbed model; never touches your real data.

    python tests/test_sidebar.py .              (from the project root)
    python tests/test_sidebar.py . shots/v41    (also saves screenshots)
"""
import os
import sys
import tempfile
import time

ROOT = sys.argv[1]
SHOT = sys.argv[2] if len(sys.argv) > 2 else None
DATA = tempfile.mkdtemp()
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_DATA_DIR"] = DATA
os.environ["OLLAMA_MODEL"] = "fake-model"
sys.path.insert(0, ROOT)

from PySide6.QtCore import QCoreApplication, QEvent, QPointF  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QEnterEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

import app.services.ollama_client as svc  # noqa: E402


def fake_chat(self, messages):
    time.sleep(0.25)
    return f"echo: {messages[-1]['content']}"


svc.OllamaClient.chat = fake_chat
svc.OllamaClient.chat_with_usage = lambda self, messages, **kw: __import__('app.services.ollama_client', fromlist=['ChatResult']).ChatResult(content=self.chat(messages))

from ui.components.nav_row import NavRow  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(0.01)


def visible(widget):
    return widget.isVisible() and not widget.visibleRegion().isEmpty()


w = MainWindow()
w.resize(1500, 900)
w.show()
pump(0.4)
nav, sb, chat, home = w.navigator, w.sidebar, w.page("chat"), w.page("home")
repo = w.core.chats

# ---- menu structure
check("chat and settings not in the menu", set(sb._menu_rows) == {"home", "notes", "files", "apps", "productivity", "calendar"}, sorted(sb._menu_rows))
check("pinned rows visible", all(visible(sb.menu_row(m)) for m in ("home", "notes", "files")))
check("More closed by default hides extras", sb.more_section is not None and not sb.more_section.is_expanded() and not visible(sb.menu_row("apps")))
check("Home row active at start", sb.menu_row("home").is_active())
check("chat page has no conversation panel", not hasattr(chat, "panel"))
check("modules card excludes chat", all(r.findChild(type(r)) is None or True for r in home.modules_card._row_widgets) and home.modules_card.row_count() == len(w.registry) - 2, home.modules_card.row_count())

# ---- More slide + "you are here" stand-in
nav.go("calendar")
pump(0.3)
check("closed More shows current extra page", visible(sb._more_current) and sb._more_current.text() == "Calendar" and sb._more_current.is_active())
sb.more_row.click()
pump(0.4)
check("More opens", sb.more_section.is_expanded() and visible(sb.menu_row("apps")) and not sb._more_current.isVisible())
check("Calendar row active inside More", sb.menu_row("calendar").is_active())
sb.more_row.click()
pump(0.4)
check("More closes again, stand-in returns", not sb.more_section.is_expanded() and visible(sb._more_current))
nav.go("home")
pump(0.1)
check("stand-in hides off More pages", not sb._more_current.isVisible())

# ---- settings gear
sb.settings_button.click()
pump(0.1)
check("gear opens Settings", nav.current == "settings" and sb.settings_button._highlighted)
nav.go("home")
pump(0.05)
check("gear un-highlights", not sb.settings_button._highlighted)

# ---- top bar + Ctrl+K
nav.go("notes")
pump(0.05)
check("top bar visible on Notes", w.top_bar.isVisible())
nav.go("chat", new=True)
pump(0.05)
check("top bar hidden on Chat", not w.top_bar.isVisible())
w.focus_command()
pump(0.05)
check("Ctrl+K on Chat focuses composer", QApplication.focusWidget() is chat.view.input)
check("New chat row active on blank chat", sb.new_chat_row.is_active())

# ---- recents: create 6 chats
for text in ["one", "two", "three", "four", "five", "six"]:
    nav.go("chat", new=True, text=text)
    pump(0.5)
ids = [int(r["id"]) for r in repo.list_chats()]
check("6 chats exist", len(ids) == 6, ids)
listed = [r.chat_id for r in sb._layout_rows(sb._chat_layout)]
check("Recents lists every chat, newest first", listed == ids, listed)
check("no Show all / Show less anywhere", not hasattr(sb, "show_all_row") and not any("Show all" in (r.text() or "") or "Show less" in (r.text() or "") for r in sb.findChildren(NavRow)))
check("open chat row active", sb.chat_row(ids[0]).is_active() and not sb.new_chat_row.is_active())
check("rows are full height", all(sb.chat_row(i).height() >= 44 for i in ids))
check("all six rows visible", all(visible(sb.chat_row(i)) for i in ids))

# search lives in the Recents header (Batch 4.2)
check("search field hidden until asked for", not sb.chat_search.isVisible() and not sb.search_section.is_expanded())
sb.search_button.click()
pump(0.4)
check("🔍 slides the search open and focuses it", sb.search_section.is_expanded() and visible(sb.chat_search) and QApplication.focusWidget() is sb.chat_search)
first_row = sb._layout_rows(sb._chat_layout)[0]
check("search field sits above the first chat row", sb.chat_search.mapTo(sb, sb.chat_search.rect().bottomLeft()).y() < first_row.mapTo(sb, first_row.rect().topLeft()).y())
sb.chat_search.setText("six")
pump(0.05)
check("search covers the top chats too", sb.chat_row(ids[0]).isVisible() and not any(sb.chat_row(i).isVisible() for i in ids[1:]) and not sb._search_empty.isVisible())
sb.chat_search.setText("one")
pump(0.05)
check("search finds an older chat", visible(sb.chat_row(ids[5])) and not sb.chat_row(ids[4]).isVisible())
sb.chat_search.setText("o")
pump(0.05)
shown = [r.chat_id for r in sb._layout_rows(sb._chat_layout) if r.isVisible()]
check("results are one flat list across all chats", set(shown) == {int(c["id"]) for c in repo.list_chats() if "o" in c["title"].lower()}, shown)
sb.chat_search.setText("zzz")
pump(0.05)
check("search empty state", sb._search_empty.isVisible())
QTest.keyClick(sb.chat_search, Qt.Key.Key_Escape)
pump(0.4)
check("Esc clears, closes and restores the list", sb.chat_search.text() == "" and not sb.search_section.is_expanded() and sb.recents_section.is_expanded() and all(visible(sb.chat_row(i)) for i in ids))
sb.menu_row("home").setFocus()
QTest.keyClick(sb.menu_row("home"), Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
pump(0.4)
check("Ctrl+F in the sidebar opens search", sb.search_section.is_expanded() and QApplication.focusWidget() is sb.chat_search)
sb.close_search()
pump(0.4)

# the open chat is always in the list
nav.go("chat", chat_id=ids[5])
pump(0.2)
check("oldest chat opens: listed and active", visible(sb.chat_row(ids[5])) and sb.chat_row(ids[5]).is_active())
nav.go("chat", chat_id=ids[1])
pump(0.2)
check("another chat opens: highlight moves", sb.chat_row(ids[1]).is_active() and not sb.chat_row(ids[5]).is_active())

# recents collapse keeps the open chat visible
sb.recents_toggle.click()
pump(0.4)
check("Recents collapses", not sb.recents_section.is_expanded())
check("open chat stays visible when Recents is closed", visible(sb._chat_current) and sb._chat_current.chat_id == ids[1] and sb._chat_current.is_active())
sb.recents_toggle.click()
pump(0.4)
check("Recents reopens, stand-in hides", sb.recents_section.is_expanded() and not sb._chat_current.isVisible())

# ⋯ options: hover shows, rename/delete via events
row = sb.chat_row(ids[2])
check("⋯ hidden on idle row", not row.options_button.isVisible())
row.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
check("⋯ shows on hover", row.options_button.isVisible())
row.leaveEvent(QEvent(QEvent.Type.Leave))
check("⋯ shows on the open chat", sb.chat_row(ids[1]).options_button.isVisible())

chat.ask_title = lambda current: ("Renamed from sidebar", True)
w.events.chat_rename_requested.emit(ids[2])
pump(0.1)
check("rename via sidebar request", repo.get_chat(ids[2])["title"] == "Renamed from sidebar" and sb.chat_row(ids[2]).text() == "Renamed from sidebar")

chat.confirm_delete = lambda title: True
busy_notices = []
chat.show_notice = lambda title, message: busy_notices.append(title)
w.events.chat_delete_requested.emit(ids[1])
pump(0.1)
check("delete open chat via sidebar request", repo.get_chat(ids[1]) is None and chat.current_chat_id is None and sb.new_chat_row.is_active())

# busy: dot on replying chat, delete blocked
nav.go("chat", chat_id=ids[0])
chat.send("slow")
pump(0.05)
r0 = sb.chat_row(ids[0])
check("busy row flagged", r0._busy)
w.events.chat_delete_requested.emit(ids[0])
pump(0.05)
check("delete of replying chat refused with a notice", repo.get_chat(ids[0]) is not None and len(busy_notices) == 1)
pump(0.6)
check("busy cleared", not sb.chat_row(ids[0])._busy)

# keyboard: closed sections are not Tab stops; Tab order follows the sidebar
sb.more_section.set_expanded(False, animate=False)
pump(0.1)
check("closed More rows are not Tab stops", not sb.menu_row("apps").isVisible() and not sb.chat_search.isVisible())
order, widget = [], sb.new_chat_row
for _ in range(30):
    widget = widget.nextInFocusChain()
    while not (widget.isVisible() and widget.focusPolicy() & Qt.FocusPolicy.TabFocus):
        widget = widget.nextInFocusChain()
    order.append(widget)
    if widget is sb.settings_button:
        break
names = [getattr(x, "text", lambda: x.objectName())() or x.objectName() for x in order]
top_rows = sb._layout_rows(sb._chat_layout)
check("Tab goes through visible sidebar rows in order", order[:4] == [sb.menu_row("home"), sb.menu_row("notes"), sb.menu_row("files"), sb.more_row] and all(r in order for r in top_rows) and order.index(sb.recents_toggle) < order.index(top_rows[0]) < order.index(sb.settings_button) and order[-1] is sb.settings_button, names)
sb.menu_row("files").setFocus()
QTest.keyClick(sb.menu_row("files"), Qt.Key.Key_Return)
pump(0.05)
check("Enter activates a row", nav.current == "files")

# persistence of section state
sb.more_row.click()
pump(0.4)
w2 = MainWindow()
w2.show()
pump(0.3)
check("More state persists", w2.sidebar.more_section.is_expanded())
w2.close()

if SHOT:
    nav.go("chat", chat_id=ids[0])
    pump(0.3)
    w.grab().save(SHOT + "_chat.png")
    nav.go("files")
    pump(0.3)
    w.grab().save(SHOT + "_files.png")
    nav.go("home")
    pump(0.3)
    w.grab().save(SHOT + "_home.png")

failed = [r for r in results if not r[1]]
for name, ok, detail in results:
    if not ok:
        print(f"FAIL {name}  [{detail}]")
print(f"SIDEBAR: {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
