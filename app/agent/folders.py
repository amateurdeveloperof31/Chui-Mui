"""The folders the agent may look at. Nothing outside them is reachable.

Paths are resolved first (``..`` and symlinks followed), so a link inside an
allowed folder can't lead out of it.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from app.agent.tools import ToolError

log = logging.getLogger("chui.agent")


def _same(path: Path) -> str:
    return os.path.normcase(str(path))


class AllowedFolders:
    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / "agent_folders.json"
        self._lock = threading.Lock()
        self._folders = self._load()

    def _load(self) -> list[str]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return [str(p) for p in data.get("folders", []) if isinstance(p, str)]
        except (OSError, ValueError, AttributeError):
            return []

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"folders": self._folders}, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def list(self) -> list[str]:
        with self._lock:
            return list(self._folders)

    def add(self, folder: str | Path) -> str:
        path = Path(folder).expanduser()
        if not path.is_dir():
            raise ToolError(f"'{folder}' is not a folder on this computer.")
        resolved = str(path.resolve())
        if Path(resolved).parent == Path(resolved):
            raise ToolError("A whole drive can't be allowed. Pick a folder on it.")
        with self._lock:
            if _same(Path(resolved)) not in {_same(Path(f)) for f in self._folders}:
                self._folders.append(resolved)
                self._save()
        return resolved

    def remove(self, folder: str) -> bool:
        with self._lock:
            keep = [f for f in self._folders if _same(Path(f)) != _same(Path(folder))]
            changed = len(keep) != len(self._folders)
            self._folders = keep
            if changed:
                self._save()
            return changed

    def resolve(self, raw: str, *, kind: str | None = None) -> Path:
        """The real path for ``raw`` if it lies inside an allowed folder, else ToolError.

        ``raw`` may be a full path, or just a name ("Games", "Book1.xlsx",
        "Games/Book1"): a name is looked for inside the allowed folders and
        used when exactly one thing matches. ``kind`` ("folder", "spreadsheet",
        "audio"...) narrows what a name can match.
        """
        roots = self.list()
        if not roots:
            raise ToolError("No folders are allowed yet. The person can add one on the Apps page.")
        text = str(raw or "").strip().strip('"').strip("'")
        if not text:
            raise ToolError("A path is required.")
        candidate = Path(text).expanduser()
        if not candidate.is_absolute():
            candidate = self._by_name(text, roots, kind)
        try:
            real = candidate.resolve()
        except (OSError, RuntimeError) as error:
            raise ToolError(f"That path can't be read: {error}") from error
        for root in roots:
            base = Path(root)
            try:
                base = base.resolve()
            except OSError:
                continue
            if _same(real) == _same(base) or _same(base) in {_same(p) for p in real.parents}:
                return real
        raise ToolError(f"{real} is outside the allowed folders ({'; '.join(roots)}). "
                        "The person can allow more folders on the Apps page.")

    def contains(self, path: Path) -> bool:
        try:
            self.resolve(str(path))
            return True
        except ToolError:
            return False

    def _by_name(self, text: str, roots: list[str], kind: str | None) -> Path:
        """A name or partial path given without a drive: find the one thing it means."""
        from app.agent import finder

        parts = [p for p in text.replace("\\", "/").split("/") if p not in ("", ".")]
        if ".." in parts:
            raise ToolError("Use a full path for that.")
        # "Games" or "Games/Book1.xlsx" where Games is an allowed folder itself.
        for root in roots:
            base = Path(root)
            if parts and finder.normalise(parts[0]) == finder.normalise(base.name):
                joined = base.joinpath(*parts[1:])
                if joined.exists():
                    return joined
        # Something already inside one of them, at any depth.
        direct = [Path(root).joinpath(*parts) for root in roots]
        direct = [p for p in direct if p.exists()]
        if len(direct) == 1:
            return direct[0]
        found = finder.find([Path(r) for r in roots], parts[-1], kind)
        if len(parts) > 1:
            tail = finder.normalise(" ".join(parts[:-1]))
            found = finder.Found([m for m in found.matches if tail in finder.normalise(str(m.path.parent))],
                                 found.level, found.searched, found.complete)
        if len(found.matches) == 1:
            return found.matches[0].path
        if not found.matches:
            raise ToolError(
                f"Nothing called '{text}' was found in the allowed folders ({'; '.join(roots)}). "
                "Tell the person and ask where it is, or use find_files with other words."
            )
        listing = "\n".join(m.line() for m in found.matches[:10])
        raise ToolError(
            f"'{text}' matches more than one thing. Ask the person which one they mean, using these names:\n{listing}"
        )
