"""Small safety helpers shared by the tools that create files."""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from app.agent.tools import ToolError

MAX_BACKUPS = 60
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def clean_name(name: str) -> str:
    cleaned = _BAD_NAME.sub("_", name).strip().strip(".")
    if not cleaned:
        raise ToolError("That file name isn't usable.")
    return cleaned[:120]


def unique_path(path: Path) -> Path:
    """'invoice.xlsx' -> 'invoice (2).xlsx' when it already exists. Nothing is ever replaced by accident."""
    if not path.exists():
        return path
    for n in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise ToolError("Too many files with that name.")


def backup_file(path: Path, backup_dir: Path) -> Path | None:
    """Copy a file aside before it is replaced. Keeps the newest MAX_BACKUPS."""
    if not path.is_file():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = unique_path(backup_dir / f"{stamp} {path.name}")
    shutil.copy2(path, target)
    old = sorted(backup_dir.iterdir(), key=lambda p: p.stat().st_mtime)
    for extra in old[:-MAX_BACKUPS]:
        try:
            extra.unlink()
        except OSError:
            pass
    return target
