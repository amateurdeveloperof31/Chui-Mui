"""Batch 11 checks: tools, allowed folders, approvals, the agent loop, the engine link, and the Agent UI.

    python tests/test_agent.py .          (from the project root)
"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "0"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_MODEL"] = "stub"
os.environ["OLLAMA_CONTEXT_WINDOW"] = "4096"
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from fastapi.testclient import TestClient  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.services.ollama_client as svc  # noqa: E402

state = {"script": [], "seen": [], "plain": 0}


def fake_tools_chat(self, messages, tools, num_ctx=None):
    state["seen"].append({"messages": [dict(m) for m in messages], "tools": tools})
    step = state["script"].pop(0) if state["script"] else {"content": "Done."}
    calls = tuple(step.get("calls", ()))
    msg = {"role": "assistant", "content": step.get("content", "")}
    if calls:
        msg["tool_calls"] = [{"function": c} for c in calls]
    return svc.ToolChatResult(step.get("content", ""), tuple({"name": c["name"], "arguments": c["arguments"]} for c in calls),
                              msg, step.get("tokens", 40), step.get("reason"))


def fake_plain_chat(self, messages, **kw):
    state["plain"] += 1
    return svc.ChatResult(content="Plain reply.", prompt_tokens=30)


REAL_CHAT_WITH_TOOLS = svc.OllamaClient.chat_with_tools
svc.OllamaClient.chat_with_tools = fake_tools_chat
svc.OllamaClient.chat_with_usage = fake_plain_chat
svc.OllamaClient.summarize = lambda self, *a, **k: "- summary"
svc.OllamaClient.is_online = lambda self: True
qapp = QApplication(sys.argv)

from app.agent.approval import AgentHooks, Decision  # noqa: E402
from app.agent.folders import AllowedFolders  # noqa: E402
from app.agent.service import AgentStopped  # noqa: E402
from app.agent.tools import Param, Risk, Tool, ToolError, ToolRegistry  # noqa: E402
from app.core.context import build_core_context  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def raises(kind, fn):
    try:
        fn()
    except kind as error:
        return error
    return None


core = build_core_context()
agent = core.agent
core.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=True)
core.settings.update({"agent_enabled": True})

# ---- tools
t = Tool("demo", "d", Risk.READ, lambda a: "x", {"n": Param("integer", "n"), "flag": Param("boolean", "f", required=False), "s": Param("string", "s", required=False)})
check("missing argument is explained", "Missing argument 'n'" in str(raises(ToolError, lambda: t.check_args({}))))
check("integer given as text is accepted, a boolean is not an integer", t.check_args({"n": "5"})["n"] == 5 and raises(ToolError, lambda: t.check_args({"n": True})) is not None)
check("wrong type is refused", raises(ToolError, lambda: t.check_args({"n": 1, "s": 5})) is not None and raises(ToolError, lambda: t.check_args("nope")) is not None)
check("schema has the shape Ollama expects", t.schema()["function"]["parameters"]["required"] == ["n"] and t.schema()["type"] == "function")
reg = ToolRegistry()
reg.register(t)
check("duplicate and badly named tools are refused", raises(ToolError, lambda: reg.register(t)) is not None and raises(ToolError, lambda: reg.register(Tool("bad name!", "", Risk.READ, lambda a: ""))) is not None)

# ---- folders
base = Path(tempfile.mkdtemp())
allowed, outside = base / "allowed", base / "outside"
(allowed / "sub").mkdir(parents=True)
outside.mkdir()
(allowed / "note.txt").write_text("hello there")
(allowed / "big.txt").write_text("a" * 50000)
(allowed / "pic.png").write_bytes(b"\x89PNG")
(outside / "secret.txt").write_text("secret")
folders = AllowedFolders(DATA / "f_test")
check("no folders allowed yet gives a clear message", "No folders are allowed" in str(raises(ToolError, lambda: folders.resolve(str(allowed)))))
check("a missing folder and a drive root are refused", raises(ToolError, lambda: folders.add(base / "nope")) is not None and raises(ToolError, lambda: folders.add(Path(base.anchor))) is not None)
folders.add(allowed)
check("an allowed folder and files in it resolve", folders.resolve(str(allowed)) == allowed.resolve() and folders.resolve(str(allowed / "note.txt")).name == "note.txt")
check("outside, relative and .. paths are refused", all(raises(ToolError, lambda p=p: folders.resolve(p)) is not None for p in (str(outside / "secret.txt"), "note.txt", str(allowed / ".." / "outside" / "secret.txt"))))
link = allowed / "escape"
try:
    os.symlink(outside, link)
    check("a link inside an allowed folder can't lead out", raises(ToolError, lambda: folders.resolve(str(link / "secret.txt"))) is not None)
except OSError:
    check("a link inside an allowed folder can't lead out (skipped: no symlinks here)", True)
check("allowed folders are remembered", AllowedFolders(DATA / "f_test").list() == [str(allowed.resolve())])
check("removing a folder closes it", folders.remove(str(allowed)) and raises(ToolError, lambda: folders.resolve(str(allowed))) is not None)

# ---- built-in tools (through the real agent's folder list)
agent.folders.add(allowed)
tools = {t.name: t for t in agent.registry.all()}
builtin = {"current_time", "list_folder", "read_text_file"}
check("three built-in tools, all read-only", builtin <= set(tools) and all(tools[n].risk is Risk.READ for n in builtin))
listing = tools["list_folder"].run({"path": str(allowed)})
check("list_folder shows folders first, then files with sizes", listing.index("[folder] sub") < listing.index("note.txt") and "11 bytes" in listing)
check("read_text_file reads text, shortens big files, refuses other types",
      tools["read_text_file"].run({"path": str(allowed / "note.txt")}) == "hello there"
      and "[shortened" in tools["read_text_file"].run({"path": str(allowed / "big.txt")})
      and "Only plain text" in str(raises(ToolError, lambda: tools["read_text_file"].run({"path": str(allowed / "pic.png")}))))
check("current_time returns a date", len(tools["current_time"].run({})) > 10)

# ---- client parsing
client = svc.OllamaClient(core.config)
client._request = lambda *a, **k: {"message": {"role": "assistant", "content": "", "tool_calls": [
    {"function": {"name": "list_folder", "arguments": '{"path": "/x"}'}}, {"function": {"name": "current_time", "arguments": {}}}, {"junk": 1}]},
    "prompt_eval_count": 77, "done_reason": "stop"}
parsed = REAL_CHAT_WITH_TOOLS(client, [{"role": "user", "content": "hi"}], [])
check("client reads tool calls (arguments as text or object), ignores junk", [c["name"] for c in parsed.tool_calls] == ["list_folder", "current_time"] and parsed.tool_calls[0]["arguments"] == {"path": "/x"} and parsed.prompt_tokens == 77)

# ---- loop helpers
asked = []
answers = []


def make_hooks(*answer_list, cancel=lambda: False):
    answers[:] = list(answer_list)

    def ask(pending):
        asked.append(pending.request)
        pending.answer(answers.pop(0) if answers else Decision.DENY)

    return AgentHooks(ask=ask, cancelled=cancel)


ran = []
agent.add_tools([
    Tool("make_note", "Create a note.", Risk.CHANGE, lambda a: (ran.append(("make_note", a)) or "created"), {"text": Param("string", "text")}, summarise=lambda a: f"Create a note: {a['text']}"),
    Tool("wipe", "Delete everything.", Risk.DANGEROUS, lambda a: (ran.append(("wipe", a)) or "wiped")),
    Tool("slow", "Takes forever.", Risk.READ, lambda a: time.sleep(3) or "late"),
    Tool("boom", "Always breaks.", Risk.READ, lambda a: 1 / 0),
    Tool("huge", "Big output.", Risk.READ, lambda a: "z" * 20000),
])
lock = threading.Lock()
chat = core.chats.create_chat("Agent chat")
other = core.chats.create_chat("Other chat")


def run(chat_id, hooks, messages=None):
    return agent.run(chat_id, messages or [{"role": "user", "content": "hi"}], window=4096, hard_limit=3500, cpt=3.5, hooks=hooks, model_lock=lock)


def call(name, **args):
    return {"name": name, "arguments": args}


# read tool: runs on its own, result goes back to the model, action is logged
state["script"], state["seen"] = [{"calls": [call("list_folder", path=str(allowed))]}, {"content": "Found 4 things."}], []
asked.clear()
out = run(chat, make_hooks())
second = state["seen"][1]["messages"]
check("a read-only tool runs without asking and its result reaches the model",
      not asked and out.content == "Found 4 things." and out.tool_calls == 1 and second[-1]["role"] == "tool" and "note.txt" in second[-1]["content"] and second[-2].get("tool_calls"))
check("the model is offered the tools", {t["function"]["name"] for t in state["seen"][0]["tools"]} >= {"list_folder", "make_note"})
acts = [r for r in core.activity.recent(20) if r["kind"] == "cpu"]
check("the action is in the activity log", acts and "List the folder" in acts[0]["title"] and "ran on its own" in acts[0]["detail"])

# change tool: asks; deny, once, for this chat
ran.clear()
state["script"] = [{"calls": [call("make_note", text="milk")]}, {"content": "Not done."}]
out = run(chat, make_hooks(Decision.DENY))
check("denying stops the tool and tells the model", not ran and asked[-1].summary == "Create a note: milk" and asked[-1].can_remember
      and "said no" in state["seen"][-1]["messages"][-1]["content"])
state["script"] = [{"calls": [call("make_note", text="a")]}, {"content": "ok"}]
run(chat, make_hooks(Decision.ALLOW_ONCE))
state["script"] = [{"calls": [call("make_note", text="b")]}, {"content": "ok"}]
n = len(asked)
run(chat, make_hooks(Decision.ALLOW_CHAT))
state["script"] = [{"calls": [call("make_note", text="c")]}, {"content": "ok"}]
run(chat, make_hooks())
check("allow once asks again; allow for this chat stops asking", len(asked) == n + 1 and [r[1]["text"] for r in ran] == ["a", "b", "c"])
state["script"] = [{"calls": [call("make_note", text="d")]}, {"content": "ok"}]
n = len(asked)
run(other, make_hooks(Decision.ALLOW_ONCE))
check("the grant belongs to one chat", len(asked) == n + 1 and agent.granted(chat) == ["make_note"] and agent.granted(other) == [])
agent.forget_chat(chat)
core.settings.update({"agent_remember_grants": False})
state["script"] = [{"calls": [call("make_note", text="e")]}, {"content": "ok"}]
run(chat, make_hooks(Decision.ALLOW_CHAT))
check("with the setting off, 'for this chat' isn't offered or kept", asked[-1].can_remember is False and agent.granted(chat) == [])
core.settings.update({"agent_remember_grants": True})

# dangerous: always asks, never remembered
ran.clear()
for _ in range(2):
    state["script"] = [{"calls": [call("wipe")]}, {"content": "ok"}]
    run(chat, make_hooks(Decision.ALLOW_CHAT))
check("a dangerous tool asks every time and can't be remembered", asked[-1].can_remember is False and asked[-1].risk == "dangerous" and len(ran) == 2 and agent.granted(chat) == [])

# errors go back to the model, the loop carries on
state["script"] = [{"calls": [call("nothing_like_this")]}, {"calls": [call("make_note")]}, {"calls": [call("boom")]}, {"calls": [call("read_text_file", path=str(outside / "secret.txt"))]}, {"content": "Recovered."}]
state["seen"] = []
out = run(chat, make_hooks())
tool_msgs = [m["content"] for m in state["seen"][-1]["messages"] if m["role"] == "tool"]
check("unknown tool, bad arguments, a crash and an off-limits path all come back as errors", out.content == "Recovered." and len(tool_msgs) == 4
      and "no tool named" in tool_msgs[0] and "Missing argument" in tool_msgs[1] and "failed unexpectedly" in tool_msgs[2] and "outside the allowed folders" in tool_msgs[3], tool_msgs)

# time limit, big results
agent.tool_timeout = 0.3
state["script"] = [{"calls": [call("slow")]}, {"content": "gave up"}]
state["seen"] = []
run(chat, make_hooks())
check("a tool that takes too long is given up on", "longer than" in state["seen"][-1]["messages"][-1]["content"])
state["script"] = [{"calls": [call("huge")]}, {"content": "ok"}]
state["seen"] = []
run(chat, make_hooks())
last = state["seen"][-1]["messages"][-1]["content"]
check("a huge result is shortened", len(last) < 6100 and last.endswith("[shortened]"))

# step limit
core.settings.update({"agent_max_steps": 2})
state["script"] = [{"calls": [call("current_time")]} for _ in range(5)]
state["seen"] = []
out = run(chat, make_hooks())
check("after the step limit the model is asked to answer without tools", len(state["seen"]) == 3 and state["seen"][-1]["tools"] is None and out.done_reason == "agent_limit" and "ran out" in out.content and out.steps == 2, len(state["seen"]))
core.settings.update({"agent_max_steps": 6})

# stop
state["script"] = [{"calls": [call("make_note", text="z")]}, {"content": "never"}]
flag = {"stop": False}
hooks = make_hooks(cancel=lambda: flag["stop"])
hooks.ask = lambda pending: flag.__setitem__("stop", True)
ran.clear()
check("Stop while waiting for an answer ends the run and runs nothing", raises(AgentStopped, lambda: run(chat, hooks)) is not None and not ran)

# readiness
core.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=False)
check("a model without tools is explained", agent.readiness()[0] is False and "can't use tools" in agent.readiness()[1])
core.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=True)
core.settings.update({"agent_enabled": False})
check("agent off is reported", agent.readiness() == (False, "The agent is off."))
core.settings.update({"agent_enabled": True})
check("agent ready", agent.readiness()[0] is True)

# ---- engine link
engine = core.conversation
chat2 = core.chats.create_chat("Engine chat")
state["script"], state["plain"] = [{"calls": [call("current_time")], "tokens": 55}, {"content": "It is late."}], 0
res = engine.send(chat2, "What time is it?", agent=make_hooks())
rows = core.chats.messages(chat2)
check("engine: with hooks, the agent answers; only the question and the answer are saved",
      res.content == "It is late." and res.tool_calls == 1 and state["plain"] == 0 and [r["role"] for r in rows] == ["user", "assistant"], [r["role"] for r in rows])
used = core.database.fetch_one("SELECT prompt_tokens FROM chat_context_usage WHERE chat_id = ?", (chat2,))
check("engine: usage comes from the first model call", used and int(used["prompt_tokens"]) == 55, used and dict(used))
res = engine.send(chat2, "And now?")
check("engine: without hooks (the phone path) it is plain chat even with the agent on", res.content == "Plain reply." and state["plain"] == 1 and res.tool_calls == 0)
core.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=False)
res = engine.send(chat2, "Again?", agent=make_hooks())
check("engine: a model without tools falls back to plain chat", res.content == "Plain reply." and state["plain"] == 2)
core.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=True)
state["script"] = [{"calls": [call("make_note", text="s")]}]
res = engine.send(chat2, "Make a note", agent=make_hooks(cancel=lambda: True))
check("engine: Stop saves a plain 'Stopped' reply so the chat stays in order", res.content == "Stopped, as you asked." and core.chats.messages(chat2)[-1]["content"] == "Stopped, as you asked.")

from app.bridge.api import create_app  # noqa: E402
bridge = core.bridge
phone = TestClient(create_app(core, bridge.pairing, bridge.identity), client=("127.0.0.1", 50000))
before = len(state["seen"])
state["plain"] = 0
sent = phone.post(f"/chat/{chat2}/send", json={"message": "from the phone"})
check("the phone API never uses tools", sent.status_code == 200 and state["plain"] == 1 and len(state["seen"]) == before)

# ---- settings store + UI
check("agent settings are validated", raises(Exception, lambda: core.settings.update({"agent_max_steps": 99})) is not None and core.config.agent_max_steps == 6)

from ui.main_window import MainWindow  # noqa: E402
import ui.components.dialogs as dialogs  # noqa: E402

core.close()
w = MainWindow()
w.show()
w.resize(1250, 900)
w.navigator.go("settings")
for _ in range(10):
    qapp.processEvents()


def pump(seconds=0.6, until=lambda: False):
    end = time.time() + seconds
    while time.time() < end and not until():
        qapp.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        qapp.processEvents()


page = w.pages_by_id["settings"]
wc = w.core
wc.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=False)
page._refresh_agent()
pump(1.5, lambda: "Checking" not in page.agent_status.text())
wc.settings.update({"agent_enabled": True})
page._refresh_agent()
pump(1.5, lambda: "Checking" not in page.agent_status.text())
check("Agent card explains a model that can't use tools", "can't use tools" in page.agent_status.text(), page.agent_status.text())
wc.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=True)
page._refresh_agent()
pump(1.5, lambda: "Checking" not in page.agent_status.text())
check("Agent card says Ready when tools work", page.agent_status.text().startswith("Ready"), page.agent_status.text())
wc.agent.folders.remove(str(allowed))
page._refresh_agent()
check("Agent card shows no folders", page.folders_box.count() == 1)
chosen = {"p": str(allowed)}
import modules.settings.module as settings_module  # noqa: E402
settings_module.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: chosen["p"])
page.add_agent_folder()
pump(0.3)
check("Add folder allows it and lists it", wc.agent.folders.list() == [str(allowed.resolve())] and page.folders_box.count() == 1)
page.remove_agent_folder(str(allowed.resolve()))
check("Remove closes it", wc.agent.folders.list() == [])
wc.agent.folders.add(allowed)
page.f_agent_enabled.set_value("off")
page.f_agent_steps.set_value("4")
page._on_edit()
check("editing the Agent fields shows the Save bar", page.is_dirty())
page.save()
check("saving applies the agent settings live", wc.config.agent_enabled is False and wc.config.agent_max_steps == 4)
wc.settings.update({"agent_enabled": True, "agent_max_steps": 6})

# chat: approval prompt, Stop button
w.navigator.go("chat", new=True)
pump(0.3)
chat_page = w.pages_by_id["chat"]
wc.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=True, supports_vision=False)
wc.conversation._capabilities = wc.capabilities
wc.agent.add_tools([Tool("make_note2", "Create a note.", Risk.CHANGE, lambda a: "created", summarise=lambda a: "Create a note called Groceries")])
prompts = []


def pick(key):
    def choose(parent, title, message, detail, choices):
        prompts.append((title, message, detail, [k for k, _ in choices]))
        return key
    return choose


dialogs.choose = pick("once")
state["script"] = [{"calls": [call("make_note2")]}, {"content": "Made your note."}]
chat_page.send("Make a note")
pump(4, lambda: any(b.label.toPlainText() == "Made your note." for b in chat_page.view._bubbles))
texts = [b.label.toPlainText() for b in chat_page.view._bubbles]
check("chat: the approval prompt names the action and offers once / for this chat",
      prompts and prompts[0][1] == "Create a note called Groceries" and prompts[0][3] == ["once", "chat"] and "Made your note." in texts, (prompts, texts))
check("chat: the send button is back and the thinking text is gone", chat_page.view.send_button.isEnabled() and chat_page.view._thinking is None and chat_page.view.send_button.toolTip() == "Send message")

dialogs.choose = pick("")
state["script"] = [{"calls": [call("make_note2")]}, {"content": "Understood, I won't."}]
chat_page.send("Make another note")
pump(4, lambda: any(b.label.toPlainText() == "Understood, I won't." for b in chat_page.view._bubbles))
check("chat: Cancel on the prompt means No", any(b.label.toPlainText() == "Understood, I won't." for b in chat_page.view._bubbles))

stopped = {"n": 0}


def choose_and_stop(parent, title, message, detail, choices):
    stopped["n"] += 1
    chat_page.view.send_button.click()      # the Stop button
    return "once"


dialogs.choose = choose_and_stop
state["script"] = [{"calls": [call("make_note2")]}, {"content": "should not appear"}]
chat_page.send("Make a third note")
pump(4, lambda: any(b.label.toPlainText() == "Stopped, as you asked." for b in chat_page.view._bubbles))
check("chat: the send button turns into Stop while the agent works, and Stop ends the run",
      stopped["n"] == 1 and any(b.label.toPlainText() == "Stopped, as you asked." for b in chat_page.view._bubbles)
      and not any(b.label.toPlainText() == "should not appear" for b in chat_page.view._bubbles))
pump(0.5)
check("chat: afterwards you can write again", chat_page.view.input.isEnabled() and not chat_page.session.is_busy())
w.grab().save("/tmp/shots/b11_chat.png")
w.navigator.go("settings")
pump(0.4)
page.scroll.verticalScrollBar().setValue(page.scroll.verticalScrollBar().maximum())
pump(0.3)
w.grab().save("/tmp/shots/b11_settings.png")
w.close()

bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 11: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
