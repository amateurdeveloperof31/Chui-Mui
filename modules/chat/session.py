"""Chat session: the one place that sends messages and stores replies.

The page only displays; every write to chat history goes through here,
so the busy lock, persistence rules and error handling live in one spot.
It is a thin Qt adapter over ``ConversationEngine`` (app/conversation),
which does the real work: budgets, memory, compaction, the model call.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

from app.memory.activity_log import ActivityLog
from app.conversation.budget import GuardState
from app.services.chat_store import ChatStore
from app.services.ollama_client import OllamaClient
from ui.shell.events import AppEvents
from ui.workers.engine_worker import EngineWorker


log = logging.getLogger("chui.chat")


class ChatBusyError(RuntimeError):
    pass


class ChatSession(QObject):
    message_added = Signal(int, str, str)  # chat_id, role, content
    reply_failed = Signal(int, str)        # chat_id, error text
    thinking_changed = Signal(int, bool)   # chat_id, thinking?
    context_changed = Signal(int)          # chat_id: refresh the meter
    compacting_changed = Signal(int, bool) # chat_id, summarising right now?
    guard_blocked = Signal(int, str, str)  # chat_id, kind, text: UI shows a choice
    cut_off = Signal(int)                  # the reply hit the window and was cut short
    memory_updated = Signal(int)           # a summary was written: redraw the divider
    send_refused = Signal(int, str, str)   # chat_id, text, why: put the text back
    approval_needed = Signal(int, object)  # chat_id, PendingApproval: ask the person
    agent_status = Signal(int, str)        # chat_id, what the agent is doing
    agent_job = Signal(int, object)        # chat_id, progress of one action

    def __init__(
        self,
        repository: ChatStore,
        events: AppEvents,
        ollama: OllamaClient,
        activity: ActivityLog | None = None,
        engine=None,
    ) -> None:
        super().__init__()
        self._repository = repository
        self._ollama = ollama
        self._engine = engine
        self._events = events
        self._activity = activity
        self._worker: EngineWorker | None = None
        self._bg: EngineWorker | None = None   # replied, now compacting
        self._pending_chat_id: int | None = None

    # ---------------------------------------------------------- state

    def is_busy(self) -> bool:
        return self._worker is not None

    @property
    def pending_chat_id(self) -> int | None:
        return self._pending_chat_id

    # ---------------------------------------------------------- chats

    def ensure_chat(self, chat_id: int | None, first_message: str) -> int:
        """Return ``chat_id``, creating the chat if it does not exist yet."""
        if chat_id is not None and self._repository.get_chat(chat_id) is not None:
            return chat_id

        new_id = self._repository.create_chat(first_message)
        self._events.chats_changed.emit()
        self._log("chat", "Started a chat", self._title(new_id))
        return new_id

    def rename(self, chat_id: int, title: str) -> None:
        if title.strip():
            self._repository.rename_chat(chat_id, title)
            self._events.chats_changed.emit()
            self._log("edit", "Renamed a chat", self._title(chat_id))

    def can_delete(self, chat_id: int) -> bool:
        return chat_id != self._pending_chat_id

    def delete(self, chat_id: int) -> None:
        if not self.can_delete(chat_id):
            raise ChatBusyError("Wait for Chui-Mui to finish replying in this chat.")

        title = self._title(chat_id)
        self._repository.delete_chat(chat_id)
        self._events.chats_changed.emit()
        self._log("trash", "Deleted a chat", title)

    # ---------------------------------------------------------- messaging

    def send(self, chat_id: int, text: str, image_path=None) -> bool:
        """Request a reply. False if refused (the page puts the text back)."""
        text = text.strip()

        if not text or self.is_busy():
            return False

        check = self._engine.preflight(chat_id, text, 1 if image_path else 0)

        if check.state is GuardState.MESSAGE_TOO_LARGE:
            self.guard_blocked.emit(chat_id, "message_too_large", "")
            self.send_refused.emit(chat_id, text, "message_too_large")
            return False

        if check.state in (GuardState.NEEDS_COMPACTION, GuardState.BLOCKED) and check.slots_full:
            self.guard_blocked.emit(chat_id, "blocked", "")
            self.send_refused.emit(chat_id, text, "blocked")
            return False

        # A new message pauses a summary still being written in the background.
        if self._bg is not None:
            self._bg.cancel()

        self._pending_chat_id = chat_id

        worker = EngineWorker(self._engine, chat_id, text, image_path)
        worker.saved.connect(lambda _id, c=chat_id, t=text: self._on_saved(c, t))
        worker.replied.connect(lambda result, w=worker: self._on_reply(w, result))
        worker.failed.connect(lambda err, kind, w=worker, t=text: self._on_failure(w, t, err, kind))
        worker.compacted.connect(lambda res, c=chat_id: self._on_compacted(c, res))
        worker.done.connect(lambda w=worker: self._on_done(w))
        worker.approval_needed.connect(lambda pending, c=chat_id: self.approval_needed.emit(c, pending))
        worker.agent_status.connect(lambda text, c=chat_id: self.agent_status.emit(c, text))
        worker.agent_job.connect(lambda event, c=chat_id: self.agent_job.emit(c, event))
        self._worker = worker

        self._events.busy_changed.emit(True)
        self.thinking_changed.emit(chat_id, True)
        if check.state is GuardState.NEEDS_COMPACTION:
            self.compacting_changed.emit(chat_id, True)
        worker.start()
        return True

    def stop(self) -> None:
        """Stop the reply that is in progress (an agent run stops before its next step)."""
        if self._worker is not None:
            self._worker.cancel()

    # ---------------------------------------------------------- worker callbacks

    def _on_saved(self, chat_id: int, text: str) -> None:
        self.message_added.emit(chat_id, "user", text)
        self._events.chats_changed.emit()

    def _on_reply(self, worker: EngineWorker, result) -> None:
        chat_id = worker.chat_id
        if self._worker is worker:
            self._worker = None
            self._bg = worker
            self._pending_chat_id = None

        if self._repository.get_chat(chat_id) is None:
            return

        self.compacting_changed.emit(chat_id, False)
        self.thinking_changed.emit(chat_id, False)
        self.message_added.emit(chat_id, "assistant", result.content)
        self.context_changed.emit(chat_id)
        if result.cut_off:
            self.cut_off.emit(chat_id)
        self._events.chats_changed.emit()
        self._events.busy_changed.emit(False)
        self._log("sparkle", "Chui-Mui replied", self._title(chat_id))

    def _on_failure(self, worker: EngineWorker, text: str, error: str, kind: str) -> None:
        chat_id = worker.chat_id
        if self._worker is worker:
            self._worker = None
            self._pending_chat_id = None

        self.compacting_changed.emit(chat_id, False)
        self.thinking_changed.emit(chat_id, False)
        self._events.busy_changed.emit(False)

        if kind in ("blocked", "needs_compaction", "message_too_large"):
            self.guard_blocked.emit(chat_id, "blocked" if kind != "message_too_large" else kind, error)
            self.send_refused.emit(chat_id, text, kind)
        else:
            # Shown, never saved: an error must not become conversation history.
            self.reply_failed.emit(chat_id, error)
        self.context_changed.emit(chat_id)

    def _on_compacted(self, chat_id: int, outcome) -> None:
        if outcome.compacted:
            self.memory_updated.emit(chat_id)
        self.context_changed.emit(chat_id)

    def _on_done(self, worker: EngineWorker) -> None:
        if self._worker is worker:
            self._worker = None
            self._pending_chat_id = None
        if self._bg is worker:
            self._bg = None
        worker.deleteLater()

    # ---------------------------------------------------------- context actions

    def info(self, chat_id: int):
        return self._engine.info(chat_id)

    def reset_context(self, chat_id: int) -> None:
        self._engine.reset_context(chat_id)
        self._log("edit", "Reset a chat's context", self._title(chat_id))
        self.context_changed.emit(chat_id)

    def preview_seed(self, chat_id: int) -> str:
        return self._engine.preview_seed(chat_id)

    def continue_in_new_chat(self, chat_id: int, seed: str | None = None) -> int:
        new_id = self._engine.start_new_chat(chat_id, seed)
        self._events.chats_changed.emit()
        self._log("chat", "Continued a chat in a new one", self._title(new_id))
        return new_id

    # ---------------------------------------------------------- activity

    def _title(self, chat_id: int) -> str:
        chat = self._repository.get_chat(chat_id)
        return str(chat["title"]) if chat else ""

    def _log(self, kind: str, title: str, detail: str = "") -> None:
        if self._activity is None:
            return

        try:
            self._activity.record(kind, title, detail)
        except Exception:  # noqa: BLE001 - logging must never break chat
            log.exception("Could not record activity")
            return

        self._events.activity_logged.emit()
