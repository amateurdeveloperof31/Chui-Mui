"""Layout matrix: clipped text, crushed rows and overflow, across
scaling, fonts and window sizes.

Runs one subprocess per configuration (QT_SCALE_FACTOR must be set before
QApplication exists). For every page at the breakpoint sizes, and for
Home / Chat / Settings across a width sweep (minimum → 1920 in 40 px
steps, at the minimum height and at 900), it walks every widget whose
content is actually on screen and fails when:
  * a word-wrapped label is shorter than its text needs at its width
  * a single-line label is shorter than its text height
  * a fixed-height widget (rows, buttons) is squeezed below its height
  * a widget is squeezed below its minimum width
  * a widget sticks out of its parent or past the window edge
    (content inside a scroller is exempt: it is meant to extend)
  * a page scroller doesn't reach the window's top, right and bottom
  * Home scrolls as a page, or the window shrinks below its minimum

usage (from the project root):
    python tests/layout_matrix.py .                 full matrix (~2 min)
    python tests/layout_matrix.py . <scale> <boost> one configuration

Headless (offscreen); uses a throwaway data folder, never your real data.
"""
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = sys.argv[1]
SCALES = ["1", "1.25", "1.5"]
FONT_BOOSTS = ["1.0", "1.15"]
SWEEP_STEP = 40
SWEEP_PAGES = ("home", "chat", "settings")

if len(sys.argv) == 2:
    failures = 0
    for scale in SCALES:
        for boost in FONT_BOOSTS:
            r = subprocess.run(
                [sys.executable, __file__, ROOT, scale, boost],
                capture_output=True, text=True, timeout=300,
            )
            out = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if "propagateSizeHints" not in l)
            ok = r.returncode == 0
            failures += not ok
            print(f"scale {scale:>4}  fonts x{boost}: {'PASS' if ok else 'FAIL'}")
            if not ok:
                print("   " + out.strip().replace("\n", "\n   ")[:3000])
    print("LAYOUT MATRIX", "OK" if not failures else f"FAILED ({failures})")
    sys.exit(1 if failures else 0)

scale, boost = sys.argv[2], float(sys.argv[3])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = scale
os.environ["CHUI_DATA_DIR"] = tempfile.mkdtemp()
os.environ["OLLAMA_MODEL"] = "fake-model"
sys.path.insert(0, ROOT)

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QLabel, QScrollArea, QSizePolicy, QWidget  # noqa: E402

app = QApplication(sys.argv)

import ui.theme as theme  # noqa: E402

if boost != 1.0:
    theme.APP_STYLE = re.sub(
        r"font-size:\s*(\d+)px",
        lambda m: f"font-size: {round(int(m.group(1)) * boost)}px",
        theme.APP_STYLE,
    )

from ui.main_window import MainWindow  # noqa: E402


def pump(seconds=0.25):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(0.01)


w = MainWindow()
repo = w.core.chats
for title in ["Hola", "Hello", "Helo", "Helo again", "A rather long chat title about planning the Vaartaa merge",
              "Tea", "Notes from Monday", "Release checklist"]:
    cid = repo.create_chat(title)
    repo.add_user_message(cid, title)
    repo.add_assistant_message(cid, "Reply to " + title)
w.events.chats_changed.emit()
w.show()

problems: list[str] = []


def describe(widget: QWidget) -> str:
    parts = []
    node = widget
    while node is not None and len(parts) < 4:
        parts.append(node.objectName() or type(node).__name__)
        node = node.parentWidget()
    return " < ".join(parts)


def audit(where: str) -> None:
    for widget in w.findChildren(QWidget):
        if not widget.isVisible() or widget.visibleRegion().isEmpty():
            continue

        h = widget.height()

        if isinstance(widget, QLabel) and widget.text().strip() and not widget.pixmap().isNull() is False:
            pass

        if isinstance(widget, QLabel) and widget.text().strip():
            if widget.wordWrap():
                need = widget.heightForWidth(widget.width())
                if need > 0 and h + 1 < need:
                    problems.append(f"{where}: wrapped text clipped {h}<{need}px: {describe(widget)} '{widget.text()[:40]}'")
            else:
                need = widget.fontMetrics().height()
                if h + 1 < need:
                    problems.append(f"{where}: text clipped {h}<{need}px: {describe(widget)} '{widget.text()[:40]}'")

        policy = widget.sizePolicy().verticalPolicy()
        hint = widget.sizeHint().height()
        fixed_min = widget.minimumHeight()
        if fixed_min > 0 and h + 1 < fixed_min:
            problems.append(f"{where}: squeezed below minimum {h}<{fixed_min}px: {describe(widget)}")
        elif policy == QSizePolicy.Policy.Fixed and hint > 0 and h + 1 < hint and widget.maximumHeight() >= hint:
            problems.append(f"{where}: fixed-height widget crushed {h}<{hint}px: {describe(widget)}")


def in_scroller(widget: QWidget) -> bool:
    node = widget.parentWidget()
    while node is not None:
        parent = node.parentWidget()
        if isinstance(parent, QAbstractScrollArea) and node is parent.viewport():
            return True
        node = parent
    return False


def window_rect(widget: QWidget) -> QRect:
    return QRect(widget.mapTo(w, QPoint(0, 0)), widget.size())


def audit_overflow(where: str) -> None:
    bounds = QRect(0, 0, w.width(), w.height()).adjusted(-1, -1, 1, 1)
    for widget in w.findChildren(QWidget):
        if widget.isWindow() or not widget.isVisible() or in_scroller(widget):
            continue
        if widget.width() + 1 < widget.minimumWidth():
            problems.append(f"{where}: squeezed below minimum width {widget.width()}<{widget.minimumWidth()}px: {describe(widget)}")
        if not bounds.contains(window_rect(widget)):
            problems.append(f"{where}: past the window edge {window_rect(widget).getRect()}: {describe(widget)}")
            continue
        parent = widget.parentWidget()
        if parent is not None and not parent.isWindow():
            inside = QRect(0, 0, parent.width(), parent.height()).adjusted(-1, -1, 1, 1)
            if not inside.contains(widget.geometry()):
                problems.append(f"{where}: outside its parent {widget.geometry().getRect()} in {parent.size().toTuple()}: {describe(widget)}")


def audit_page(where: str, module_id: str) -> None:
    page = w.page(module_id)
    content = w.content
    page_scrolls = [a for a in page.findChildren(QScrollArea) if a.property("page_scroll") and a.isVisible()]

    if module_id == "home":
        if page_scrolls or any(a.isVisible() and a.objectName() not in ("card_scroll",) for a in page.findChildren(QScrollArea)):
            problems.append(f"{where}: Home has a page-level scroller")
        if window_rect(page).bottom() > w.height():
            problems.append(f"{where}: Home taller than the window")
        return

    for area in page_scrolls:
        r = window_rect(area)
        edges = {
            "top": r.top() == 0,
            "right": r.right() == w.width() - 1,
            "bottom": r.bottom() == w.height() - 1,
            "left": r.left() == window_rect(content).left(),
        }
        missing = [k for k, ok in edges.items() if not ok]
        if missing:
            problems.append(f"{where}: page scroller stops short of the {', '.join(missing)} edge {r.getRect()}: {describe(area)}")


def visit(width: int, height: int, modules) -> None:
    w.resize(width, height)
    pump(0.12)
    for module_id in modules:
        if module_id == "chat":
            w.navigator.go("chat", chat_id=repo.list_chats()[0]["id"])
        else:
            w.navigator.go(module_id)
        pump(0.12)
        where = f"{width}x{height} {module_id} ({w.layout_mode()})"
        audit(where)
        audit_overflow(where)
        audit_page(where, module_id)


# ---- minimum size is enforced
min_w, min_h = w.minimum_window.width(), w.minimum_window.height()
w.resize(300, 300)
pump(0.2)
if (w.width(), w.height()) != (min_w, min_h):
    problems.append(f"window shrank to {w.width()}x{w.height()}, below its minimum {min_w}x{min_h}")
if min_w > 900 or min_h > 640:
    problems.append(f"minimum window {min_w}x{min_h} is larger than the narrow layout should need")

# ---- every page at the breakpoints
SIZES = [(min_w, min_h), (1099, 700), (1100, 760), (1399, 800), (1400, 800), (1920, 1080)]
for width, height in SIZES:
    visit(width, height, w.registry.ids())

    # Expanded sidebar sections, where they exist (Batch 4.1+).
    sidebar = w.sidebar
    for name in ("more_section", "recents_section", "all_chats_section"):
        section = getattr(sidebar, name, None)
        if section is not None:
            section.set_expanded(True, animate=False)
    pump(0.3)
    w.navigator.go("chat", chat_id=repo.list_chats()[-1]["id"])
    pump(0.3)
    audit(f"{width}x{height} sidebar-expanded")
    audit_overflow(f"{width}x{height} sidebar-expanded")
    for name in ("more_section", "recents_section", "all_chats_section"):
        section = getattr(sidebar, name, None)
        if section is not None:
            section.set_expanded(name == "recents_section", animate=False)
    pump(0.2)

# ---- width sweep
for height in (min_h, 900):
    for width in list(range(min_w, 1921, SWEEP_STEP)) + [1920]:
        visit(width, height, SWEEP_PAGES)

unique = list(dict.fromkeys(problems))
for p in unique[:40]:
    print(p)
print(f"{len(unique)} problem(s)")
sys.exit(1 if unique else 0)
