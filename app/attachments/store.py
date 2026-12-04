"""Files attached to messages, kept under ``<data_dir>/attachments``.

Database rows hold paths *relative* to that folder, so moving the data
directory never breaks old chats. ``resolve`` refuses anything that would
point outside it.
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from app.core.errors import AttachmentError

log = logging.getLogger("chui.attachments")


class AttachmentStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def save(self, source: Path) -> tuple[str, int]:
        """Copy ``source`` into the store. Returns (relative path, size)."""
        source = Path(source)
        try:
            data = source.read_bytes()
            self.root.mkdir(parents=True, exist_ok=True)
            name = f"{uuid.uuid4().hex}{source.suffix.lower()}"
            (self.root / name).write_bytes(data)
        except OSError as exc:
            raise AttachmentError(f"Could not store the attachment: {exc}") from exc
        return name, len(data)

    def resolve(self, relative: str) -> Path:
        rel = Path(relative)
        if rel.is_absolute():
            raise AttachmentError("Attachment paths must be relative.")
        root = self.root.resolve()
        path = (root / rel).resolve()
        if root != path and root not in path.parents:
            raise AttachmentError("Attachment path is outside the attachment folder.")
        return path

    def read_bytes(self, relative: str) -> bytes:
        try:
            return self.resolve(relative).read_bytes()
        except OSError as exc:
            raise AttachmentError(f"Could not read the attachment: {exc}") from exc

    def delete(self, relative: str) -> None:
        try:
            self.resolve(relative).unlink(missing_ok=True)
        except (OSError, AttachmentError):
            log.warning("Could not delete attachment %s", relative)
