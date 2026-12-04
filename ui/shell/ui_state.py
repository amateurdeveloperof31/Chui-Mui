from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings


class UiState:
    """Small persisted UI preferences (which sidebar sections are open).

    Stored as an .ini file in the data folder, next to the database, so it
    travels with the data and tests can use a throwaway folder.
    """

    def __init__(self, data_dir: Path) -> None:
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        self._settings = QSettings(str(Path(data_dir) / "ui_state.ini"), QSettings.Format.IniFormat)

    def flag(self, key: str, default: bool = False) -> bool:
        value = self._settings.value(key, default)

        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes"}

        return bool(value)

    def set_flag(self, key: str, value: bool) -> None:
        self._settings.setValue(key, bool(value))
        self._settings.sync()
