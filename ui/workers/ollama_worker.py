import logging
import threading

from PySide6.QtCore import QObject, Signal

from app.core.errors import OllamaError
from app.services.ollama_client import OllamaClient

log = logging.getLogger("chui.worker")


class OllamaWorker(QObject):
    """Runs one blocking Ollama request off the UI thread.

    The request runs on a daemon Python thread rather than a QThread:
    an HTTP call cannot be interrupted, and a daemon thread never blocks
    or crashes app shutdown while a reply is still generating. The
    signals are delivered to the UI thread through Qt's queued
    connections.
    """

    finished = Signal(str)
    failed = Signal(str)
    done = Signal()

    def __init__(self, client: OllamaClient, messages: list[dict[str, str]]) -> None:
        super().__init__()
        self.client = client
        self.messages = messages
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return

        self._thread = threading.Thread(
            target=self.run,
            name="ChuiMuiOllama",
            daemon=True,
        )
        self._thread.start()

    def run(self) -> None:
        try:
            response = self.client.chat(self.messages)

        except OllamaError as exc:
            log.warning("Reply failed: %s (%s)", exc, type(exc).__name__)
            self.failed.emit(str(exc))

        except Exception as exc:  # noqa: BLE001 - surface anything to the UI
            log.exception("Unexpected error while asking the model")
            self.failed.emit(f"Unexpected model error: {exc}")

        else:
            self.finished.emit(response)

        finally:
            self.done.emit()
