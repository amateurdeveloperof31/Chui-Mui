"""Logging for the whole app.

One rotating file in the data folder (``data/logs/chui_mui.log``), plus
warnings on stderr when there is a console. Modules use
``logging.getLogger("chui.<area>")``; nothing in the core uses print().
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from app.core.config import Settings

LOG_FILE = "chui_mui.log"
MAX_BYTES = 1_000_000
BACKUPS = 3
_MARK = "_chui_handler"


def configure_logging(config: Settings) -> logging.Logger:
    """Set up the ``chui`` logger. Safe to call again (it replaces its own handlers)."""
    root = logging.getLogger("chui")
    level = getattr(logging, str(config.log_level).upper(), logging.INFO)
    root.setLevel(level)
    root.propagate = False

    for handler in list(root.handlers):
        if getattr(handler, _MARK, False):
            root.removeHandler(handler)
            handler.close()

    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    handlers: list[logging.Handler] = []

    try:
        config.logs_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                config.logs_dir / LOG_FILE,
                maxBytes=MAX_BYTES,
                backupCount=BACKUPS,
                encoding="utf-8",
            )
        )
    except OSError:
        pass  # a read-only data folder must not stop the app from starting

    if sys.stderr is not None:  # pythonw.exe has no console
        console = logging.StreamHandler(sys.stderr)
        console.setLevel(logging.WARNING)
        handlers.append(console)

    for handler in handlers:
        handler.setFormatter(formatter)
        setattr(handler, _MARK, True)
        root.addHandler(handler)

    return root
