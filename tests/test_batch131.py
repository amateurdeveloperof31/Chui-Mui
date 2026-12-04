"""Batch 13.1 checks: messages that slide into place, and the living thinking bubble.

    python tests/test_batch131.py .          (from the project root)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "1"
os.environ["CHUI_DATA_DIR"] = tempfile.mkdtemp()
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

from ui.components.chat_view import ChatView, ThinkingBubble  # noqa: E402
from ui.components.message_motion import NO_LIMIT, SLIDE_IN_MS  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def make():
    view = ChatView()
    view.resize(900, 700)
    view.show()
    pump(0.2)
    return view


def rows(view):
    out = []
    for i in range(view.message_layout.count()):
        w = view.message_layout.itemAt(i).widget()
        if w is not None and w is not view.empty_state:
            out.append(w)
    return out


# ------------------------------------------------------------------ history is instant

view = make()
for i in range(30):
    view.add_message("user" if i % 2 == 0 else "assistant", f"History message number {i} " * 3)
pump(0.2)
check("loading history never animates (no motions, every row at full height)",
      not view._motions and all(r.maximumHeight() == NO_LIMIT for r in rows(view)))

# ------------------------------------------------------------------ a sent message slides in

view.scroll.verticalScrollBar().setValue(view.scroll.verticalScrollBar().maximum())
pump(0.1)
before = len(rows(view))
view.add_message("user", "Kya haal hai Chui", animate=True)
new_row = rows(view)[-1]
check("a live message starts at zero height (it is about to open)", new_row.maximumHeight() < 10 and len(rows(view)) == before + 1, new_row.maximumHeight())
heights = []
for _ in range(14):
    pump(0.03)
    heights.append(new_row.height())
check("it grows smoothly over several frames, not in one jump",
      len({h for h in heights}) >= 4 and heights == sorted(heights), heights)
pump(SLIDE_IN_MS / 1000 + 0.25)
final = new_row.height()
check("it ends at its full natural height with the animation cleaned up",
      final >= 30 and new_row.maximumHeight() == NO_LIMIT and not view._motions, final)
bubble = new_row.findChildren(__import__("PySide6.QtWidgets", fromlist=["QFrame"]).QFrame)[0]
check("the fade effect is removed afterwards (text stays crisp)", bubble.graphicsEffect() is None)

bar = view.scroll.verticalScrollBar()
check("your own message carried the view to the bottom", bar.maximum() - bar.value() <= 4, (bar.value(), bar.maximum()))

# ------------------------------------------------------------------ scrolled up: not yanked

bar.setValue(0)
pump(0.1)
view.add_message("assistant", "A reply while you were reading up top", animate=True)
pump(0.6)
check("a reply does not yank you down when you scrolled up to read", bar.value() < 40, bar.value())

view.add_message("user", "Sending something myself", animate=True)
pump(0.6)
check("but sending your own message does take you to the bottom", bar.maximum() - bar.value() <= 4, (bar.value(), bar.maximum()))

# ------------------------------------------------------------------ quick succession

view2 = make()
view2.add_message("user", "one", animate=True)
view2.add_message("user", "two", animate=True)
view2.add_message("user", "three", animate=True)
check("three quick messages: earlier slides are finished, at most one is still moving", len(view2._motions) <= 1, len(view2._motions))
pump(0.7)
check("...and all three settle at full height", all(r.maximumHeight() == NO_LIMIT and r.height() > 30 for r in rows(view2)))

# ------------------------------------------------------------------ the thinking bubble lives

view3 = make()
view3.add_message("user", "hello")
view3.show_thinking(animate=True)
pump(0.6)
thinking = view3._thinking.findChild(ThinkingBubble)
check("the thinking bubble is the animated kind", thinking is not None and thinking.objectName() == "chat_thinking_bubble")
check("its text no longer ends in a static ellipsis; the dots carry that", not thinking.label.toPlainText().endswith("…") and thinking.dots.isVisible())
check("the clock is running while it shows", thinking._clock._timer.isActive())

opacities = []
dots_t = []
for _ in range(25):
    pump(0.04)
    opacities.append(round(thinking._breath.opacity(), 3))
    dots_t.append(thinking.dots._t)
check("the text breathes (opacity changes, stays readable, never below 70%)",
      len(set(opacities)) > 5 and min(opacities) >= 0.70 and max(opacities) <= 1.0, (min(opacities), max(opacities)))
check("the dots' clock moves forward", dots_t[-1] > dots_t[0], (dots_t[0], dots_t[-1]))

# status text change fades in
thinking_row = view3._thinking
view3.set_thinking_text("Reading a file…")
pump(0.02)
check("a new status line is applied and fades in (starts dim)", thinking.label.toPlainText() == "Reading a file…" and thinking._breath.opacity() < 0.6, thinking._breath.opacity())
pump(0.4)
check("...and is back to normal strength after", thinking._breath.opacity() > 0.7)

# order still right
view3.add_message("user", "second message", animate=True)
order = ["thinking" if r is view3._thinking else "msg" for r in rows(view3)]
check("a late message still goes above the thinking bubble", order == ["msg", "msg", "thinking"], order)
pump(0.5)

# swapping to the reply
view3.hide_thinking(animate=True)
view3.add_message("assistant", "Main badhiya hoon!", animate=True)
check("while the reply opens, the thinking row is closing (not popped out)", thinking_row in rows(view3) and view3._thinking is None)
pump(0.7)
check("afterwards the thinking row is gone and the reply is last",
      thinking_row not in rows(view3) and len(rows(view3)) == 3 and rows(view3)[-1].height() > 30 and not view3._motions, len(rows(view3)))
try:
    ticking = thinking._clock._timer.isActive() and thinking.isVisible()
except RuntimeError:       # the bubble and its timer were deleted
    ticking = False
check("the timer stopped with the bubble (nothing keeps ticking)", not ticking)

# ------------------------------------------------------------------ animations off

os.environ["CHUI_ANIMATIONS"] = "0"
view4 = make()
view4.add_message("user", "no motion please", animate=True)
r = rows(view4)[-1]
check("animations off: a live message simply appears at full height", r.maximumHeight() == NO_LIMIT and not view4._motions and r.height() > 30, (r.maximumHeight(), r.height()))
view4.show_thinking(animate=True)
pump(0.2)
tb = view4._thinking.findChild(ThinkingBubble)
check("animations off: the thinking bubble does not tick, opacity stays 1", not tb._clock._timer.isActive() and tb._breath.opacity() == 1.0)
view4.hide_thinking(animate=True)
check("animations off: it is removed at once", view4._thinking is None and all(not isinstance(w.findChild(ThinkingBubble), ThinkingBubble) for w in rows(view4)))
os.environ["CHUI_ANIMATIONS"] = "1"

# switching chats mid-slide settles everything
view5 = make()
view5.add_message("user", "x", animate=True)
view5.clear_messages()
check("clearing the chat mid-slide leaves nothing running", not view5._motions)

bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 13.1: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
