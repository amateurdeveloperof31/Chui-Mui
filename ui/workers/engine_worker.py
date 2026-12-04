import logging
import threading
import time

from PySide6.QtCore import QObject, Signal

from app.agent.approval import AgentHooks
from app.conversation.gate import ChatBusy
from app.core.errors import ContextOverflowError, OllamaError

log = logging.getLogger("chui.worker")

GATE_WAIT_SECONDS = 120


class EngineWorker(QObject):
    """Runs one send (and the compaction that may follow) off the UI thread.

    A daemon Python thread, not a QThread: an HTTP call can't be interrupted
    and a daemon never blocks app shutdown. Signals reach the UI thread
    through Qt's queued connections.
    """

    saved = Signal(int)          # the user's message was stored
    replied = Signal(object)     # SendResult
    failed = Signal(str, str)    # error text, guard kind ("" for ordinary errors)
    compacted = Signal(object)   # CompactionResult
    done = Signal()
    approval_needed = Signal(object)   # PendingApproval: the UI asks, then answers it
    agent_status = Signal(str)         # what the agent is doing right now
    agent_job = Signal(object)         # progress of one action (for the job cards)

    def __init__(self, engine, chat_id: int, text: str, image_path=None) -> None:
        super().__init__()
        self.engine = engine
        self.chat_id = chat_id
        self.text = text
        self.image_path = image_path
        self.cancelled = False
        self.phase = "reply"     # "reply" until answered, then "compacting"
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self.run, name="ChuiMuiEngine", daemon=True)
            self._thread.start()

    def cancel(self) -> None:
        self.cancelled = True

    def run(self) -> None:
        try:
            result = self._send_when_free()
            self.phase = "compacting"
            self.replied.emit(result)

            if result.compaction_due and not self.cancelled:
                try:
                    outcome = self.engine.compact_if_needed(self.chat_id, is_cancelled=lambda: self.cancelled)
                    self.compacted.emit(outcome)
                except Exception:  # noqa: BLE001 - the reply is already delivered; try again next time
                    log.warning("Background compaction failed", exc_info=True)

        except ContextOverflowError as exc:
            kind = exc.check.state.value if exc.check is not None else "blocked"
            self.failed.emit(str(exc), kind)

        except OllamaError as exc:
            log.warning("Reply failed: %s (%s)", exc, type(exc).__name__)
            self.failed.emit(str(exc), "")

        except Exception as exc:  # noqa: BLE001 - surface anything to the UI
            log.exception("Unexpected error while sending")
            self.failed.emit(f"Unexpected error: {exc}", "")

        finally:
            self.done.emit()

    def _send_when_free(self):
        """A background compaction may still hold the chat for a moment."""
        deadline = time.monotonic() + GATE_WAIT_SECONDS
        while True:
            try:
                hooks = AgentHooks(
                    ask=lambda pending: self.approval_needed.emit(pending),
                    cancelled=lambda: self.cancelled,
                    status=lambda text: self.agent_status.emit(text),
                    job=lambda event: self.agent_job.emit(event),
                )
                return self.engine.send(
                    self.chat_id, self.text, self.image_path, on_saved=lambda mid: self.saved.emit(mid), agent=hooks
                )
            except ChatBusy:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)


class CallWorker(QObject):
    """Runs one function off the UI thread (used for building a chat seed)."""

    result = Signal(object)
    failed = Signal(str)
    done = Signal()

    def __init__(self, function) -> None:
        super().__init__()
        self._function = function

    def start(self) -> None:
        threading.Thread(target=self._run, name="ChuiMuiCall", daemon=True).start()

    def _run(self) -> None:
        try:
            self.result.emit(self._function())
        except Exception as exc:  # noqa: BLE001 - shown to the person
            log.warning("Background call failed: %s", exc)
            self.failed.emit(str(exc))
        finally:
            self.done.emit()
