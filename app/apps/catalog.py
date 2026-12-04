"""The apps Chui-Mui may open. Anything not listed is refused."""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from app.agent.tools import ToolError
from app.apps import policy

log = logging.getLogger("chui.apps")

MAX_APPS = 100


@dataclass(frozen=True)
class AllowedApp:
    name: str
    target: str


class AllowedApps:
    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / "apps_allowed.json"
        self._lock = threading.Lock()
        self._apps = self._load()

    def _load(self) -> list[AllowedApp]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            apps = [
                AllowedApp(str(a["name"]), str(a["target"]))
                for a in data.get("apps", [])
                if isinstance(a, dict) and a.get("name") and a.get("target")
            ]
        except (OSError, ValueError, AttributeError, KeyError):
            return []
        # Rules can change between versions: drop anything that is no longer allowed.
        kept = []
        for app in apps:
            try:
                policy.check_program(app.name, app.target)
                kept.append(app)
            except ToolError:
                log.warning("Dropped %s from the allowed apps", app.name)
        return kept

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        payload = {"apps": [{"name": a.name, "target": a.target} for a in self._apps]}
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def list(self) -> list[AllowedApp]:
        with self._lock:
            return list(self._apps)

    def names(self) -> list[str]:
        return [a.name for a in self.list()]

    def add(self, name: str, target: str) -> AllowedApp:
        name = (name or "").strip()
        target = str(Path(target).expanduser())
        policy.check_program(name, target)
        if not Path(target).is_file():
            raise ToolError(f"'{target}' isn't a file on this computer.")
        with self._lock:
            if any(a.name.casefold() == name.casefold() for a in self._apps):
                raise ToolError(f"There is already an app called '{name}'.")
            if len(self._apps) >= MAX_APPS:
                raise ToolError(f"The list is full ({MAX_APPS} apps). Remove one first.")
            app = AllowedApp(name, target)
            self._apps.append(app)
            self._save()
            return app

    def remove(self, name: str) -> bool:
        with self._lock:
            keep = [a for a in self._apps if a.name.casefold() != (name or "").strip().casefold()]
            changed = len(keep) != len(self._apps)
            self._apps = keep
            if changed:
                self._save()
            return changed

    def find(self, name: str) -> AllowedApp | None:
        """Exact name first, then a single app whose name contains what was asked."""
        wanted = (name or "").strip().casefold()
        if not wanted:
            return None
        apps = self.list()
        for app in apps:
            if app.name.casefold() == wanted:
                return app
        partial = [a for a in apps if wanted in a.name.casefold()]
        return partial[0] if len(partial) == 1 else None
