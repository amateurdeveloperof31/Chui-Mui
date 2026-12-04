from __future__ import annotations

from app.memory.database import ChatDatabase

TITLE_LIMIT = 42      # auto-generated titles from the first message
RENAME_LIMIT = 120    # titles the user types


def make_title(text: str | None) -> str:
    cleaned = " ".join((text or "").split())

    if not cleaned:
        return "New Chat"

    if len(cleaned) <= TITLE_LIMIT:
        return cleaned

    return cleaned[: TITLE_LIMIT - 3].rstrip() + "..."


class ChatRepository:
    """The single access point for chat data used by the UI."""

    def __init__(self, database: ChatDatabase | None = None) -> None:
        self.db = database or ChatDatabase()

    def create_chat(self, first_message: str | None = None) -> int:
        return self.db.create_conversation(make_title(first_message))

    def get_chat(self, chat_id: int):
        return self.db.get_conversation(chat_id)

    def rename_chat(self, chat_id: int, title: str) -> None:
        cleaned = " ".join((title or "").split())[:RENAME_LIMIT]

        if cleaned:
            self.db.rename_conversation(chat_id, cleaned)

    def delete_chat(self, chat_id: int) -> None:
        self.db.delete_conversation(chat_id)

    def add_user_message(self, chat_id: int, content: str) -> int:
        return self.db.add_message(chat_id, "user", content)

    def add_assistant_message(self, chat_id: int, content: str) -> int:
        return self.db.add_message(chat_id, "assistant", content)

    def list_chats(self, limit: int | None = None):
        return self.db.get_conversations(limit)

    def messages(self, chat_id: int):
        return self.db.get_messages(chat_id)
