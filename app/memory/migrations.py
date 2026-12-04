"""Versioned schema migrations (SQLite ``PRAGMA user_version``).

Each migration runs in its own transaction with foreign keys off, then
the result is checked with ``PRAGMA foreign_key_check`` before it is
committed. A failure rolls that migration back and raises
``MigrationError``; before anything is changed, an existing database is
copied to ``data/backups/``.

Add a new schema change as a new ``Migration`` at the end of
``MIGRATIONS``. Never edit one that has shipped.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.core.errors import MigrationError

log = logging.getLogger("chui.migrations")

KEEP_BACKUPS = 5


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    apply: Callable[[sqlite3.Connection], None]


def _run(conn: sqlite3.Connection, script: str) -> None:
    """Run a multi-statement script inside the current transaction
    (``executescript`` would commit it). Triggers contain ';' inside
    BEGIN...END, so statements are split with SQLite's own completeness test."""
    pending = ""

    for piece in script.split(";"):
        pending += piece + ";"

        if sqlite3.complete_statement(pending):
            if pending.strip(" \n;"):
                conn.execute(pending)
            pending = ""

    if pending.strip(" \n;"):
        conn.execute(pending.rstrip("; \n"))


# --------------------------------------------------------------------- 1


def _baseline(conn: sqlite3.Connection) -> None:
    """The schema Chui-Mui shipped with up to Batch 4.3 (kept so databases
    from those versions upgrade through the same path as a new one)."""
    _run(
        conn,
        """
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL DEFAULT 'New Chat',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            archived INTEGER NOT NULL DEFAULT 0,
            pinned INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            sequence INTEGER NOT NULL,
            FOREIGN KEY (conversation_id)
                REFERENCES conversations(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_messages_conversation
            ON messages(conversation_id, sequence);
        CREATE INDEX IF NOT EXISTS idx_conversations_updated
            ON conversations(updated_at DESC);
        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_activity_created
            ON activity_log(id DESC)
        """,
    )


# --------------------------------------------------------------------- 2


def _vaartaa_schema(conn: sqlite3.Connection) -> None:
    """Adopt Vaartaa's data model, with integrity added.

    * ``conversations`` becomes ``chats`` (ids kept), ``messages`` points
      at ``chat_id`` and is ordered by id (``sequence`` is gone).
    * Roles are constrained, booleans are 0/1, every timestamp is UTC text
      from SQLite (Vaartaa stored local time; Batch 8 converts on import).
    * Adds attachments, context usage, memories, pins and trusted devices.
      Device tokens are stored as hashes, never in plain text.
    * A trigger keeps ``chats.updated_at`` current when a message is added.
    """
    _run(
        conn,
        """
        CREATE TABLE chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL DEFAULT 'New Chat',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
            pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1))
        );
        INSERT INTO chats (id, title, created_at, updated_at, archived, pinned)
            SELECT id, title, created_at, updated_at, archived, pinned
            FROM conversations;

        CREATE TABLE messages_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );
        INSERT INTO messages_new (id, chat_id, role, content, created_at)
            SELECT id, conversation_id, role, content, created_at
            FROM messages ORDER BY conversation_id, sequence;

        DROP TABLE messages;
        DROP TABLE conversations;
        ALTER TABLE messages_new RENAME TO messages;

        CREATE INDEX idx_messages_chat ON messages(chat_id, id);
        CREATE INDEX idx_chats_updated ON chats(updated_at DESC);

        CREATE TRIGGER trg_messages_touch_chat AFTER INSERT ON messages
        BEGIN
            UPDATE chats SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.chat_id;
        END;

        CREATE TABLE message_attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            attachment_type TEXT NOT NULL,
            original_filename TEXT NOT NULL,
            storage_path TEXT NOT NULL,
            size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
        );
        CREATE INDEX idx_attachments_message ON message_attachments(message_id);

        CREATE TABLE chat_context_usage (
            chat_id INTEGER PRIMARY KEY,
            prompt_tokens INTEGER NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );

        CREATE TABLE chat_memories (
            chat_id INTEGER PRIMARY KEY,
            summary_text TEXT NOT NULL,
            covered_through_message_id INTEGER NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );

        CREATE TABLE chat_memory_pins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            content TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );
        CREATE INDEX idx_pins_chat ON chat_memory_pins(chat_id);

        CREATE TABLE trusted_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL UNIQUE,
            device_name TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TEXT
        )
        """,
    )


# --------------------------------------------------------------------- 3


def _conversation_engine(conn: sqlite3.Connection) -> None:
    """Per-chat context settings, chapters, and context events.

    * ``chats.context_window`` is fixed per chat. NULL (chats from before
      this version) is stamped with the current setting on first use.
    * ``memory_mode`` / ``memory_slots``: rolling summary, or N chapters.
    * ``continued_from``: the chat this one was continued from.
    * ``chat_memory_chapters``: one row per summary chapter (and a seed).
    * ``chat_context_events``: where a context reset happened (for the divider).
    * ``chat_memories.passes``: how many times the rolling summary was rewritten.
    * ``chat_context_usage.chars_per_token``: per-chat token-estimate calibration.
    """
    _run(
        conn,
        """
        ALTER TABLE chats ADD COLUMN context_window INTEGER
            CHECK (context_window IS NULL OR context_window >= 1024);
        ALTER TABLE chats ADD COLUMN memory_mode TEXT NOT NULL DEFAULT 'rolling'
            CHECK (memory_mode IN ('rolling', 'slots'));
        ALTER TABLE chats ADD COLUMN memory_slots INTEGER NOT NULL DEFAULT 3
            CHECK (memory_slots BETWEEN 2 AND 5);
        ALTER TABLE chats ADD COLUMN continued_from INTEGER
            REFERENCES chats(id) ON DELETE SET NULL;

        ALTER TABLE chat_memories ADD COLUMN passes INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE chat_context_usage ADD COLUMN chars_per_token REAL;

        CREATE TABLE chat_memory_chapters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            kind TEXT NOT NULL DEFAULT 'chapter' CHECK (kind IN ('chapter', 'seed')),
            summary_text TEXT NOT NULL,
            first_message_id INTEGER,
            last_message_id INTEGER,
            tokens INTEGER NOT NULL DEFAULT 0 CHECK (tokens >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );
        CREATE INDEX idx_chapters_chat ON chat_memory_chapters(chat_id, id);

        CREATE TABLE chat_context_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            after_message_id INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('reset')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );
        CREATE INDEX idx_context_events_chat ON chat_context_events(chat_id, id)
        """,
    )


# --------------------------------------------------------------------- 4


def _import_log(conn: sqlite3.Connection) -> None:
    """Remembers which Vaartaa chats were imported, so importing twice never duplicates."""
    _run(
        conn,
        """
        CREATE TABLE imported_chats (
            source TEXT NOT NULL,
            source_chat_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (source, source_chat_id),
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
        )
        """,
    )


# --------------------------------------------------------------------- 5


def _chat_jobs(conn: sqlite3.Connection) -> None:
    """Actions Chui-Mui took on the computer, kept with the message that asked for them."""
    _run(
        conn,
        """
        CREATE TABLE chat_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            tool TEXT NOT NULL,
            summary TEXT NOT NULL,
            state TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE,
            FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
        );
        CREATE INDEX idx_chat_jobs_chat ON chat_jobs(chat_id, message_id, id)
        """,
    )


MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "baseline", _baseline),
    Migration(2, "vaartaa-schema", _vaartaa_schema),
    Migration(3, "conversation-engine", _conversation_engine),
    Migration(4, "import-log", _import_log),
    Migration(5, "chat-jobs", _chat_jobs),
)

LATEST_VERSION = MIGRATIONS[-1].version


# ------------------------------------------------------------------ runner


def current_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _has_tables(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' LIMIT 1"
    ).fetchone()
    return row is not None


def _backup(conn: sqlite3.Connection, db_path: Path, backups_dir: Path, target: int) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = backups_dir / f"{db_path.stem}-before-v{target}-{stamp}.db"

    copy = sqlite3.connect(destination)
    try:
        conn.backup(copy)
    finally:
        copy.close()

    old = sorted(backups_dir.glob(f"{db_path.stem}-before-v*.db"), key=lambda p: p.stat().st_mtime)
    for stale in old[:-KEEP_BACKUPS]:
        stale.unlink(missing_ok=True)

    return destination


def migrate(conn: sqlite3.Connection, db_path: Path, backups_dir: Path | None = None) -> int:
    """Bring the database to the latest schema. Returns the version reached.

    ``conn`` must be in autocommit mode (``isolation_level=None``).
    """
    version = current_version(conn)

    if version > LATEST_VERSION:
        raise MigrationError(
            f"This database (schema v{version}) was made by a newer Chui-Mui "
            f"(this one understands up to v{LATEST_VERSION}). Update Chui-Mui."
        )

    pending = [m for m in MIGRATIONS if m.version > version]

    if not pending:
        return version

    if backups_dir is not None and _has_tables(conn):
        saved = _backup(conn, db_path, backups_dir, pending[-1].version)
        log.info("Backed up the database to %s before migrating", saved)

    conn.execute("PRAGMA foreign_keys = OFF")

    try:
        for migration in pending:
            conn.execute("BEGIN IMMEDIATE")

            try:
                migration.apply(conn)

                problems = conn.execute("PRAGMA foreign_key_check").fetchall()
                if problems:
                    raise MigrationError(
                        f"{len(problems)} rows would break foreign keys after '{migration.name}'."
                    )

                conn.execute(f"PRAGMA user_version = {int(migration.version)}")
                conn.execute("COMMIT")

            except Exception as error:
                conn.execute("ROLLBACK")
                log.exception("Migration %s (%s) failed and was rolled back", migration.version, migration.name)
                raise MigrationError(
                    f"Could not upgrade the database to v{migration.version} ({migration.name}): {error}. "
                    "Your data was left unchanged"
                    + (f"; a backup is in {backups_dir}." if backups_dir else ".")
                ) from error

            log.info("Database migrated to v%s (%s)", migration.version, migration.name)
    finally:
        conn.execute("PRAGMA foreign_keys = ON")

    return current_version(conn)
