"""The UI's single access point for chat data.

A thin facade over the chat and message repositories, so pages and the
chat session never touch SQL or repository details. Batch 6's
conversation engine builds on this and on the memory repositories.
"""

from __future__ import annotations

from app.core.config import Settings
from app.core.constants import ASSISTANT_ROLE, USER_ROLE
from app.memory.chats import ChatRepository
from app.memory.messages import MessageRepository

TITLE_LIMIT = 42      # auto-generated titles from the first message
RENAME_LIMIT = 120    # titles the user types


def make_title(text: str | None) -> str:
    cleaned = " ".join((text or "").split())

    if not cleaned:
        return "New Chat"

    if len(cleaned) <= TITLE_LIMIT:
        return cleaned

    return cleaned[: TITLE_LIMIT - 3].rstrip() + "..."


class ChatStore:
    def __init__(self, chats: ChatRepository, messages: MessageRepository, config: Settings) -> None:
        self._chats = chats
        self._messages = messages
        self._config = config

    def create_chat(self, first_message: str | None = None) -> int:
        """New chats take the current window and memory mode, and keep them for life."""
        return self._chats.create_chat(
            make_title(first_message),
            context_window=self._config.ollama_context_window,
            memory_mode=self._config.memory_mode,
            memory_slots=self._config.memory_slots,
        )

    def get_chat(self, chat_id: int):
        return self._chats.get_chat(chat_id)

    def rename_chat(self, chat_id: int, title: str) -> None:
        cleaned = " ".join((title or "").split())[:RENAME_LIMIT]

        if cleaned:
            self._chats.rename_chat(chat_id, cleaned)

    def set_pinned(self, chat_id: int, pinned: bool) -> None:
        self._chats.set_pinned(chat_id, pinned)

    def delete_chat(self, chat_id: int) -> None:
        self._chats.delete_chat(chat_id)

    def add_user_message(self, chat_id: int, content: str) -> int:
        return self._messages.add_message(chat_id, USER_ROLE, content)

    def add_assistant_message(self, chat_id: int, content: str) -> int:
        return self._messages.add_message(chat_id, ASSISTANT_ROLE, content)

    def list_chats(self, limit: int | None = None):
        return self._chats.get_all_chats(limit)

    def messages(self, chat_id: int):
        return self._messages.get_messages(chat_id)
