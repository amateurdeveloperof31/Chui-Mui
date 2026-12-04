"""Finding files by what the person called them.

The person says "the song that starts with I want to stay" or "Book1"; this
walks the allowed folders (subfolders too) and returns real matches only.
Matching goes from strict to loose and stops at the first level that finds
anything, so a loose match never hides a better one:

    exact name  >  name starts with it  >  every word starts a word  >  name contains it

Nothing that shares no words with what was asked is ever returned: no
lookalikes. The model decides among what comes back; when there is more than
one, it asks the person.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

MAX_DEPTH = 8
MAX_SEEN = 40_000
TIME_BUDGET = 4.0          # seconds
MAX_RESULTS = 25

# Everyday words -> file types. "the excel file", "a song", "my word doc".
KINDS: dict[str, set[str]] = {
    "audio": {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma", ".opus"},
    "video": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v"},
    "spreadsheet": {".xlsx", ".xlsm", ".xls", ".csv", ".ods", ".xltx"},
    "document": {".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".dotx"},
    "pdf": {".pdf"},
    "image": {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic"},
    "presentation": {".pptx", ".ppt", ".odp"},
}
KIND_WORDS = {
    "audio": "audio", "song": "audio", "songs": "audio", "music": "audio", "track": "audio", "mp3": "audio",
    "video": "video", "movie": "video", "film": "video", "clip": "video",
    "spreadsheet": "spreadsheet", "excel": "spreadsheet", "sheet": "spreadsheet", "workbook": "spreadsheet", "xlsx": "spreadsheet",
    "document": "document", "word": "document", "doc": "document", "docx": "document", "text": "document", "letter": "document",
    "pdf": "pdf",
    "image": "image", "picture": "image", "photo": "image", "pic": "image", "screenshot": "image",
    "presentation": "presentation", "powerpoint": "presentation", "slides": "presentation", "ppt": "presentation",
    "folder": "folder", "directory": "folder",
}
LEVELS = ("exact name", "starts with", "every word", "contains")
_WORD = re.compile(r"[^\w]+", re.UNICODE)


def normalise(text: str) -> str:
    """'I Want To Stay… (Live)' -> 'i want to stay live'."""
    return " ".join(_WORD.sub(" ", text.casefold()).replace("_", " ").split())


def kind_of(word: str | None) -> str | None:
    if not word:
        return None
    key = normalise(word).replace(" ", "")
    if key in KINDS or key == "folder":
        return key
    return KIND_WORDS.get(key)


@dataclass(frozen=True)
class Match:
    path: Path
    level: int              # index into LEVELS
    is_dir: bool
    size: int
    modified: float

    def line(self) -> str:
        if self.is_dir:
            return f"[folder] {self.path}"
        return f"{self.path}  ({_size(self.size)}, changed {time.strftime('%d %b %Y', time.localtime(self.modified))})"


@dataclass(frozen=True)
class Found:
    matches: list[Match]
    level: str | None       # which matching level produced them
    searched: int
    complete: bool           # False when the walk stopped early (too big / too slow)


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} bytes"


def _level(query: str, words: list[str], name: str) -> int | None:
    stem = normalise(Path(name).stem) if "." in name else normalise(name)
    full = normalise(name)
    if not stem:
        return None
    if query in (stem, full):
        return 0
    if stem.startswith(query) or full.startswith(query):
        return 1
    name_words = stem.split()
    if words and all(any(nw.startswith(w) for nw in name_words) for w in words):
        return 2
    if query in stem:
        return 3
    return None


def find(roots: list[Path], query: str, kind: str | None = None, *, max_depth: int = MAX_DEPTH) -> Found:
    q = normalise(query)
    if not q:
        return Found([], None, 0, True)
    words = q.split()
    wanted = kind_of(kind) if kind else None
    suffixes = KINDS.get(wanted or "", None)

    best: dict[int, list[Match]] = {}
    seen = 0
    complete = True
    started = time.monotonic()

    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        stack = [(root, 0)]
        while stack:
            folder, depth = stack.pop()
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in entries:
                seen += 1
                if seen > MAX_SEEN or time.monotonic() - started > TIME_BUDGET:
                    complete = False
                    break
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir and depth < max_depth and not entry.name.startswith("$"):
                    stack.append((Path(entry.path), depth + 1))
                if wanted == "folder" and not is_dir:
                    continue
                if suffixes is not None and (is_dir or Path(entry.name).suffix.lower() not in suffixes):
                    continue
                level = _level(q, words, entry.name)
                if level is None:
                    continue
                # Once a stricter level has matches, looser ones are no longer needed.
                if best and level > min(best):
                    continue
                try:
                    stat = entry.stat()
                    size, modified = (0 if is_dir else stat.st_size), stat.st_mtime
                except OSError:
                    size, modified = 0, 0.0
                best.setdefault(level, []).append(Match(Path(entry.path), level, is_dir, size, modified))
            if not complete:
                break
        if not complete:
            break

    if not best:
        return Found([], None, seen, complete)
    top = min(best)
    matches = sorted(best[top], key=lambda m: (m.is_dir, len(m.path.name), str(m.path).casefold()))
    return Found(matches[:MAX_RESULTS], LEVELS[top], seen, complete)
