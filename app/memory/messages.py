"""Messages table (Vaartaa's MessageRepository). Adding a message also
moves its chat to the top of the list (a database trigger does that, so
no code path can forget)."""

from __future__ import annotations

from app.core.constants import ROLES
from app.core.errors import StorageError
from app.memory.database import Database


class MessageRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def add_message(self, chat_id: int, role: str, content: str) -> int:
        if role not in ROLES:
            raise StorageError(f"Invalid message role: {role!r}")

        return self.db.execute_write(
            "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
            (chat_id, role, content),
            return_lastrowid=True,
        )

    def get_message(self, message_id: int):
        return self.db.fetch_one("SELECT * FROM messages WHERE id = ?", (message_id,))

    def get_messages(self, chat_id: int):
        return self.db.fetch_all("SELECT * FROM messages WHERE chat_id = ? ORDER BY id ASC", (chat_id,))

    def get_messages_after(self, chat_id: int, after_message_id: int = 0):
        return self.db.fetch_all(
            "SELECT * FROM messages WHERE chat_id = ? AND id > ? ORDER BY id ASC",
            (chat_id, after_message_id),
        )

    def get_latest_message(self, chat_id: int):
        return self.db.fetch_one("SELECT * FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT 1", (chat_id,))

    def count_messages(self, chat_id: int) -> int:
        return int(self.db.fetch_one("SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,))[0])

    def delete_message(self, message_id: int) -> bool:
        return self.db.execute_write("DELETE FROM messages WHERE id = ?", (message_id,)) > 0

    def delete_messages(self, chat_id: int) -> bool:
        return self.db.execute_write("DELETE FROM messages WHERE chat_id = ?", (chat_id,)) > 0
