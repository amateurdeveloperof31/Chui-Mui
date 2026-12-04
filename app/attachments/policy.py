"""What may be attached to a message.

Today: images (JPEG, PNG, WEBP up to 15 MB) for models that can see.
Every other kind is refused with a reason the UI can show as-is.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

MAX_IMAGE_BYTES = 15 * 1024 * 1024
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

_CATEGORIES = {
    "text": {".txt", ".md", ".csv", ".json", ".xml", ".log", ".py", ".js", ".html"},
    "document": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt"},
    "audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg"},
    "video": {".mp4", ".mov", ".mkv", ".avi", ".webm"},
    "archive": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "executable": {".exe", ".msi", ".bat", ".cmd", ".sh", ".dll", ".apk"},
}


@dataclass(frozen=True)
class AttachmentDecision:
    allowed: bool
    category: str
    filename: str
    extension: str
    size_bytes: int
    reason: str = ""


def _signature_ok(extension: str, head: bytes) -> bool:
    if extension in {".jpg", ".jpeg"}:
        return head.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return False


def evaluate(path: Path, *, supports_vision: bool, model: str = "") -> AttachmentDecision:
    path = Path(path)
    ext = path.suffix.lower()

    def decision(allowed: bool, category: str, reason: str = "", size: int = 0) -> AttachmentDecision:
        return AttachmentDecision(allowed, category, path.name, ext, size, reason)

    if ext not in IMAGE_EXTENSIONS:
        category = next((name for name, exts in _CATEGORIES.items() if ext in exts), "unknown")
        label = "This file type" if category == "unknown" else f"{category.capitalize()} files"
        return decision(False, category, f"{label} can't be attached yet. Only images (JPG, PNG, WEBP) are supported.")

    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            head = handle.read(16)
    except OSError as exc:
        return decision(False, "image", f"Couldn't read that file: {exc}")

    if size <= 0:
        return decision(False, "image", "That image is empty.", size)
    if size > MAX_IMAGE_BYTES:
        return decision(False, "image", "Images can be at most 15 MB.", size)
    if not _signature_ok(ext, head):
        return decision(False, "image", f"That file isn't a real {ext[1:].upper()} image.", size)
    if not supports_vision:
        who = f"“{model}”" if model else "The current model"
        return decision(False, "image", f"{who} can't look at images. Pick a vision model first.", size)

    return decision(True, "image", "", size)
