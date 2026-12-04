"""Settings you change in the app, saved to ``<data folder>/settings.json``.

``.env`` supplies the defaults; this file overrides them. Values are
validated before they are applied or saved, a bad or hand-damaged file is
set aside instead of crashing startup, and the live ``Settings`` object is
updated in place, so the Ollama client and the conversation engine see new
values on their next call with no restart.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import ChuiError

log = logging.getLogger("chui.settings")


class SettingsError(ChuiError):
    """A setting value is not acceptable. ``field`` names the setting."""

    def __init__(self, message: str, field: str = "") -> None:
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class Spec:
    key: str                 # attribute on Settings
    kind: str                # text | url | int | float | choice
    low: float | None = None
    high: float | None = None
    choices: tuple[str, ...] = ()
    label: str = ""


SPECS: dict[str, Spec] = {s.key: s for s in (
    Spec("user_name", "text", label="Greeting name"),
    Spec("system_prompt", "text", label="Assistant instructions"),
    Spec("ollama_model", "text", label="Model"),
    Spec("ollama_base_url", "url", label="Ollama endpoint"),
    Spec("ollama_autostart", "bool", label="Start Ollama with Chui-Mui"),
    Spec("ollama_timeout", "float", 5, 7200, label="Request timeout"),
    Spec("ollama_temperature", "float", 0, 2, label="Temperature"),
    Spec("ollama_context_window", "int", 1024, 1_048_576, label="Context window"),
    Spec("memory_mode", "choice", choices=("rolling", "slots"), label="Memory mode"),
    Spec("memory_slots", "int", 2, 5, label="Memory slots"),
    Spec("budget_reserve", "float", 0.05, 0.30, label="Reply reserve"),
    Spec("budget_soft", "float", 0.50, 0.90, label="Summarise from"),
    Spec("budget_target", "float", 0.30, 0.80, label="Summarise down to"),
    Spec("budget_summary", "float", 0.05, 0.25, label="Summary size"),
    Spec("budget_seed", "float", 0.05, 0.20, label="New-chat summary size"),
    Spec("budget_pins", "float", 0.05, 0.20, label="Pinned facts size"),
    Spec("bridge_enabled", "bool", label="Mobile bridge"),
    Spec("bridge_port", "int", 1024, 65535, label="Bridge port"),
    Spec("agent_enabled", "bool", label="Agent"),
    Spec("agent_max_steps", "int", 1, 12, label="Agent steps per request"),
    Spec("agent_remember_grants", "bool", label="Allow for this chat"),
    Spec("apps_ask_all", "bool", label="Ask before every job"),
    Spec("apps_ask_open", "bool", label="Ask before opening"),
    Spec("apps_ask_print", "bool", label="Ask before printing"),
    Spec("apps_ask_office", "bool", label="Ask before creating documents"),
    Spec("apps_ask_media", "bool", label="Ask before media control"),
    Spec("apps_ask_edit", "bool", label="Ask before editing files"),
    Spec("apps_keep_backups", "bool", label="Keep backups before changing files"),
)}

LONG_TEXT = {"system_prompt": 8000}


def _clean(spec: Spec, value):
    name = spec.label or spec.key
    try:
        if spec.kind in ("text", "url"):
            text = str(value if value is not None else "").strip()
            if len(text) > LONG_TEXT.get(spec.key, 500):
                raise SettingsError(f"{name} is too long.", spec.key)
            if spec.kind == "url" and not text.lower().startswith(("http://", "https://")):
                raise SettingsError(f"{name} must start with http:// or https://", spec.key)
            if spec.key == "user_name" and not text:
                raise SettingsError("Greeting name can't be empty.", spec.key)
            return text.rstrip("/") if spec.kind == "url" else text
        if spec.kind == "bool":
            if isinstance(value, bool):
                return value
            text = str(value).strip().lower()
            if text in {"1", "true", "yes", "on"}:
                return True
            if text in {"0", "false", "no", "off"}:
                return False
            raise SettingsError(f"{name} must be on or off.", spec.key)
        if spec.kind == "choice":
            text = str(value).strip().lower()
            if text not in spec.choices:
                raise SettingsError(f"{name} must be one of: {', '.join(spec.choices)}.", spec.key)
            return text
        number = int(float(value)) if spec.kind == "int" else float(value)
    except SettingsError:
        raise
    except (TypeError, ValueError):
        raise SettingsError(f"{name} must be a number.", spec.key) from None
    if number != number or (spec.low is not None and number < spec.low) or (spec.high is not None and number > spec.high):
        lo, hi = spec.low, spec.high
        raise SettingsError(f"{name} must be between {lo:g} and {hi:g}.", spec.key)
    return number


class SettingsStore:
    def __init__(self, config, path: Path | None = None) -> None:
        self._config = config
        self.path = Path(path) if path else Path(config.data_dir) / "settings.json"
        self._defaults = {key: getattr(config, key) for key in SPECS}   # what .env gave us
        self._saved: dict = {}

    # ------------------------------------------------------------ load / apply

    def load(self) -> None:
        """Read the file and apply it. Bad files and bad values never stop the app."""
        self._saved = {}
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("not an object")
        except (OSError, ValueError) as error:
            self._set_aside(error)
            return

        for key, value in raw.items():
            spec = SPECS.get(key)
            if spec is None:
                continue
            try:
                self._saved[key] = _clean(spec, value)
            except SettingsError as error:
                log.warning("Ignoring saved setting %s: %s", key, error)
        self._apply(self._saved)
        self._check_relations(restore=True)

    def _set_aside(self, error) -> None:
        log.warning("settings.json is unreadable (%s); using defaults", error)
        try:
            os.replace(self.path, self.path.with_suffix(".broken.json"))
        except OSError:
            pass

    def _apply(self, values: dict) -> None:
        for key, value in values.items():
            setattr(self._config, key, value)

    # ------------------------------------------------------------ read

    def values(self) -> dict:
        return {key: getattr(self._config, key) for key in SPECS}

    def defaults(self) -> dict:
        return dict(self._defaults)

    # ------------------------------------------------------------ write

    def update(self, changes: dict) -> dict:
        """Validate everything first; apply and save only if all of it is fine."""
        cleaned = {}
        for key, value in changes.items():
            if key not in SPECS:
                raise SettingsError(f"Unknown setting: {key}", key)
            cleaned[key] = _clean(SPECS[key], value)

        previous = {key: getattr(self._config, key) for key in cleaned}
        self._apply(cleaned)
        try:
            self._check_relations()
            self._write({**self._saved, **cleaned})
        except Exception:
            self._apply(previous)
            raise
        self._saved.update(cleaned)
        return self.values()

    def reset(self, keys: list[str] | None = None) -> dict:
        """Back to the .env defaults (all settings, or just ``keys``)."""
        keys = list(keys) if keys else list(SPECS)
        remaining = {k: v for k, v in self._saved.items() if k not in keys}
        self._apply({k: self._defaults[k] for k in keys})
        self._write(remaining)
        self._saved = remaining
        return self.values()

    def _check_relations(self, restore: bool = False) -> None:
        c = self._config
        problem = None
        if c.budget_target >= c.budget_soft - 0.05:
            problem = SettingsError("“Summarise down to” must be at least 5 points below “Summarise from”.", "budget_target")
        elif c.budget_soft + c.budget_reserve > 0.97:
            problem = SettingsError("“Summarise from” plus the reply reserve must leave some room.", "budget_soft")
        if problem is None:
            return
        if restore:
            log.warning("Saved budget settings conflict (%s); using defaults for them", problem)
            self._apply({k: self._defaults[k] for k in SPECS if k.startswith("budget_")})
            return
        raise problem

    def _write(self, data: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as error:
            raise SettingsError(f"Could not save settings: {error}") from error
