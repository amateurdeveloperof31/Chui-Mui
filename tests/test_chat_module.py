"""Batch 7 chat module checks: attach flow, thumbnails, pins.

    python tests/test_chat_module.py .          (from the project root)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "0"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.services.ollama_client as svc  # noqa: E402

svc.OllamaClient.chat_with_usage = lambda self, messages, **kw: svc.ChatResult(content="I see it.", prompt_tokens=50)
app = QApplication(sys.argv)
from ui.main_window import MainWindow  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.6):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


png = DATA / "pic.png"
img = QImage(120, 80, QImage.Format.Format_RGB32)
img.fill(0x3278E8)
img.save(str(png))
txt = DATA / "notes.txt"
txt.write_text("hello")

w = MainWindow()
w.show()
w.resize(1250, 800)
page = w.pages_by_id["chat"]
core = w.core
w.navigator.go("chat", new=True)
pump(0.2)
notices = []
page.show_notice = lambda title, message: notices.append((title, message))
core.conversation._capabilities = type("C", (), {"get_active_model_snapshot": lambda s: type("S", (), {"supports_vision": True})()})()

page.pick_image = lambda: txt
page.attach_image()
check("a non-image is refused with a reason, no chip", notices and "Only images" in notices[-1][1] and not page.view.chip.isVisible())

page.pick_image = lambda: png
page.attach_image()
check("an image shows a chip in the composer", page.view.chip.isVisible() and page._pending_image == png)
page.view.chip.click()
check("clicking the chip removes it", not page.view.chip.isVisible() and page._pending_image is None)

page.attach_image()
page.send("What is this?")
pump(1.0)
bubbles = page.view._bubbles
check("the sent bubble shows the thumbnail and the chip clears", bubbles[0].image_label is not None and bubbles[0].image_label.pixmap() is not None and not page.view.chip.isVisible())
cid = page.current_chat_id
page.open_chat(cid)
pump(0.3)
check("reopening the chat restores the thumbnail from the store", page.view._bubbles[0].image_label is not None and page.view._bubbles[0].image_label.pixmap() is not None)
w.grab().save("/tmp/shots/b7_chat.png")

engine = core.conversation
engine.add_pin(cid, "Prefers metric units")
check("pin is stored and listed", [p["content"] for p in core.memories.get_active_pins(cid)] == ["Prefers metric units"])
pin_id = core.memories.get_active_pins(cid)[0]["id"]
page._ctx.core.conversation.remove_pin(pin_id)
check("pin can be removed", not core.memories.get_active_pins(cid))

page.session.is_busy()
w.close()
bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\n{len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
