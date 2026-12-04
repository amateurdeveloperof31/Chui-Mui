"""Typed errors for the core.

Everything the core raises on purpose derives from ``ChuiError`` and its
``str()`` is a sentence that is safe to show the person. The UI can pick
wording or a recovery action from the class instead of parsing text, and
nothing is ever swallowed into a fake "assistant" message.
"""

from __future__ import annotations


class ChuiError(RuntimeError):
    """Base class for errors Chui-Mui raises deliberately."""


# ------------------------------------------------------------------ model


class OllamaError(ChuiError):
    """Ollama could not complete a request."""


class ModelNotConfiguredError(OllamaError):
    """No model is selected (or Ollama has none installed to select)."""


class OllamaUnavailableError(OllamaError):
    """Ollama cannot be reached (not running, wrong address, dropped)."""


class OllamaTimeoutError(OllamaError):
    """Ollama did not answer in time."""


class OllamaResponseError(OllamaError):
    """Ollama answered, but with an error or an unusable reply."""


class ModelNotFoundError(OllamaResponseError):
    """Ollama does not have the requested model (not pulled)."""


class NoModelsError(ModelNotFoundError):
    """Ollama is running but has no models installed at all."""


# ---------------------------------------------------------------- storage


class StorageError(ChuiError):
    """The local database could not complete a request."""


class MigrationError(StorageError):
    """A schema migration failed. The database was left as it was."""


class NotFoundError(StorageError):
    """A record that was asked for does not exist."""


# ------------------------------------------------------------ conversation


class ContextError(ChuiError):
    """A problem with a chat's context (budget, memory, summaries)."""


class ContextOverflowError(ContextError):
    """The prompt cannot fit this chat's window. ``check`` says why."""

    def __init__(self, message: str, check=None) -> None:
        super().__init__(message)
        self.check = check


class MemorySummaryError(ContextError):
    """The model could not produce a usable summary."""


class AttachmentError(ChuiError):
    """An attachment was refused or could not be stored or read."""
