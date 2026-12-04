"""Core tests (Batch 5): storage, migrations, repositories, Ollama client,
capabilities, logging. No Qt, no real Ollama (a stub HTTP server stands in).

    python tests/test_core.py .          (from the project root)
"""
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
os.environ["CHUI_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(ROOT))

from app.capabilities.model_capabilities import ModelCapabilitiesService  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.context import build_core_context  # noqa: E402
from app.core.errors import (  # noqa: E402
    MigrationError, ModelNotConfiguredError, ModelNotFoundError, OllamaError, OllamaResponseError,
    OllamaTimeoutError, OllamaUnavailableError, StorageError,
)
from app.core.logging_setup import configure_logging  # noqa: E402
from app.memory.activity_log import MAX_ENTRIES, ActivityLog  # noqa: E402
from app.memory.attachments import MessageAttachmentRepository  # noqa: E402
from app.memory.chats import ChatRepository  # noqa: E402
from app.memory.database import Database  # noqa: E402
from app.memory.devices import TrustedDeviceRepository  # noqa: E402
from app.memory.memories import ChatMemoryRepository  # noqa: E402
from app.memory.messages import MessageRepository  # noqa: E402
from app.memory.migrations import LATEST_VERSION  # noqa: E402
from app.services.chat_store import ChatStore, make_title  # noqa: E402
from app.services.ollama_client import OllamaClient  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def raises(kind, fn):
    try:
        fn()
    except kind as error:
        return error
    except BaseException as error:  # noqa: BLE001
        return None if not print("   (raised", type(error).__name__, error, ")") else None
    return None


def tmp() -> Path:
    return Path(tempfile.mkdtemp())


# ------------------------------------------------------------------ Qt-free core
offenders = [
    str(p.relative_to(ROOT))
    for p in (ROOT / "app").rglob("*.py")
    if re.search(r"^\s*(from|import)\s+PySide6", p.read_text(encoding="utf-8"), re.M)
]
check("the core (app/) imports no Qt", not offenders, offenders)
prints = [
    str(p.relative_to(ROOT))
    for p in (ROOT / "app").rglob("*.py")
    if re.search(r"^\s*print\(", p.read_text(encoding="utf-8"), re.M)
]
check("the core uses logging, not print()", not prints, prints)

# ------------------------------------------------------------------ fresh database
folder = tmp()
db = Database(folder / "fresh.db", folder / "backups")
db.initialize()
tables = {r["name"] for r in db.fetch_all("SELECT name FROM sqlite_master WHERE type='table'")}
check("fresh database reaches the latest schema", db.schema_version() == LATEST_VERSION == 5, db.schema_version())
check("Vaartaa's tables all exist", {"chats", "messages", "message_attachments", "chat_context_usage", "chat_memories",
                                     "chat_memory_pins", "trusted_devices", "activity_log"} <= tables, tables)
check("old tables are gone", "conversations" not in tables)
check("foreign keys are on", db.fetch_one("PRAGMA foreign_keys")[0] == 1)
check("WAL mode", str(db.fetch_one("PRAGMA journal_mode")[0]).lower() == "wal")
check("a new database needs no backup", not (folder / "backups").exists())

# ------------------------------------------------------------------ upgrade from Chui-Mui 4.3
old = folder / "old.db"
conn = sqlite3.connect(old)
conn.executescript("""
CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL DEFAULT 'New Chat',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  archived INTEGER NOT NULL DEFAULT 0, pinned INTEGER NOT NULL DEFAULT 0);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL, role TEXT NOT NULL,
  content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, sequence INTEGER NOT NULL,
  FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE);
CREATE TABLE activity_log (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
INSERT INTO conversations (id, title, created_at, updated_at, pinned) VALUES
  (4, 'Alpha', '2026-01-01 10:00:00', '2026-01-03 10:00:00', 0),
  (7, 'Beta',  '2026-01-02 10:00:00', '2026-01-02 10:00:00', 1);
INSERT INTO messages (id, conversation_id, role, content, created_at, sequence) VALUES
  (10, 4, 'user', 'hello', '2026-01-01 10:00:01', 0),
  (11, 4, 'assistant', 'hi there', '2026-01-01 10:00:02', 1),
  (12, 7, 'user', 'beta question', '2026-01-02 10:00:01', 0);
INSERT INTO activity_log (kind, title, detail) VALUES ('chat', 'Started a chat', 'Alpha');
""")
conn.close()

up = Database(old, folder / "backups")
chats = ChatRepository(up)
messages = MessageRepository(up)
listed = [(r["id"], r["title"], r["pinned"]) for r in chats.get_all_chats()]
check("upgrade keeps chats (ids, titles, pinned, order: pinned first)", listed == [(7, "Beta", 1), (4, "Alpha", 0)], listed)
check("upgrade keeps messages in order, with ids", [(m["id"], m["chat_id"], m["role"]) for m in messages.get_messages(4)] == [(10, 4, "user"), (11, 4, "assistant")])
check("upgrade keeps timestamps", chats.get_chat(4)["updated_at"] == "2026-01-03 10:00:00")
check("upgrade keeps the activity log", ActivityLog(up).recent(5)[0]["title"] == "Started a chat")
check("upgrade is at the latest version", up.schema_version() == LATEST_VERSION)
backups = list((folder / "backups").glob("old-before-v*.db"))
check("existing database is backed up first, and the backup is the old shape",
      len(backups) == 1 and "conversations" in {r[0] for r in sqlite3.connect(backups[0]).execute("SELECT name FROM sqlite_master")})
new_id = messages.add_message(4, "user", "after upgrade")
check("new ids continue after the old ones (no id reuse)", new_id > 12, new_id)

# ------------------------------------------------------------------ a failing migration changes nothing
bad = folder / "bad.db"
conn = sqlite3.connect(bad)
conn.executescript("""
CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL DEFAULT 'New Chat',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  archived INTEGER NOT NULL DEFAULT 0, pinned INTEGER NOT NULL DEFAULT 0);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL, role TEXT NOT NULL,
  content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, sequence INTEGER NOT NULL);
INSERT INTO conversations (id, title) VALUES (1, 'X');
INSERT INTO messages (conversation_id, role, content, sequence) VALUES (1, 'wizard', 'bad role', 0);
""")
conn.close()
error = raises(MigrationError, lambda: Database(bad, folder / "backups").initialize())
after = sqlite3.connect(bad)
names = {r[0] for r in after.execute("SELECT name FROM sqlite_master WHERE type='table'")}
check("failed migration raises MigrationError", error is not None, error)
check("…and leaves the database exactly as it was (rolled back)", "conversations" in names and "chats" not in names
      and after.execute("PRAGMA user_version").fetchone()[0] in (0, 1) and after.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1)
after.close()

newer = folder / "newer.db"
conn = sqlite3.connect(newer)
conn.execute("PRAGMA user_version = 99")
conn.execute("CREATE TABLE t (x)")
conn.close()
check("a database from a newer Chui-Mui is refused, not damaged", raises(MigrationError, lambda: Database(newer).initialize()) is not None)

# ------------------------------------------------------------------ repositories
folder = tmp()
db = Database(folder / "repo.db", folder / "backups")
chats, messages = ChatRepository(db), MessageRepository(db)
attachments, memories, devices = MessageAttachmentRepository(db), ChatMemoryRepository(db), TrustedDeviceRepository(db)
store = ChatStore(chats, messages, Settings())

a = store.create_chat("a long first message " * 6)
b = store.create_chat("Second")
check("auto titles are trimmed with ...", store.get_chat(a)["title"].endswith("...") and len(store.get_chat(a)["title"]) <= 42 and make_title("  ") == "New Chat")

db.execute_write("UPDATE chats SET updated_at = '2020-01-01 00:00:00'")
before = store.get_chat(a)["updated_at"]
store.add_user_message(a, "hi")
check("adding a message moves the chat up (trigger)", store.get_chat(a)["updated_at"] > before and store.list_chats()[0]["id"] == a)
db.execute_write("UPDATE chats SET updated_at = '2020-01-01 00:00:00'")
store.rename_chat(b, "Renamed")
check("renaming does not reorder the list", store.get_chat(b)["updated_at"] == "2020-01-01 00:00:00" and store.get_chat(b)["title"] == "Renamed")
store.rename_chat(b, "   ")
check("blank rename is ignored", store.get_chat(b)["title"] == "Renamed")
store.set_pinned(b, True)
check("pinned chats list first", store.list_chats()[0]["id"] == b)

check("invalid role is refused", raises(StorageError, lambda: messages.add_message(a, "wizard", "x")) is not None)
check("a message for a missing chat is refused (foreign key)", raises(StorageError, lambda: messages.add_message(9999, "user", "x")) is not None)
check("pinned must be 0/1 (constraint)", raises(StorageError, lambda: db.execute_write("UPDATE chats SET pinned = 5 WHERE id = ?", (a,))) is not None)

m = store.add_assistant_message(a, "reply")
attachments.add_image(m, "pic.png", "files/pic.png", 123)
memories.upsert_summary(a, "- likes tea", m)
memories.upsert_summary(a, "- likes coffee", m)
pin = memories.add_pin(a, "call me Kaz")
memories.add_pin(a, "second pin")
memories.deactivate_pin(pin)
chats.set_context_usage(a, 4000)
chats.set_context_usage(a, 5000)
check("memory upsert, pins and context usage work",
      memories.get_memory(a)["summary_text"] == "- likes coffee" and [p_["content"] for p_ in memories.get_active_pins(a)] == ["second pin"]
      and chats.get_context_usage(a) == 5000 and chats.get_context_usage(b) is None)
check("attachments group by message", list(attachments.get_for_messages([m]).keys()) == [m] and attachments.get_first_attached_message_id(a) == m)
check("message helpers", messages.count_messages(a) == 2 and messages.get_latest_message(a)["content"] == "reply" and len(messages.get_messages_after(a, m)) == 0)

store.delete_chat(a)
leftovers = sum(db.fetch_one(f"SELECT COUNT(*) FROM {t}")[0] for t in ("messages", "message_attachments", "chat_memories", "chat_memory_pins", "chat_context_usage"))
check("deleting a chat removes everything attached to it (cascade)", leftovers == 0 and store.get_chat(a) is None, leftovers)

try:
    with db.transaction() as conn:
        conn.execute("INSERT INTO chats (title) VALUES ('ghost')")
        raise RuntimeError("boom")
except RuntimeError:
    pass
check("a transaction is all or nothing", db.fetch_one("SELECT COUNT(*) FROM chats WHERE title = 'ghost'")[0] == 0)

devices.add_device("phone-1", "Pixel", "secret-token-123")
raw = sqlite3.connect(db.path).execute("SELECT * FROM trusted_devices").fetchall()
check("device tokens are stored as hashes only", "secret-token-123" not in json.dumps(raw))
check("a device is found by its token, not by a wrong one", devices.get_by_token("secret-token-123")["device_id"] == "phone-1" and devices.get_by_token("nope") is None)
devices.add_device("phone-1", "Pixel 2", "new-token")
check("re-pairing replaces the token", devices.get_by_token("secret-token-123") is None and devices.get_by_token("new-token")["device_name"] == "Pixel 2" and len(devices.get_all_devices()) == 1)
check("devices can be updated and removed", devices.update_last_seen("phone-1") and devices.delete_device("phone-1") and not devices.get_all_devices())

log = ActivityLog(db)
for i in range(MAX_ENTRIES + 20):
    log.record("chat", f"event {i}")
check("activity log is capped and newest first", db.fetch_one("SELECT COUNT(*) FROM activity_log")[0] <= MAX_ENTRIES + 1 and log.recent(1)[0]["title"] == f"event {MAX_ENTRIES + 19}")

# ------------------------------------------------------------------ threads
c = store.create_chat("threads")
errors = []


def worker(n):
    try:
        for i in range(25):
            store.add_user_message(c, f"{n}-{i}")
    except Exception as error:  # noqa: BLE001
        errors.append(error)


threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
[t.start() for t in threads]
[t.join() for t in threads]
check("8 threads writing at once: no lock errors, nothing lost", not errors and messages.count_messages(c) == 200, errors[:1])

# ------------------------------------------------------------------ Ollama client against a stub server
state = {"mode": "ok", "model_list": ["b-model", "A-model", "b-model"], "delay": 0.0}


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": n} for n in state["model_list"]]})
        elif self.path == "/api/version":
            self._send(200, {"version": "0.9.9"})
        elif self.path == "/api/ps":
            self._send(200, {"models": [{"name": "vision-model:latest", "size": 1000, "size_vram": 750, "context_length": 8192}]})
        else:
            self._send(404, {"error": "nope"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        state["last"] = (self.path, body)
        if self.path == "/api/chat":
            time.sleep(state["delay"])
            mode = state["mode"]
            if mode == "ok":
                self._send(200, {"message": {"content": " hi there "}, "prompt_eval_count": 12, "eval_count": 30,
                                 "eval_duration": 1_000_000_000, "total_duration": 2_000_000_000, "done_reason": "stop"})
            elif mode == "bare":
                self._send(200, {"message": {"content": "bare reply"}})
            elif mode == "empty":
                self._send(200, {"message": {"content": "  "}, "done_reason": "length"})
            elif mode == "missing":
                self._send(404, {"error": "model 'ghost' not found"})
            elif mode == "boom":
                self._send(500, {"error": "out of memory"})
        elif self.path == "/api/show":
            self._send(200, {"capabilities": ["Completion", "vision", "vision"], "details": {"family": "gemma", "parameter_size": "4B", "quantization_level": "Q4"}})
        else:
            self._send(404, {"error": "nope"})


server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"


def client(**kw):
    cfg = Settings(data_dir=tmp(), ollama_base_url=kw.pop("url", url), ollama_model=kw.pop("model", "vision-model"), **kw)
    return OllamaClient(cfg)


oc = client()
result = oc.chat_with_usage([{"role": "user", "content": "hello"}])
sent = state["last"][1]
check("chat returns trimmed text with usage", result.content == "hi there" and result.prompt_tokens == 12 and result.completion_tokens == 30
      and result.tokens_per_second == 30.0 and result.total_seconds == 2.0 and result.done_reason == "stop", result)
check("chat sends model, stream off, num_ctx and temperature", sent["model"] == "vision-model" and sent["stream"] is False
      and sent["options"]["num_ctx"] == 8192 and "temperature" in sent["options"])
state["mode"] = "bare"
check("missing statistics never turn a good reply into an error (Vaartaa's did)", oc.chat([{"role": "user", "content": "x"}]) == "bare reply")
state["mode"] = "empty"
check("empty reply is an OllamaResponseError", raises(OllamaResponseError, lambda: oc.chat([{"role": "user", "content": "x"}])) is not None)
state["mode"] = "missing"
error = raises(ModelNotFoundError, lambda: oc.chat([{"role": "user", "content": "x"}]))
check("unknown model is a ModelNotFoundError that says how to fix it", error is not None and "ollama pull" in str(error), error)
state["mode"] = "boom"
error = raises(OllamaResponseError, lambda: oc.chat([{"role": "user", "content": "x"}]))
check("HTTP 500 is an OllamaResponseError with Ollama's reason", error is not None and "out of memory" in str(error), error)
state["mode"] = "ok"
check("no model set is a ModelNotConfiguredError", raises(ModelNotConfiguredError, lambda: client(model="").chat([{"role": "user", "content": "x"}])) is not None)
check("bad role / empty conversation are refused before any request",
      raises(OllamaError, lambda: oc.chat([{"role": "wizard", "content": "x"}])) is not None and raises(OllamaError, lambda: oc.chat([])) is not None
      and raises(OllamaError, lambda: oc.chat([{"role": "user", "content": "   "}])) is not None)
check("nothing listening is OllamaUnavailableError", raises(OllamaUnavailableError, lambda: client(url="http://127.0.0.1:9").chat([{"role": "user", "content": "x"}])) is not None)
state["delay"] = 1.0
slow = client(ollama_timeout=0.3)
check("a slow model is OllamaTimeoutError", raises(OllamaTimeoutError, lambda: slow.chat([{"role": "user", "content": "x"}])) is not None)
state["delay"] = 0.0
check("model list is sorted and de-duplicated", oc.list_model_names() == ["A-model", "b-model"], oc.list_model_names())
check("version and running models", oc.get_version() == "0.9.9" and oc.get_running_models()[0]["size"] == 1000)
check("is_online is True/False and never raises", oc.is_online() and not client(url="http://127.0.0.1:9").is_online())
check("all typed errors share the base class", issubclass(OllamaTimeoutError, OllamaError) and issubclass(ModelNotFoundError, OllamaResponseError))

# ------------------------------------------------------------------ capabilities
caps = ModelCapabilitiesService(oc)
snap = caps.get_model_snapshot("vision-model")
check("capabilities: vision on, tools off, duplicates and case folded", snap.supports_vision and snap.supports_text and not snap.supports_tools and snap.capabilities == ("completion", "vision"), snap.capabilities)
check("capabilities: runtime numbers (:latest matches), 75% on GPU", snap.runtime_loaded and snap.runtime_gpu_residency_percent == 75.0 and snap.runtime_system_memory_percent == 25.0 and snap.runtime_context_length == 8192, snap)
check("capabilities: family/size/quantization", (snap.family, snap.parameter_size, snap.quantization_level) == ("gemma", "4B", "Q4"))
state["last"] = None
caps.get_model_snapshot("vision-model")
check("capabilities are cached until refreshed", state["last"] is None)
check("capabilities: no model is a ModelNotConfiguredError", raises(ModelNotConfiguredError, lambda: caps.get_model_snapshot("  ")) is not None)
check("snapshot converts to a plain dict", caps.get_model_snapshot("vision-model").to_dict()["supports_vision"] is True)
server.shutdown()

# ------------------------------------------------------------------ logging
folder = tmp()
cfg = Settings(data_dir=folder, log_level="debug")
configure_logging(cfg)
configure_logging(cfg)  # again: must not double up
logging.getLogger("chui.test").warning("hello log")
for h in logging.getLogger("chui").handlers:
    h.flush()
text = (folder / "logs" / "chui_mui.log").read_text(encoding="utf-8")
check("log file is written in the data folder, once per message", text.count("hello log") == 1 and "WARNING" in text)
check("log level setting is read (bad values fall back to INFO)", logging.getLogger("chui").level == logging.DEBUG and Settings(data_dir=folder, log_level="loud").log_level == "INFO")

# ------------------------------------------------------------------ whole core
core = build_core_context(Settings(data_dir=tmp(), ollama_model="m"))
cid = core.chats.create_chat("end to end")
core.chats.add_user_message(cid, "hello")
check("build_core_context wires everything", core.database.schema_version() == LATEST_VERSION and core.chats.messages(cid)[0]["content"] == "hello"
      and core.ollama.model == "m" and core.config.database_path.exists())
core.close()

failed = [r for r in results if not r[1]]
for name, ok, detail in results:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   [{detail}]"))
print(f"\nCORE: {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
