"""Chats table (Vaartaa's ChatRepository, on the shared Database)."""

from __future__ import annotations

from app.memory.database import Database


class ChatRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    CHAT_COLUMNS = (
        "id, title, created_at, updated_at, pinned, archived, "
        "context_window, memory_mode, memory_slots, continued_from"
    )

    def create_chat(
        self,
        title: str = "New Chat",
        *,
        context_window: int | None = None,
        memory_mode: str = "rolling",
        memory_slots: int = 3,
        continued_from: int | None = None,
    ) -> int:
        return self.db.execute_write(
            """INSERT INTO chats (title, context_window, memory_mode, memory_slots, continued_from)
               VALUES (?, ?, ?, ?, ?)""",
            (title, context_window, memory_mode, int(memory_slots), continued_from),
            return_lastrowid=True,
        )

    def get_chat(self, chat_id: int):
        return self.db.fetch_one(f"SELECT {self.CHAT_COLUMNS} FROM chats WHERE id = ?", (chat_id,))

    def stamp_window(self, chat_id: int, window: int) -> int:
        """Fix the chat's context window if it has none yet; returns the window in force."""
        self.db.execute_write(
            "UPDATE chats SET context_window = ? WHERE id = ? AND context_window IS NULL",
            (int(window), chat_id),
        )
        row = self.db.fetch_one("SELECT context_window FROM chats WHERE id = ?", (chat_id,))
        return int(row["context_window"]) if row and row["context_window"] else int(window)

    def get_all_chats(self, limit: int | None = None):
        query = """SELECT id, title, created_at, updated_at, pinned, archived
                   FROM chats WHERE archived = 0
                   ORDER BY pinned DESC, updated_at DESC, id DESC"""
        parameters: tuple = ()

        if limit is not None:
            query += " LIMIT ?"
            parameters = (int(limit),)

        return self.db.fetch_all(query, parameters)

    def rename_chat(self, chat_id: int, title: str) -> bool:
        # Renaming is not activity: updated_at (the list order) is left alone.
        return self.db.execute_write("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id)) > 0

    def set_pinned(self, chat_id: int, pinned: bool) -> bool:
        return self.db.execute_write("UPDATE chats SET pinned = ? WHERE id = ?", (int(bool(pinned)), chat_id)) > 0

    def set_archived(self, chat_id: int, archived: bool) -> bool:
        return self.db.execute_write("UPDATE chats SET archived = ? WHERE id = ?", (int(bool(archived)), chat_id)) > 0

    def touch(self, chat_id: int) -> bool:
        return self.db.execute_write(
            "UPDATE chats SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (chat_id,)
        ) > 0

    def delete_chat(self, chat_id: int) -> bool:
        """Also removes the chat's messages, attachments, memory and pins (cascade)."""
        return self.db.execute_write("DELETE FROM chats WHERE id = ?", (chat_id,)) > 0

    # -- context usage (how full the model's window was on the last prompt)

    def get_context_usage(self, chat_id: int) -> int | None:
        row = self.db.fetch_one("SELECT prompt_tokens FROM chat_context_usage WHERE chat_id = ?", (chat_id,))
        return None if row is None else int(row["prompt_tokens"])

    def get_chars_per_token(self, chat_id: int) -> float | None:
        row = self.db.fetch_one("SELECT chars_per_token FROM chat_context_usage WHERE chat_id = ?", (chat_id,))
        return None if row is None or row["chars_per_token"] is None else float(row["chars_per_token"])

    def set_context_usage(self, chat_id: int, prompt_tokens: int, chars_per_token: float | None = None) -> None:
        self.db.execute_write(
            """INSERT INTO chat_context_usage (chat_id, prompt_tokens, chars_per_token) VALUES (?, ?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET
                   prompt_tokens = excluded.prompt_tokens,
                   chars_per_token = COALESCE(excluded.chars_per_token, chat_context_usage.chars_per_token),
                   updated_at = CURRENT_TIMESTAMP""",
            (chat_id, max(0, int(prompt_tokens)), chars_per_token),
        )
