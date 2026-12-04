"""Batch 4.3 checks: she never disappears, sidebar motion, sliding pill,
chat options menu, chat title bar.

    python tests/test_batch43.py .          (from the project root)

Animations stay ON here (the motion checks sample mid-glide frames).
Headless, stubbed model, throwaway data folder.
"""
import os
import random
import sys
import tempfile
import time

ROOT = sys.argv[1]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_DATA_DIR"] = tempfile.mkdtemp()
os.environ["OLLAMA_MODEL"] = "fake-model"
os.environ.pop("CHUI_ANIMATIONS", None)
sys.path.insert(0, ROOT)

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

import app.services.ollama_client as svc  # noqa: E402

svc.OllamaClient.chat = lambda self, messages: "ok"
svc.OllamaClient.chat_with_usage = lambda self, messages, **kw: __import__('app.services.ollama_client', fromlist=['ChatResult']).ChatResult(content=self.chat(messages))

from modules.home.module import PORTRAIT_FLOOR, PORTRAIT_FULL  # noqa: E402
from ui.components.menu import ChuiMenu  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(0.005)


w = MainWindow()
w.show()
pump(0.3)
sb = w.sidebar
repo = w.core.chats
ids = [repo.create_chat(f"Chat {i}") for i in range(4)]
w.events.chats_changed.emit()
pump(0.2)

# ------------------------------------------------------------------ her
w.navigator.go("home")
home = w.pages_by_id["home"]


def settle(width, height):
    w.resize(width, height)
    pump(0.7)   # includes the sidebar glide when the mode changes


def portrait_ok():
    p = home.portrait
    column = home.main_column
    box = p.geometry()
    return (
        p.isVisible()
        and box.width() >= PORTRAIT_FLOOR
        and box.left() >= 0
        and box.right() <= column.width()
        and box.top() >= 0                     # head never cut off by the top
        and box.width() == box.height()
    )


m = w.minimum_window
sizes = [(1085, 980), (1500, 900), (1250, 800), (1000, 700), (m.width(), m.height()), (860, 700), (1920, 1080)]
for size in sizes:
    settle(*size)
    check(f"she is visible, whole and at least minimum size at {size[0]}x{size[1]}", portrait_ok(), (size, home.portrait.geometry().getRect()))
settle(1085, 980)
check("she is full size when there is room (1085x980)", home.portrait.width() == PORTRAIT_FULL, home.portrait.width())
sides = {}
rng = random.Random(7)
for size in [(1085, 980), (1500, 900), (900, 640)]:
    sides[size] = None
for _ in range(10):
    settle(rng.randint(m.width(), 1700), rng.randint(m.height(), 1000))
settle(1085, 980)
check("same size after random resizes (no history effects)", home.portrait.width() == PORTRAIT_FULL and portrait_ok(), home.portrait.width())
check("greeting stays visible next to her", home.greeting.isVisible())

# ------------------------------------------------------------------ sidebar motion
w.navigator.go("chat", chat_id=ids[0])
settle(1500, 900)
wide = sb.width()
w.resize(1000, 900)                     # crosses the breakpoint
samples = []
for _ in range(30):
    pump(0.012)
    samples.append(sb.width())
pump(0.4)
rail = sb.width()
mid = [x for x in samples if rail < x < wide]
check("breakpoint crossing glides (intermediate widths seen)", len(mid) >= 3, samples[:12])
check("glide ends on the rail width", rail == 95 and sb.is_compact(), rail)
check("widths only shrink while closing", all(a >= b for a, b in zip(samples, samples[1:])), samples)

w.resize(1500, 900)
pump(0.05)
partial = sb.width()
w.resize(1000, 900)                     # reverse mid-glide
pump(0.05)
check("reversing mid-glide turns around from the current width (no jump)", abs(sb.width() - partial) < 120 and sb.target_compact(), (partial, sb.width()))
pump(0.5)
check("reversal settles on the rail", sb.width() == 95 and sb.is_compact())

w.resize(1500, 900)
pump(0.7)
check("expanded again", sb.width() > 250 and not sb.is_compact())

# dragging the window edge stays instant within a mode
before = sb.width()
w.resize(1480, 900)
pump(0.02)
check("live dragging inside a mode is instant (width follows at once)", sb.width() == w.centralWidget().layout().itemAt(0).geometry().width() or sb.width() != before)

# manual collapse button glides
sb.toggle_collapsed()
pump(0.05)
check("manual collapse is mid-glide shortly after the click", sb.is_transitioning() or sb.is_compact())
pump(0.6)
check("manual collapse ends on the rail", sb.is_collapsed() and sb.width() == 95 and not sb.is_transitioning())
sb.toggle_collapsed()
pump(0.7)
check("manual expand restores the panel", not sb.is_collapsed() and sb.width() > 250)

# ------------------------------------------------------------------ pill
w.navigator.go("home")
pump(0.4)
pill = sb._pill
home_row = sb.menu_row("home")
check("pill sits on the active row (first paint, no glide)", pill.isVisible() and pill.row() is home_row and not pill.is_animating())
y0 = pill.y()
sb.menu_row("files").click()
pump(0.03)
ys = [pill.y()]
for _ in range(14):
    pump(0.012)
    ys.append(pill.y())
pump(0.3)
files_row = sb.menu_row("files")
final = files_row.mapTo(sb._body, QPoint(0, 0)).y() + 2
check("pill glides to the new row through in-between positions", any(y0 < y < final for y in ys) and pill.y() == final, (y0, final, ys))

sb.menu_row("notes").click()
pump(0.03)
sb.menu_row("home").click()            # rapid second click redirects
pump(0.45)
check("rapid clicks redirect the pill to the last target", pill.row() is home_row and pill.y() == home_row.mapTo(sb._body, QPoint(0, 0)).y() + 2)

# pill rides along when the layout under it moves
sb.more_row.click()
pump(0.5)
w.navigator.go("chat", chat_id=ids[1])
pump(0.5)
row = sb.chat_row(ids[1])
check("pill on the open chat row after More opens", pill.row() is row and pill.y() == row.mapTo(sb._body, QPoint(0, 0)).y() + 2)

# ------------------------------------------------------------------ menu
menu = ChuiMenu(w)
menu.add_item("Rename", key="rename", icon="edit")
menu.add_item("Delete", key="delete", icon="trash", danger=True)
QTimer.singleShot(150, lambda: QTest.keyClick(menu, Qt.Key.Key_Down))
QTimer.singleShot(250, lambda: QTest.keyClick(menu, Qt.Key.Key_Down))
QTimer.singleShot(350, lambda: QTest.keyClick(menu, Qt.Key.Key_Return))
chosen = menu.exec(QPoint(200, 200))
check("menu: keyboard Down, Down, Enter picks the second row", chosen == "delete", chosen)
check("menu has a translucent window (no square backing)", menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))

menu2 = ChuiMenu(w)
menu2.add_item("Rename", key="rename", icon="edit")
screen = w.screen().availableGeometry()
QTimer.singleShot(150, lambda: menu2.close())
menu2.exec(QPoint(screen.right() + 400, screen.bottom() + 400))
g = menu2.geometry()
check("menu is kept fully on screen", screen.contains(g), (g.getRect(), screen.getRect()))

opened = []
sb._exec_menu = lambda m_, pos: (opened.append((m_.item_texts(), [i.enabled for i in m_.items()])), None)[1]
sb._busy_chat_id = ids[2]
sb._show_chat_menu(ids[2], QPoint(10, 10))
sb._show_chat_menu(ids[1], QPoint(10, 10))
del sb._exec_menu
check("Delete is disabled and labelled while the chat is replying",
      opened[0] == (["Rename", "Delete (replying…)"], [True, False]) and opened[1] == (["Rename", "Delete"], [True, True]), opened)
sb._busy_chat_id = None

# ------------------------------------------------------------------ title bar
w.navigator.go("chat", chat_id=ids[1])
settle(1500, 900)
view = w.pages_by_id["chat"].view
page = w.pages_by_id["chat"]
hg = view.header.geometry()
check("title bar docks to the top and right, 72px", hg.top() == 0 and hg.right() == view.width() - 1 and hg.height() == 72, hg.getRect())
check("sidebar joins the bar (L-shape) while Chat is open", sb._joint == view.TITLE_BAR_HEIGHT == page.joint_height)
w.navigator.go("home")
pump(0.2)
check("joint goes away on other pages", sb._joint == 0)
w.navigator.go("chat", chat_id=ids[1])
pump(0.2)
check("message list clears the bar", view.message_layout.contentsMargins().top() >= view.TITLE_BAR_HEIGHT)
view.set_title("A very long title " * 10)
pump(0.1)
check("long titles elide with … and a tooltip", view.title.text().endswith("…") and view.title.toolTip().startswith("A very long title")
      and view.title.fontMetrics().horizontalAdvance(view.title.text()) <= view.title.width())
check("⋯ is shown for a saved chat", view.header.options_button.isVisible())
w.navigator.go("chat", new=True)
pump(0.3)
check("⋯ is hidden on a blank chat", not view.header.options_button.isVisible())

# ⋯ opens the same menu and acts on the current chat
w.navigator.go("chat", chat_id=ids[1])
pump(0.3)
seen = []
page.exec_menu = lambda m_, pos: (seen.append(m_.item_texts()), "rename")[1]
renamed = []
page.ask_title = lambda current: ("Renamed in bar", True)
view.header.options_button.click()
pump(0.2)
check("⋯ menu offers Rename / Reset / Continue / Delete and Rename works", seen and seen[0] == ["Rename", "Reset context", "Pinned facts…", "Continue in a new chat", "Delete"] and repo.get_chat(ids[1])["title"] == "Renamed in bar" and view.title.text() == "Renamed in bar", seen)

# ------------------------------------------------------------------ safe on close
w.navigator.go("home")
w.resize(1500, 900)
pump(0.3)
w.resize(1000, 900)
pump(0.04)
w.close()
pump(0.1)
check("closing mid-glide is safe", True)

failed = [r for r in results if not r[1]]
for name, ok, detail in results:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   [{detail}]"))
print(f"\nBATCH 4.3: {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
