"""Message attachments (images today). Used by the conversation engine in Batch 6."""

from __future__ import annotations

from app.memory.database import Database


class MessageAttachmentRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def add_image(self, message_id: int, original_filename: str, storage_path: str, size_bytes: int) -> int:
        return self.db.execute_write(
            """INSERT INTO message_attachments
                   (message_id, attachment_type, original_filename, storage_path, size_bytes)
               VALUES (?, 'image', ?, ?, ?)""",
            (message_id, original_filename, storage_path, max(0, int(size_bytes))),
            return_lastrowid=True,
        )

    def get_for_message(self, message_id: int):
        return self.db.fetch_all(
            "SELECT * FROM message_attachments WHERE message_id = ? ORDER BY id ASC", (message_id,)
        )

    def get_for_messages(self, message_ids) -> dict[int, list]:
        ids = [int(i) for i in message_ids]

        if not ids:
            return {}

        marks = ", ".join("?" for _ in ids)
        rows = self.db.fetch_all(
            f"SELECT * FROM message_attachments WHERE message_id IN ({marks}) ORDER BY id ASC", tuple(ids)
        )

        grouped: dict[int, list] = {}
        for row in rows:
            grouped.setdefault(int(row["message_id"]), []).append(row)
        return grouped

    def get_first_attached_message_id(self, chat_id: int, after_message_id: int = 0) -> int | None:
        row = self.db.fetch_one(
            """SELECT messages.id FROM messages
               INNER JOIN message_attachments ON message_attachments.message_id = messages.id
               WHERE messages.chat_id = ? AND messages.id > ?
               ORDER BY messages.id ASC LIMIT 1""",
            (chat_id, after_message_id),
        )
        return None if row is None else int(row["id"])
