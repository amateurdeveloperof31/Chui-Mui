"""Import a Vaartaa database (``db/vcs``) into Chui-Mui.

What it fixes on the way in:

* Timestamps: Vaartaa stored local time as plain text; Chui-Mui stores UTC.
  Each value is read as local time (the machine's zone unless told
  otherwise) and converted.
* Device tokens: Vaartaa kept pairing tokens in plain text; they are stored
  hashed here, so the paired phones keep working but the database no longer
  holds usable tokens.
* Ids: chats and messages get fresh ids; the memory marker and attachments
  are remapped to match.
* Safety: the source is opened read-only, the Chui-Mui database is backed up
  first, every row goes in one transaction, and a log of what was imported
  makes a second run skip chats it already has.

Qt-free; ``python -m app.migration.vaartaa <path to vcs>`` works too.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone, tzinfo
from pathlib import Path

from app.attachments.store import AttachmentStore
from app.core.constants import ROLES
from app.core.errors import StorageError
from app.memory.database import Database
from app.security.tokens import hash_token

log = logging.getLogger("chui.migration")

REQUIRED_TABLES = {"chats", "messages"}


@dataclass
class ImportPreview:
    chats: int = 0
    messages: int = 0
    attachments: int = 0
    pins: int = 0
    devices: int = 0
    already_imported: int = 0


@dataclass
class ImportReport:
    chats: int = 0
    messages: int = 0
    attachments: int = 0
    attachment_files: int = 0
    pins: int = 0
    memories: int = 0
    devices: int = 0
    skipped_chats: int = 0
    warnings: list[str] = field(default_factory=list)
    backup: Path | None = None


def to_utc(value, tz: tzinfo | None = None) -> str | None:
    """Local-time text from Vaartaa -> 'YYYY-MM-DD HH:MM:SS' in UTC (None if unreadable)."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz) if tz is not None else parsed.astimezone()
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class _Source(sqlite3.Connection):
    """A read-only Vaartaa connection that remembers which tables it has."""

    tables: set[str] = set()


def _open_source(path: Path) -> _Source:
    path = Path(path)
    if not path.is_file():
        raise StorageError(f"No Vaartaa database at {path}.")
    try:
        conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True, timeout=10, factory=_Source)
        conn.row_factory = sqlite3.Row
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.Error as error:
        raise StorageError(f"That file isn't a readable database: {error}") from error
    if not REQUIRED_TABLES <= names:
        conn.close()
        raise StorageError("That doesn't look like a Vaartaa database (no chats / messages tables).")
    conn.tables = names
    return conn


def _count(conn: _Source, table: str) -> int:
    if table not in conn.tables:
        return 0
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _source_key(path: Path) -> str:
    return str(Path(path).resolve())


def scan(source_db: Path, target: Database | None = None) -> ImportPreview:
    """What an import would bring in. Writes nothing."""
    src = _open_source(source_db)
    try:
        preview = ImportPreview(
            chats=_count(src, "chats"),
            messages=_count(src, "messages"),
            attachments=_count(src, "message_attachments"),
            pins=_count(src, "chat_memory_pins"),
            devices=_count(src, "trusted_devices"),
        )
        if target is not None:
            done = target.fetch_one("SELECT COUNT(*) FROM imported_chats WHERE source = ?", (_source_key(source_db),))
            preview.already_imported = int(done[0])
        return preview
    finally:
        src.close()


def _safe_source_file(root: Path | None, relative: str) -> Path | None:
    if root is None:
        return None
    rel = Path(relative)
    if rel.is_absolute():
        return None
    base = root.resolve()
    path = (base / rel).resolve()
    if base != path and base not in path.parents:
        return None
    return path if path.is_file() else None


def import_vaartaa(
    target: Database,
    source_db: Path,
    *,
    store: AttachmentStore,
    source_attachments: Path | None = None,
    tz: tzinfo | None = None,
    backups_dir: Path | None = None,
) -> ImportReport:
    """Bring Vaartaa chats, memory, pins, attachments and paired devices over."""
    src = _open_source(source_db)
    report = ImportReport()
    key = _source_key(source_db)
    copied: list[str] = []

    if source_attachments is None:
        # Vaartaa kept images under <project>/data/attachments, with the db in <project>/db/vcs.
        guess = Path(source_db).resolve().parent.parent / "data" / "attachments"
        source_attachments = guess if guess.is_dir() else None

    try:
        report.backup = _backup(target, backups_dir)

        with target.transaction() as conn:
            done = {int(r[0]) for r in conn.execute("SELECT source_chat_id FROM imported_chats WHERE source = ?", (key,))}
            message_map: dict[int, int] = {}

            for chat in src.execute("SELECT * FROM chats ORDER BY id"):
                old_id = int(chat["id"])
                if old_id in done:
                    report.skipped_chats += 1
                    continue

                created = to_utc(chat["created_at"], tz)
                updated = to_utc(chat["updated_at"], tz) or created
                new_chat = conn.execute(
                    "INSERT INTO chats (title, created_at, updated_at) VALUES (?, COALESCE(?, CURRENT_TIMESTAMP), COALESCE(?, CURRENT_TIMESTAMP))",
                    (str(chat["title"] or "Imported chat"), created, updated),
                ).lastrowid
                conn.execute("INSERT INTO imported_chats (source, source_chat_id, chat_id) VALUES (?, ?, ?)", (key, old_id, new_chat))
                report.chats += 1

                chat_messages: dict[int, int] = {}
                for msg in src.execute("SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (old_id,)):
                    role, content = str(msg["role"] or ""), msg["content"]
                    if role not in ROLES or content is None:
                        report.warnings.append(f"Skipped message {msg['id']} in “{chat['title']}” (role {role!r}).")
                        continue
                    new_msg = conn.execute(
                        "INSERT INTO messages (chat_id, role, content, created_at) VALUES (?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))",
                        (new_chat, role, str(content), to_utc(msg["created_at"], tz)),
                    ).lastrowid
                    message_map[int(msg["id"])] = int(new_msg)
                    chat_messages[int(msg["id"])] = int(new_msg)
                    report.messages += 1

                # The insert trigger moves updated_at to "now"; restore the real one.
                conn.execute("UPDATE chats SET updated_at = COALESCE(?, updated_at) WHERE id = ?", (updated, new_chat))

                _memory(src, conn, old_id, int(new_chat), chat_messages, report, tz)
                _pins(src, conn, old_id, int(new_chat), report, tz)

            _attachments(src, conn, message_map, store, source_attachments, copied, report, tz)
            _devices(src, conn, report, tz)

        log.info("Imported Vaartaa data from %s: %s", source_db, report)
        return report

    except Exception:
        for name in copied:          # the transaction rolled back; drop the files it had copied
            store.delete(name)
        raise
    finally:
        src.close()


def _memory(src, conn, old_chat, new_chat, chat_messages, report, tz) -> None:
    if "chat_memories" not in src.tables:
        return
    row = src.execute("SELECT * FROM chat_memories WHERE chat_id = ?", (old_chat,)).fetchone()
    if row is None or not str(row["summary_text"] or "").strip():
        return
    covered = int(row["covered_through_message_id"] or 0)
    # Nearest imported message at or before the old marker (0 = nothing summarised).
    marker = max((new for old, new in chat_messages.items() if old <= covered), default=0)
    conn.execute(
        """INSERT INTO chat_memories (chat_id, summary_text, covered_through_message_id, passes, updated_at)
           VALUES (?, ?, ?, 1, COALESCE(?, CURRENT_TIMESTAMP))""",
        (new_chat, str(row["summary_text"]), marker, to_utc(row["updated_at"], tz)),
    )
    report.memories += 1


def _pins(src, conn, old_chat, new_chat, report, tz) -> None:
    if "chat_memory_pins" not in src.tables:
        return
    for row in src.execute("SELECT * FROM chat_memory_pins WHERE chat_id = ? ORDER BY id", (old_chat,)):
        if not str(row["content"] or "").strip():
            continue
        conn.execute(
            """INSERT INTO chat_memory_pins (chat_id, content, active, created_at, updated_at)
               VALUES (?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP), COALESCE(?, CURRENT_TIMESTAMP))""",
            (new_chat, str(row["content"]), 1 if row["active"] else 0, to_utc(row["created_at"], tz), to_utc(row["updated_at"], tz)),
        )
        report.pins += 1


def _attachments(src, conn, message_map, store, source_root, copied, report, tz) -> None:
    if "message_attachments" not in src.tables:
        return
    for row in src.execute("SELECT * FROM message_attachments ORDER BY id"):
        new_msg = message_map.get(int(row["message_id"]))
        if new_msg is None:
            continue
        file = _safe_source_file(source_root, str(row["storage_path"]))
        if file is None:
            report.warnings.append(f"Image “{row['original_filename']}” was not found on disk; its message was imported without it.")
            continue
        name, size = store.save(file)
        copied.append(name)
        conn.execute(
            """INSERT INTO message_attachments (message_id, attachment_type, original_filename, storage_path, size_bytes, created_at)
               VALUES (?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))""",
            (new_msg, str(row["attachment_type"] or "image"), str(row["original_filename"]), name, size, to_utc(row["created_at"], tz)),
        )
        report.attachments += 1
        report.attachment_files += 1


def _devices(src, conn, report, tz) -> None:
    if "trusted_devices" not in src.tables:
        return
    for row in src.execute("SELECT * FROM trusted_devices ORDER BY id"):
        token = str(row["auth_token"] or "")
        if not token:
            continue
        cursor = conn.execute(
            """INSERT OR IGNORE INTO trusted_devices (device_id, device_name, token_hash, created_at, last_seen_at)
               VALUES (?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP), ?)""",
            (str(row["device_id"]), str(row["device_name"]), hash_token(token), to_utc(row["created_at"], tz), to_utc(row["last_seen_at"], tz)),
        )
        if cursor.rowcount:
            report.devices += 1


def _backup(target: Database, backups_dir: Path | None) -> Path | None:
    if backups_dir is None:
        return None
    backups_dir = Path(backups_dir)
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = backups_dir / f"before-vaartaa-import-{stamp}.db"
    try:
        dest = sqlite3.connect(path)
        try:
            target.connection().backup(dest)
        finally:
            dest.close()
    except (sqlite3.Error, OSError) as error:
        raise StorageError(f"Could not back up the database before importing: {error}") from error
    return path


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        sys.stdout.write("usage: python -m app.migration.vaartaa <path to Vaartaa db/vcs>\n")
        return 2
    from app.core.context import build_core_context

    core = build_core_context()
    try:
        source = Path(argv[1])
        preview = scan(source, core.database)
        sys.stdout.write(
            f"Found {preview.chats} chats, {preview.messages} messages, {preview.attachments} images, "
            f"{preview.pins} pins, {preview.devices} devices ({preview.already_imported} chats already imported).\n"
        )
        report = import_vaartaa(core.database, source, store=core.conversation.store, backups_dir=core.config.backups_dir)
        sys.stdout.write(f"{report}\n")
        return 0
    finally:
        core.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
