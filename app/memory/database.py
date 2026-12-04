"""SQLite access shared by every repository.

One connection per thread (SQLite connections must not cross threads),
one write lock so writers queue instead of failing with "database is
locked", WAL mode, foreign keys always on, and the versioned migrations
applied the first time the file is opened.

Connections run in autocommit mode; a write is either a single statement
(``execute_write``) or an explicit ``transaction()``.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.errors import StorageError
from app.memory.migrations import migrate

log = logging.getLogger("chui.database")


class Database:
    def __init__(self, path: Path, backups_dir: Path | None = None) -> None:
        self.path = Path(path)
        self.backups_dir = Path(backups_dir) if backups_dir is not None else None

        self._local = threading.local()
        self._schema_lock = threading.Lock()
        self._write_lock = threading.RLock()
        self._schema_ready = False

    # ---------------------------------------------------------- connection

    def connection(self) -> sqlite3.Connection:
        conn = getattr(self._local, "connection", None)

        if conn is not None:
            return conn

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
            conn.row_factory = sqlite3.Row

            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 10000")
            conn.execute("PRAGMA synchronous = NORMAL")

            self._ensure_schema(conn)

        except sqlite3.Error as error:
            raise StorageError(f"Could not open the Chui-Mui database at {self.path}: {error}") from error

        self._local.connection = conn
        return conn

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        with self._schema_lock:
            if self._schema_ready:
                return

            conn.execute("PRAGMA journal_mode = WAL")
            migrate(conn, self.path, self.backups_dir)
            self._schema_ready = True

    def initialize(self) -> None:
        """Open (and migrate) now rather than on first use."""
        self.connection()

    def schema_version(self) -> int:
        return int(self.connection().execute("PRAGMA user_version").fetchone()[0])

    def close(self) -> None:
        """Close this thread's connection."""
        conn = getattr(self._local, "connection", None)
        self._local.connection = None

        if conn is not None:
            conn.close()
            log.debug("Database connection closed")

    # ---------------------------------------------------------- queries

    def fetch_one(self, query: str, parameters: tuple = ()):
        return self._guard(lambda: self.connection().execute(query, parameters).fetchone())

    def fetch_all(self, query: str, parameters: tuple = ()) -> list[sqlite3.Row]:
        return self._guard(lambda: self.connection().execute(query, parameters).fetchall())

    def execute_write(self, query: str, parameters: tuple = (), return_lastrowid: bool = False) -> int:
        """Run one write atomically. Returns rows changed (or the new row id)."""
        try:
            with self.transaction() as conn:
                cursor = conn.execute(query, parameters)
                return int(cursor.lastrowid) if return_lastrowid else int(cursor.rowcount)
        except sqlite3.Error as error:
            raise StorageError(f"Database error: {error}") from error

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Several statements, all or nothing. Re-entrant on one thread."""
        conn = self.connection()

        with self._write_lock:
            if conn.in_transaction:  # nested: the outer block commits
                yield conn
                return

            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.Error as error:
                raise StorageError(f"The database is busy: {error}") from error

            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")

    def _guard(self, action):
        try:
            return action()
        except sqlite3.OperationalError as error:
            raise StorageError(f"Database error: {error}") from error
