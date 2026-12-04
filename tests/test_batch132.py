"""Batch 13.2 checks: the nested-effect painting fix, the spring-style send
slide, the thinking bubble surviving chat/page changes, and the per-chat
`busy` flag the phone reads.

    python tests/test_batch132.py .          (from the project root)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "1"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_MODEL"] = "stub"
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtCore import QtMsgType, qInstallMessageHandler  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame  # noqa: E402

app = QApplication(sys.argv)

warnings = []


def handler(kind, context, message):
    if "QPainter" in message or "QWidgetEffect" in message or "QGraphicsEffect" in message:
        warnings.append(message)


qInstallMessageHandler(handler)

import app.services.ollama_client as svc  # noqa: E402

svc.OllamaClient.is_online = lambda self: True
svc.OllamaClient.get_version = lambda self: "0.9.9"
svc.OllamaClient.list_model_names = lambda self: ["stub"]
svc.OllamaClient.summarize = lambda self, *a, **k: "- summary"
REPLY_DELAY = {"s": 9.0}


def slow_chat(self, messages, **kw):
    time.sleep(REPLY_DELAY["s"])
    return svc.ChatResult(content="Reply.", prompt_tokens=10)


svc.OllamaClient.chat_with_usage = slow_chat

from ui.components.chat_view import ChatView, ThinkingBubble  # noqa: E402
from ui.components.message_motion import NO_LIMIT, SLIDE_IN_MS, SlideEffect  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.004)


def rows(view):
    out = []
    for i in range(view.message_layout.count()):
        w = view.message_layout.itemAt(i).widget()
        if w is not None and w is not view.empty_state:
            out.append(w)
    return out


# ------------------------------------------------------------------ the slide is soft, not a snap

view = ChatView()
view.resize(900, 700)
view.show()
pump(0.2)
for i in range(6):
    view.add_message("assistant", f"earlier {i}")

view.add_message("user", "Kya haal hai Chui", animate=True)
row = rows(view)[-1]
bubble = row.findChildren(QFrame)[0]
effect = bubble.graphicsEffect()
check("a live bubble carries the slide effect (fade + scale + lift in one)", isinstance(effect, SlideEffect))

samples = []
progress = []
t0 = time.time()
while time.time() - t0 < (SLIDE_IN_MS / 1000 + 0.2):
    pump(0.008)
    samples.append((time.time() - t0, row.height()))
    e = bubble.graphicsEffect()
    if isinstance(e, SlideEffect):
        progress.append(e.progress())
final = row.height()


def time_to(fraction):
    for t, h in samples:
        if h >= final * fraction:
            return t
    return None


t50, t90 = time_to(0.5), time_to(0.9)
check("it is not front-loaded: half the height takes 120ms+, nine-tenths 250ms+",
      t50 is not None and t90 is not None and t50 >= 0.12 and t90 >= 0.25, (t50, t90))
check("the lift/scale spring overshoots a little and then settles", max(progress) > 1.0 and abs(progress[-1] - 1.0) < 0.06, (max(progress), progress[-1]))
check("when done the effect is gone and the row is free", bubble.graphicsEffect() is None and row.maximumHeight() == NO_LIMIT)
check("your bubble grows from its bottom-right, a reply's from its bottom-left", effect._anchor_right is True)
view.add_message("assistant", "reply", animate=True)
reply_effect = rows(view)[-1].findChildren(QFrame)[0].graphicsEffect()
check("...replies anchor left", isinstance(reply_effect, SlideEffect) and reply_effect._anchor_right is False)
pump(0.7)

# ------------------------------------------------------------------ no painter errors (the nested effects bug)

warnings.clear()
v2 = ChatView()
v2.resize(900, 700)
v2.show()
pump(0.2)
v2.add_message("user", "hello", animate=True)
v2.show_thinking(animate=True)
pump(0.15)
tb = v2._thinking.findChild(ThinkingBubble)
check("while the thinking bubble slides in, its breathing steps aside (no nested effects)", tb._breath is None and tb.label.graphicsEffect() is None)
pump(0.8)
check("after it has settled, the breathing is back", tb._breath is not None and tb.label.graphicsEffect() is not None)
v2.set_thinking_text("Reading a file…")
pump(0.4)
v2.hide_thinking(animate=True)
v2.add_message("assistant", "Done", animate=True)
pump(0.9)
check("a full send -> thinking -> reply cycle paints with no QPainter / effect warnings", not warnings, warnings[:3])

# the thinking bubble keeps its own slide when your message is added right after
v3 = ChatView()
v3.resize(900, 700)
v3.show()
pump(0.2)
v3.show_thinking(animate=True)
v3.add_message("user", "late", animate=True)
heights = []
for _ in range(10):
    pump(0.02)
    heights.append(rows(v3)[-1].height())
check("the thinking bubble opens gradually (it is not snapped by the next message)", heights[0] < heights[-1] * 0.7 and heights == sorted(heights), heights)
pump(0.7)

# ------------------------------------------------------------------ thinking survives moving around (real window)

from app.core.context import build_core_context  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

core = build_core_context()
w = MainWindow(core=core)
w.resize(1250, 800)
w.show()
pump(0.4)
w.navigator.go("chat", new=True)
pump(0.5)
page = w.pages_by_id["chat"]
page.send("hello")
pump(0.5)
a = page._current
check("sending shows the thinking bubble", page.view._thinking is not None)

w.navigator.go("chat", new=True)
pump(0.4)
check("a different chat has none", page.view._thinking is None)
w.navigator.go("chat", chat_id=a)
pump(0.5)
check("back in the waiting chat: the bubble is there again", page.view._thinking is not None)
tb = page.view._thinking.findChild(ThinkingBubble)
check("...and it is the live one (clock running, dots visible)", tb is not None and tb._clock._timer.isActive() and tb.dots.isVisible())

w.navigator.go("home")
pump(0.3)
w.navigator.go("settings")
pump(0.3)
w.navigator.go("chat", chat_id=a)
pump(0.5)
check("home -> settings -> chat: still there", page.view._thinking is not None)
w.navigator.go("chat")
pump(0.3)
check("coming back with no chat given: still there", page.view._thinking is not None and page._current == a)

# ------------------------------------------------------------------ the phone's busy flag

from fastapi.testclient import TestClient  # noqa: E402

from app.bridge.api import create_app  # noqa: E402
from app.bridge.identity import HostIdentity  # noqa: E402
from app.bridge.pairing import PairingService  # noqa: E402

identity = HostIdentity(DATA)
pairing = PairingService(core.devices, identity)
reg = pairing.register(pairing.start()["pairing_code"], "p1", "Pixel")
creds = {"X-Chui-Device-Id": "p1", "X-Chui-Auth-Token": reg["auth_token"]}
phone = TestClient(create_app(core, pairing, identity), client=("192.168.1.9", 5000))

body = phone.get(f"/chat/{a}", headers=creds).json()
check("/chat/{id} says busy while the desktop is working on that chat", body["busy"] is True, body)
listing = phone.get("/chats", headers=creds).json()
rows_ = listing if isinstance(listing, list) else listing.get("chats", [])
mine = [c for c in rows_ if c["id"] == a][0]
check("/chats carries it too", mine["busy"] is True)

pump(REPLY_DELAY["s"] + 1.0)
body = phone.get(f"/chat/{a}", headers=creds).json()
check("when the reply lands it flips to false", body["busy"] is False, body)
check("and the reply is there for the phone to fetch", any(m["role"] == "assistant" for m in phone.get(f"/chat/{a}/messages", headers=creds).json()))

other = phone.post("/chat/new", json={"title": "x"}, headers=creds).json()["chat"]
check("a chat nobody is working on is not busy", other["busy"] is False)

w.close()
bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 13.2: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
