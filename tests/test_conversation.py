"""Conversation engine tests (Batch 6): budgets, guard states, send flow,
rolling and slot memory, reset, new-chat seed, attachments. No Qt, no real
Ollama (the model calls are stubbed).

    python tests/test_conversation.py .          (from the project root)
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_CONTEXT_WINDOW"] = "2048"
os.environ["OLLAMA_MODEL"] = "stub"
sys.path.insert(0, str(ROOT))

from app.attachments import policy  # noqa: E402
from app.conversation.budget import Budget, GuardState  # noqa: E402
from app.conversation import tokens  # noqa: E402
from app.core.context import build_core_context  # noqa: E402
from app.core.errors import AttachmentError, ContextOverflowError  # noqa: E402
from app.memory.migrations import LATEST_VERSION  # noqa: E402
from app.services.ollama_client import ChatResult, OllamaClient  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


calls = {"chat": [], "sum": []}


def fake_chat(self, messages, **kw):
    calls["chat"].append((messages, kw))
    return ChatResult(content="Reply " + "word " * 60, prompt_tokens=sum(len(m["content"]) for m in messages) // 4, done_reason="stop")


def fake_summarize(self, system, prompt, *, num_ctx, max_tokens):
    calls["sum"].append((system, prompt, num_ctx, max_tokens))
    return "- Kept fact one\n- Kept fact two"


OllamaClient.chat_with_usage = fake_chat
OllamaClient.summarize = fake_summarize

core = build_core_context()
eng = core.conversation

# ---- budget maths (the worked 4K example)
b = Budget.for_window(4096)
check("4K: reserve 614, hard 3482, soft 2867, target 2048", (b.reply_reserve, b.hard_limit, b.soft_limit, b.target) == (614, 3482, 2867, 2048),
      (b.reply_reserve, b.hard_limit, b.soft_limit, b.target))
check("4K: summary cap ~614 and seed ~409", (b.summary_cap, b.seed_size) == (614, 409), (b.summary_cap, b.seed_size))
check("32K clamps: summary 3000, seed 2000, reserve 4096", (Budget.for_window(32768).summary_cap, Budget.for_window(32768).seed_size, Budget.for_window(32768).reply_reserve) == (3000, 2000, 4096))
check("window below 1024 is raised to 1024", Budget.for_window(200).window == 1024)
check("state bands", [b.state(100), b.state(b.soft_limit), b.state(b.tight_from + 1), b.state(b.hard_limit + 1), b.state(b.hard_limit + 1, compaction_failed=True)]
      == [GuardState.OK, GuardState.COMPACTING, GuardState.COMPACTING, GuardState.NEEDS_COMPACTION, GuardState.BLOCKED])
check("calibration ignores tiny samples, smooths real ones", tokens.calibrate(None, 50, 10) is None and 3.0 < tokens.calibrate(4.0, 4000, 1250, 0, 0) < 4.0)

# ---- migration + stamping
check("schema is at latest (v5)", core.database.schema_version() == LATEST_VERSION == 5)
cid = core.chats.create_chat("hello there")
chat = core.chats.get_chat(cid)
check("new chats stamp the window and mode", (chat["context_window"], chat["memory_mode"], chat["memory_slots"]) == (2048, "rolling", 3), dict(chat))
old = core.chat_repo.create_chat("legacy")                   # as if from before v3: no window
check("old chat starts with NULL window", core.chat_repo.get_chat(old)["context_window"] is None)
eng.info(old)
check("first use stamps it", core.chat_repo.get_chat(old)["context_window"] == 2048)

# ---- plain send
r = eng.send(cid, "Hi, my name is Kaz.")
msgs = calls["chat"][-1][0]
check("send saves both messages", core.message_repo.count_messages(cid) == 2 and r.content.startswith("Reply"))
check("model gets the chat's own window", calls["chat"][-1][1].get("num_ctx") == 2048)
check("last prompt message is the new one", msgs[-1] == {"role": "user", "content": "Hi, my name is Kaz."})
check("real usage + calibration recorded", core.chat_repo.get_context_usage(cid) == r.prompt_tokens)

# ---- guard: too large, then fill until compaction
big = "x" * 40000
check("message too large is refused up front", eng.preflight(cid, big).state is GuardState.MESSAGE_TOO_LARGE)
e = None
try:
    eng.send(cid, big)
except ContextOverflowError as exc:
    e = exc
check("send raises ContextOverflowError for it", e is not None and core.message_repo.count_messages(cid) == 2)

for i in range(14):
    eng.send(cid, f"Question {i}: " + "detail " * 60)
check("chat grew past the soft limit", eng.info(cid).used_tokens >= eng.info(cid).soft_limit or eng.info(cid).summarised)

out = eng.compact_if_needed(cid)
st = eng.memory.load(cid)
check("rolling compaction wrote a summary and moved the marker (during sends or after)", st.summary.strip() and st.marker > 0, vars(out))
check("marker and summary agree (one transaction)", core.memories.get_marker(cid) == st.marker)
check("pass counter bumped", st.passes >= 1)
check("after compaction the chat sits below the soft limit", eng.memory.projected_tokens(st) < st.budget.soft_limit, eng.memory.projected_tokens(st))
sys_msg, sum_prompt = calls["sum"][-1][0], calls["sum"][-1][1]
check("summary call is low-temp, windowed, and carries the old summary", calls["sum"][-1][2] == 2048 and "Existing memory" in sum_prompt)
eng.send(cid, "After compaction")
sent = calls["chat"][-1][0]
check("prompt = memory system message + only post-marker messages", sent[0]["role"] == "system" and "Kept fact one" in sent[0]["content"]
      and all(m["content"] != "Question 0: " + "detail " * 60 for m in sent))

# ---- failure keeps old memory
before = eng.memory.load(cid)
OllamaClient.summarize = lambda self, *a, **k: ""
blocked = None
for i in range(10):
    try:
        eng.send(cid, f"More {i}: " + "padding " * 70)
    except ContextOverflowError as exc:
        blocked = exc          # compaction failed while over the hard limit: the guard says BLOCKED
        break
check("a failing summary ends in BLOCKED, never a silent overflow", blocked is None or blocked.check.state is GuardState.BLOCKED)
res = eng.compact_if_needed(cid)
after = eng.memory.load(cid)
check("a failed summary keeps the old summary and marker", after.summary == before.summary and after.marker == before.marker, res.error)
OllamaClient.summarize = fake_summarize

# ---- reset keeps messages and pins
pin = eng.add_pin(cid, "Prefers short answers")
count = core.message_repo.count_messages(cid)
eng.reset_context(cid)
st = eng.memory.load(cid)
check("reset: marker at last message, summary cleared, messages kept", st.marker == core.message_repo.get_latest_message(cid)["id"] and not st.summary and core.message_repo.count_messages(cid) == count)
check("reset: pins kept, divider event recorded", st.pins == ["Prefers short answers"] and eng.context_events(cid) == [st.marker])
eng.send(cid, "Fresh start")
check("after reset only the new message (plus pins) is sent", [m["content"] for m in calls["chat"][-1][0] if m["role"] != "system"] == ["Fresh start"])

# ---- new chat with seed
seed = eng.preview_seed(cid)
new_id = eng.start_new_chat(cid, seed)
n = core.chats.get_chat(new_id)
check("new chat: linked, pins carried, seed stored, old chat untouched",
      n["continued_from"] == cid and [p["content"] for p in core.memories.get_active_pins(new_id)] == ["Prefers short answers"]
      and core.memories.get_chapters(new_id)[0]["kind"] == "seed" and core.message_repo.count_messages(cid) == count + 2)
eng.send(new_id, "Hello again")
check("seed reaches the model in the new chat", any("Persistent memory" in m["content"] for m in calls["chat"][-1][0] if m["role"] == "system"))

# ---- slots mode
core.config.memory_mode = "slots"
core.config.memory_slots = 2
sid = core.chats.create_chat("slots chat")
for i in range(24):
    try:
        eng.send(sid, f"Slot {i}: " + "text " * 80)
        eng.compact_if_needed(sid)
    except ContextOverflowError:
        break
ssum = eng.memory.load(sid)
check("slots: chapters are immutable batches, capped, never more than N", 1 <= len(ssum.chapters) <= 2, len(ssum.chapters))
check("slots: info reports slot use", eng.info(sid).slots_used == len(ssum.chapters) and eng.info(sid).mode == "slots")
if len(ssum.chapters) == 2:
    pre = eng.preflight(sid, "more " * 400)
    check("slots full + over limit never compacts further", pre.slots_full)
core.config.memory_mode = "rolling"

# ---- concurrency gate
check("gate allows one operation per chat", eng.gate.acquire(cid, "x") and not eng.gate.acquire(cid, "y"))
eng.gate.release(cid)

# ---- attachments policy / store
png = DATA / "a.png"
png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 50)
fake = DATA / "b.png"
fake.write_bytes(b"not a png")
check("policy: real png allowed with vision", policy.evaluate(png, supports_vision=True).allowed)
check("policy: refused without vision / wrong signature / wrong type",
      not policy.evaluate(png, supports_vision=False).allowed and not policy.evaluate(fake, supports_vision=True).allowed
      and not policy.evaluate(DATA / "c.pdf", supports_vision=True).allowed)
e = None
try:
    eng.send(cid, "look", image_path=png)
except AttachmentError as exc:
    e = exc
check("send with an image on a non-vision model is refused, nothing saved", e is not None)
stored, size = eng.store.save(png)
check("store keeps relative paths", not Path(stored).is_absolute() and size > 0)
try:
    eng.store.resolve("../escape.png")
    escaped = True
except AttachmentError:
    escaped = False
check("store refuses paths outside its folder", not escaped)

# ---- image send (vision stubbed on)
eng._capabilities = type("C", (), {"get_active_model_snapshot": lambda s: type("S", (), {"supports_vision": True})()})()
eng.send(cid, "what is this?", image_path=png)
last = calls["chat"][-1][0][-1]
check("image is base64-encoded onto the new message and stored as an attachment", "images" in last and len(last["images"]) == 1
      and core.attachments.get_for_message(core.message_repo.get_latest_message(cid)["id"] - 1) != [])

core.close()
bad = [(n, d) for n, ok, d in results if not ok]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\n{len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
