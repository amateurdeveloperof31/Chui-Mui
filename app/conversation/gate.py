"""One operation per chat at a time (reply, compaction, reset)."""

from __future__ import annotations

import threading
from contextlib import contextmanager


class ChatBusy(RuntimeError):
    pass


class ChatGate:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._busy: dict[int, str] = {}

    def acquire(self, chat_id: int, what: str) -> bool:
        with self._lock:
            if chat_id in self._busy:
                return False
            self._busy[chat_id] = what
            return True

    def release(self, chat_id: int) -> None:
        with self._lock:
            self._busy.pop(chat_id, None)

    def any_busy(self) -> bool:
        with self._lock:
            return bool(self._busy)

    def what(self, chat_id: int) -> str | None:
        with self._lock:
            return self._busy.get(chat_id)

    @contextmanager
    def hold(self, chat_id: int, what: str):
        if not self.acquire(chat_id, what):
            raise ChatBusy(f"This chat is busy ({self.what(chat_id)}).")
        try:
            yield
        finally:
            self.release(chat_id)
