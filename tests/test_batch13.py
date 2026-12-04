"""Batch 13 checks: Settings label alignment, the gear spin, the chat header
(Ollama line + context pill) and the thinking bubble staying last.

    python tests/test_batch13.py .          (from the project root)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_MODEL"] = "stub"
os.environ["CHUI_ANIMATIONS"] = "1"
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication(sys.argv)

import app.services.ollama_client as svc  # noqa: E402

svc.OllamaClient.is_online = lambda self: True
svc.OllamaClient.get_version = lambda self: "0.9.9"
svc.OllamaClient.list_model_names = lambda self: ["stub", "llama3"]

from app.core.context import build_core_context  # noqa: E402
from ui.components.chat_view import ChatView  # noqa: E402
from ui.components.form_controls import SelectField, TextArea, TextField, form_row  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


# ------------------------------------------------------------------ labels

host = QWidget()
host.resize(900, 600)
from PySide6.QtWidgets import QVBoxLayout  # noqa: E402

lay = QVBoxLayout(host)
rows = {}
for name, control in (
    ("text", TextField("x")),
    ("select", SelectField([("a", "Alpha")])),
    ("area", TextArea("x", height=130)),
):
    rows[name] = (form_row(name, control), control)
    lay.addWidget(rows[name][0])
host.show()
pump(0.3)


def label_of(row):
    return row.findChild(type(row.findChild(object)), "settings_label") or [w for w in row.findChildren(QWidget) if w.objectName() == "settings_label"][0]


for key in ("text", "select"):
    row, control = rows[key]
    label = [w for w in row.findChildren(QWidget) if w.objectName() == "settings_label"][0]
    top_label = label.mapTo(host, label.rect().center()).y()
    top_ctrl = control.mapTo(host, control.rect().center()).y()
    check(f"label sits level with a one-line {key} field (centres within 2px)", abs(top_label - top_ctrl) <= 2, (top_label, top_ctrl))

row, control = rows["area"]
label = [w for w in row.findChildren(QWidget) if w.objectName() == "settings_label"][0]
check("a tall box keeps its label up at the first line, not mid-box", label.height() < control.height() // 2 + 10 and label.mapTo(host, label.rect().topLeft()).y() <= control.mapTo(host, control.rect().topLeft()).y() + 2, (label.height(), control.height()))

import ui.theme as theme  # noqa: E402

css = theme.__dict__.get("APP_STYLESHEET") or ""
if not css:
    for name, value in vars(theme).items():
        if isinstance(value, str) and "QLabel#settings_label" in value:
            css = value
if not css:
    for name, fn in vars(theme).items():
        if callable(fn) and name.startswith(("build", "stylesheet", "app_style")):
            try:
                css = fn()
            except TypeError:
                pass
section = css.split("QLabel#settings_label")[1][:120] if "QLabel#settings_label" in css else ""
check("label font is bigger and bolder (14px, semi-bold)", "font-size: 14px" in section and "font-weight: 600" in section, section)
host.close()

# ------------------------------------------------------------------ gear + header on the real window

core = build_core_context()
w = MainWindow(core=core)
w.resize(1250, 800)
w.show()
pump(0.5)
gear = w.sidebar.settings_button

check("gear starts upright", gear.icon_angle() == 0.0)
w.navigator.go("settings")
pump(0.15)
mid = gear.icon_angle()
check("opening Settings starts turning the gear (not an instant jump)", 0.0 < mid < 360.0, mid)
pump(0.8)
check("after opening it has made one full turn and rests at 360", abs(gear.icon_angle() - 360.0) < 0.5, gear.icon_angle())

w.navigator.go("home")
pump(0.15)
back = gear.icon_angle()
check("leaving Settings turns it back the other way", back < 360.0 - 0.5, back)
pump(0.8)
check("and it ends upright again", abs(gear.icon_angle()) < 0.5, gear.icon_angle())

w.navigator.go("settings")
pump(0.2)
mid1 = gear.icon_angle()
w.navigator.go("home")
pump(0.08)
mid2 = gear.icon_angle()
check("switching away mid-turn reverses from where it is (no jump)", 0 < mid2 < mid1 + 60 and mid2 != 0.0, (mid1, mid2))
pump(0.9)
check("...and still ends upright", abs(gear.icon_angle()) < 0.5, gear.icon_angle())

os.environ["CHUI_ANIMATIONS"] = "0"
w.navigator.go("settings")
pump(0.1)
check("animations off: the gear just snaps, no spin", abs(gear.icon_angle() - 360.0) < 0.5, gear.icon_angle())
w.navigator.go("home")
pump(0.1)
check("animations off: and snaps back", abs(gear.icon_angle()) < 0.5, gear.icon_angle())
os.environ["CHUI_ANIMATIONS"] = "1"

# ---- chat header
w.navigator.go("chat", new=True)
pump(0.8)
page = w.pages_by_id["chat"]
view = page.view
status = view.header.status_line
check("header shows the Ollama line under the title", status.isVisible() and "Ollama online" in status.text() and "stub" in status.text(), status.text())
title_bottom = view.header.title.mapTo(view.header, view.header.title.rect().bottomLeft()).y()
status_top = status.mapTo(view.header, status.rect().topLeft()).y()
check("...and it is below the title", status_top >= title_bottom - 2, (title_bottom, status_top))

svc.OllamaClient.list_model_names = lambda self: []
page._refresh_ollama_status()
pump(0.6)
check("no models installed: the line says so, with the fix on hover",
      "no models installed" in status.text() and "ollama pull" in status.toolTip(), (status.text(), status.toolTip()))

svc.OllamaClient.list_model_names = lambda self: ["llama3"]
page._refresh_ollama_status()
pump(0.6)
check("chosen model missing: the line names it", "installed" in status.text() and "stub" in status.text() and "no models" not in status.text(), status.text())

def down(self):
    from app.core.errors import OllamaUnavailableError
    raise OllamaUnavailableError("Cannot reach Ollama.")

svc.OllamaClient.get_version = down
launcher = core.launcher
real_find = launcher.find_executable
launcher.find_executable = lambda: Path("/usr/bin/ollama")
page._refresh_ollama_status()
pump(0.6)
check("Ollama installed but down: the line says offline", "Ollama offline" in status.text(), status.text())
launcher.find_executable = lambda: None
page._refresh_ollama_status()
pump(0.6)
check("Ollama not installed: the line says so", "not installed" in status.text(), status.text())
launcher.find_executable = real_find

# context pill
from app.core.context import build_core_context as _b  # noqa: E402,F401
from types import SimpleNamespace  # noqa: E402

info = SimpleNamespace(percent=15, band="ok", used_tokens=1200, window=8192, summarised=False, memory_tokens=0,
                       pins_tokens=0, mode="rolling", slots=0, slots_used=0, passes=0)
if info is not None:
    view.set_context_info(info)
    pump(0.1)
    pill = view.header.meter
    check("context shows as a 'Context 15%' pill beside the menu button", pill.isVisible() and pill.objectName() == "context_pill" and "1,200 of 8,192" in pill.toolTip(), pill.toolTip())
    right_of_status = pill.mapTo(view.header, pill.rect().topLeft()).x() > status.mapTo(view.header, status.rect().topLeft()).x()
    check("...placed to the right of the title block, before the options button", right_of_status and pill.geometry().right() <= view.header.options_button.geometry().left() if view.header.options_button.isVisible() else right_of_status)
    view.set_context_info(None)
    check("no chat context: the pill hides", not view.header.meter.isVisible())

# ------------------------------------------------------------------ thinking stays last

cv = ChatView()
cv.resize(900, 700)
cv.show()
pump(0.2)
cv.show_thinking()
cv.add_message("user", "Kya haal hai")            # arrives after the thinking started
pump(0.1)


def order(view):
    items = []
    for i in range(view.message_layout.count()):
        item = view.message_layout.itemAt(i)
        widget = item.widget()
        if widget is None or widget is view.empty_state:
            continue
        items.append("thinking" if widget is view._thinking else "msg")
    return items


check("a message that lands after the thinking started goes ABOVE the thinking bubble", order(cv) == ["msg", "thinking"], order(cv))
cv.add_message("user", "second")
check("more messages keep the thinking bubble last", order(cv) == ["msg", "msg", "thinking"], order(cv))
cv.hide_thinking()
cv.add_message("assistant", "Reply")
check("when the reply arrives the bubble is gone and the reply is last", order(cv) == ["msg", "msg", "msg"], order(cv))
cv.show_thinking()
check("thinking shown later still goes at the bottom", order(cv) == ["msg", "msg", "msg", "thinking"], order(cv))

w.close()
bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 13: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
