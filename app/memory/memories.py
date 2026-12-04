"""Per-chat memory: the marker, the rolling summary or chapters, pins, and
context events.

``chat_memories.covered_through_message_id`` is THE marker for both memory
modes: messages up to it are represented by the summary (or chapters);
messages after it are sent as written. Writing a summary or chapter and
moving the marker always happen in one transaction.
"""

from __future__ import annotations

from app.memory.database import Database


class ChatMemoryRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    # ------------------------------------------------------------ marker / summary

    def get_memory(self, chat_id: int):
        return self.db.fetch_one("SELECT * FROM chat_memories WHERE chat_id = ?", (chat_id,))

    def get_marker(self, chat_id: int) -> int:
        row = self.get_memory(chat_id)
        return int(row["covered_through_message_id"]) if row else 0

    def upsert_summary(
        self, chat_id: int, summary_text: str, covered_through_message_id: int, *, bump_pass: bool = False
    ) -> None:
        self.db.execute_write(
            """INSERT INTO chat_memories (chat_id, summary_text, covered_through_message_id, passes)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET
                   summary_text = excluded.summary_text,
                   covered_through_message_id = excluded.covered_through_message_id,
                   passes = chat_memories.passes + ?,
                   updated_at = CURRENT_TIMESTAMP""",
            (chat_id, summary_text, int(covered_through_message_id), 1 if bump_pass else 0, 1 if bump_pass else 0),
        )

    # ------------------------------------------------------------ chapters (slots mode)

    def get_chapters(self, chat_id: int):
        return self.db.fetch_all(
            "SELECT * FROM chat_memory_chapters WHERE chat_id = ? ORDER BY id ASC", (chat_id,)
        )

    def count_chapters(self, chat_id: int, kind: str = "chapter") -> int:
        return int(
            self.db.fetch_one(
                "SELECT COUNT(*) FROM chat_memory_chapters WHERE chat_id = ? AND kind = ?", (chat_id, kind)
            )[0]
        )

    def add_chapter_and_move_marker(
        self, chat_id: int, text: str, first_message_id: int, last_message_id: int, tokens: int
    ) -> int:
        with self.db.transaction() as conn:
            cursor = conn.execute(
                """INSERT INTO chat_memory_chapters
                       (chat_id, kind, summary_text, first_message_id, last_message_id, tokens)
                   VALUES (?, 'chapter', ?, ?, ?, ?)""",
                (chat_id, text, first_message_id, last_message_id, max(0, int(tokens))),
            )
            conn.execute(
                """INSERT INTO chat_memories (chat_id, summary_text, covered_through_message_id, passes)
                   VALUES (?, '', ?, 0)
                   ON CONFLICT(chat_id) DO UPDATE SET
                       covered_through_message_id = excluded.covered_through_message_id,
                       updated_at = CURRENT_TIMESTAMP""",
                (chat_id, int(last_message_id)),
            )
            return int(cursor.lastrowid)

    def add_seed(self, chat_id: int, text: str, tokens: int) -> int:
        return self.db.execute_write(
            """INSERT INTO chat_memory_chapters (chat_id, kind, summary_text, tokens)
               VALUES (?, 'seed', ?, ?)""",
            (chat_id, text, max(0, int(tokens))),
            return_lastrowid=True,
        )

    # ------------------------------------------------------------ reset / events

    def reset_context(self, chat_id: int, last_message_id: int) -> None:
        """Start the model's view of this chat afresh. Messages stay; pins stay."""
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM chat_memory_chapters WHERE chat_id = ?", (chat_id,))
            conn.execute(
                """INSERT INTO chat_memories (chat_id, summary_text, covered_through_message_id, passes)
                   VALUES (?, '', ?, 0)
                   ON CONFLICT(chat_id) DO UPDATE SET
                       summary_text = '', covered_through_message_id = excluded.covered_through_message_id,
                       passes = 0, updated_at = CURRENT_TIMESTAMP""",
                (chat_id, int(last_message_id)),
            )
            conn.execute("DELETE FROM chat_context_usage WHERE chat_id = ?", (chat_id,))
            conn.execute(
                "INSERT INTO chat_context_events (chat_id, after_message_id, kind) VALUES (?, ?, 'reset')",
                (chat_id, int(last_message_id)),
            )

    def get_events(self, chat_id: int):
        return self.db.fetch_all(
            "SELECT * FROM chat_context_events WHERE chat_id = ? ORDER BY id ASC", (chat_id,)
        )

    # ------------------------------------------------------------ pins

    def get_active_pins(self, chat_id: int):
        return self.db.fetch_all(
            "SELECT * FROM chat_memory_pins WHERE chat_id = ? AND active = 1 ORDER BY id ASC", (chat_id,)
        )

    def add_pin(self, chat_id: int, content: str) -> int:
        return self.db.execute_write(
            "INSERT INTO chat_memory_pins (chat_id, content) VALUES (?, ?)",
            (chat_id, content),
            return_lastrowid=True,
        )

    def deactivate_pin(self, pin_id: int) -> bool:
        return self.db.execute_write(
            "UPDATE chat_memory_pins SET active = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (pin_id,)
        ) > 0

    def update_pin(self, pin_id: int, content: str) -> bool:
        return self.db.execute_write(
            "UPDATE chat_memory_pins SET content = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND active = 1",
            (content, pin_id),
        ) > 0
