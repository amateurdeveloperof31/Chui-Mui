"""Batch 8 checks: Vaartaa import, pins panel, sidebar More/Less.

    python tests/test_batch8.py .          (from the project root)
"""
import os
import sqlite3
import sys
import tempfile
from datetime import timedelta, timezone
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "0"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
from app.core.context import build_core_context  # noqa: E402
from app.core.errors import StorageError  # noqa: E402
from app.migration import vaartaa  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


IST = timezone(timedelta(hours=5, minutes=30))

# ---- a Vaartaa project on disk
proj = Path(tempfile.mkdtemp())
(proj / "db").mkdir()
(proj / "data" / "attachments").mkdir(parents=True)
(proj / "data" / "attachments" / "a1.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 40)
src_path = proj / "db" / "vcs"
c = sqlite3.connect(src_path)
c.executescript("""
CREATE TABLE chats (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, role VARCHAR(255), content TEXT, created_at VARCHAR(255));
CREATE TABLE message_attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL, attachment_type TEXT NOT NULL, original_filename TEXT NOT NULL, storage_path TEXT NOT NULL, size_bytes INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE chat_memories (chat_id INTEGER PRIMARY KEY, summary_text TEXT NOT NULL, covered_through_message_id INTEGER NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE chat_memory_pins (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, content TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE trusted_devices (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT UNIQUE NOT NULL, device_name TEXT NOT NULL, auth_token TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, last_seen_at TEXT);
INSERT INTO chats VALUES (1,'First','2026-03-01 10:00:00','2026-03-01 10:05:00'),(2,'Second','2026-03-02 09:00:00','2026-03-02 09:01:00');
INSERT INTO messages VALUES (1,1,'user','hi','2026-03-01 10:00:00'),(2,1,'assistant','hello','2026-03-01 10:00:05'),(3,1,'wizard','bad role','2026-03-01 10:01:00'),(4,1,'user','image','2026-03-01 10:02:00'),
 (5,2,'user','two','2026-03-02 09:00:00'),(6,2,'assistant','answer','2026-03-02 09:00:09');
INSERT INTO message_attachments VALUES (1,4,'image','pic.png','a1.png',48,'2026-03-01 10:02:00'),(2,4,'image','gone.png','missing.png',5,'2026-03-01 10:02:00'),(3,4,'image','evil.png','../../etc/passwd',5,'2026-03-01 10:02:00');
INSERT INTO chat_memories VALUES (1,'- likes tea',2,'2026-03-01 10:03:00'),(2,'- chat two memory',5,'2026-03-02 09:01:00');
INSERT INTO chat_memory_pins VALUES (1,1,'Be brief',1,'2026-03-01 10:00:00','2026-03-01 10:00:00');
INSERT INTO trusted_devices VALUES (1,'dev-1','Pixel','SECRET-TOKEN','2026-03-01 11:00:00',NULL);
""")
c.commit()
c.close()
before = src_path.read_bytes()

core = build_core_context()
db, eng = core.database, core.conversation

other = proj / "other.db"
sqlite3.connect(other).execute("CREATE TABLE x(a)").connection.commit()
try:
    vaartaa.scan(other)
    refused = False
except StorageError:
    refused = True
check("a database without chats/messages is refused", refused)

pv = vaartaa.scan(src_path, db)
check("preview counts", (pv.chats, pv.messages, pv.attachments, pv.pins, pv.devices) == (2, 6, 3, 1, 1), pv)

rep = vaartaa.import_vaartaa(db, src_path, store=eng.store, tz=IST, backups_dir=core.config.backups_dir)
check("chats, messages (bad role skipped), memories, pins, devices",
      (rep.chats, rep.messages, rep.memories, rep.pins, rep.devices) == (2, 5, 2, 1, 1), rep)
check("only the real image was copied; missing and escaping paths warned", rep.attachments == 1 and len(rep.warnings) >= 3, rep.warnings)
check("source database is unchanged", src_path.read_bytes() == before)
check("a backup was taken first", rep.backup is not None and rep.backup.exists())

row = db.fetch_one("SELECT created_at FROM messages WHERE content = 'hi'")
check("timestamps: IST local -> UTC", row["created_at"] == "2026-03-01 04:30:00", row["created_at"])
chat1 = db.fetch_one("SELECT id, updated_at FROM chats WHERE title = 'First'")
check("chat updated_at is the real time, not 'now'", chat1["updated_at"] == "2026-03-01 04:35:00", chat1["updated_at"])

marker1 = core.memories.get_marker(int(chat1["id"]))
hello = db.fetch_one("SELECT id FROM messages WHERE content = 'hello'")["id"]
chat2 = db.fetch_one("SELECT id FROM chats WHERE title = 'Second'")
answer_prev = db.fetch_one("SELECT id FROM messages WHERE content = 'two'")["id"]
check("memory markers remapped per chat (no cross-chat leakage)", marker1 == hello and core.memories.get_marker(int(chat2["id"])) == answer_prev, (marker1, hello))
att = db.fetch_one("SELECT storage_path FROM message_attachments")
check("image stored under the new store, relative", att and not Path(att["storage_path"]).is_absolute() and eng.store.resolve(att["storage_path"]).is_file())

dev = core.devices.get_by_token("SECRET-TOKEN")
raw = db.fetch_one("SELECT token_hash FROM trusted_devices")["token_hash"]
check("device token hashed, still authenticates", dev is not None and raw != "SECRET-TOKEN" and "SECRET" not in raw)

check("imported chat works in the engine", eng.info(int(chat1["id"])).summarised and eng.list_pins(int(chat1["id"]))[0][1] == "Be brief")

rep2 = vaartaa.import_vaartaa(db, src_path, store=eng.store, tz=IST)
check("second run imports nothing", rep2.chats == 0 and rep2.skipped_chats == 2 and db.fetch_one("SELECT COUNT(*) FROM chats")[0] == 2)

# ---- all-or-nothing
c = sqlite3.connect(src_path)
c.execute("INSERT INTO chats VALUES (3,'Third','2026-03-03 09:00:00','2026-03-03 09:00:00')")
c.execute("INSERT INTO messages VALUES (7,3,'user','third','2026-03-03 09:00:00')")
c.execute("INSERT INTO message_attachments VALUES (4,7,'image','pic2.png','a1.png',48,'2026-03-03 09:00:00')")
c.commit(); c.close()
orig = vaartaa._devices
vaartaa._devices = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
files_before = len(list(eng.store.root.iterdir()))
try:
    vaartaa.import_vaartaa(db, src_path, store=eng.store, tz=IST)
    failed = False
except RuntimeError:
    failed = True
vaartaa._devices = orig
check("a failure rolls everything back, including copied images",
      failed and db.fetch_one("SELECT COUNT(*) FROM chats")[0] == 2 and len(list(eng.store.root.iterdir())) == files_before)
rep3 = vaartaa.import_vaartaa(db, src_path, store=eng.store, tz=IST)
check("the retry then imports only the new chat", rep3.chats == 1 and rep3.skipped_chats == 2)

check("unreadable timestamps never crash", vaartaa.to_utc("garbage") is None and vaartaa.to_utc(None) is None and vaartaa.to_utc("2026-03-01T10:00:00", IST) == "2026-03-01 04:30:00")

# ---- pins panel
from ui.components.pins_dialog import PinsDialog  # noqa: E402

cid = int(chat1["id"])
dlg = PinsDialog(None, eng, cid)
dlg.new_input.setText("Prefers metric")
dlg._add()
check("panel: add", [t for _i, t in eng.list_pins(cid)] == ["Be brief", "Prefers metric"])
pid = eng.list_pins(cid)[1][0]
dlg.ask_edit = lambda current: ("Prefers imperial", True)
dlg._edit(pid, "Prefers metric")
check("panel: edit", eng.list_pins(cid)[1][1] == "Prefers imperial")
dlg.new_input.setText("x " * 4000)
dlg._add()
check("panel: no-room error is shown, nothing added", dlg.error_label.isVisibleTo(dlg) and len(eng.list_pins(cid)) == 2)
for i in range(7):
    eng.add_pin(cid, f"short fact number {i}")
dlg._reload()
rows = [dlg.list_layout.itemAt(i).widget() for i in range(dlg.list_layout.count())]
check("panel: more than four pins are all listed", len([r for r in rows if r is not None and r.objectName().startswith("pin_row_")]) == 9)
dlg._remove(pid)
check("panel: remove", all(i != pid for i, _t in eng.list_pins(cid)))
dlg.deleteLater()

# ---- sidebar More / Less
from ui.main_window import MainWindow  # noqa: E402

w = MainWindow()
w.show()
w.resize(1250, 800)
for _ in range(5):
    app.processEvents()
sb = w.sidebar


def gy(widget):
    return widget.mapToGlobal(widget.rect().topLeft()).y()


sb.more_section.set_expanded(False, animate=False)
check("collapsed: toggle reads More, below Files", sb.more_row.text() == "More" and gy(sb.more_row) > gy(sb.menu_row("files")))
sb.more_row.click()
for _ in range(5):
    app.processEvents()
sb.more_section.set_expanded(True, animate=False)
for _ in range(5):
    app.processEvents()
extras = [sb.menu_row(m) for m in sb._extra_ids]
check("expanded: toggle reads Less and sits below every extra row", sb.more_row.text() == "Less" and all(gy(sb.more_row) > gy(e) for e in extras) and gy(extras[0]) > gy(sb.menu_row("files")))
sb.more_row.click()
sb.more_section.set_expanded(False, animate=False)
for _ in range(5):
    app.processEvents()
check("collapses back to More", sb.more_row.text() == "More")
w.close()

core.close()
bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 8: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
