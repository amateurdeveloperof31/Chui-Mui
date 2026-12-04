"""Shared motion settings.

Animations can be switched off (CHUI_ANIMATIONS=0) so layout tests sample
settled states instead of mid-glide frames. Everything that animates asks
here, and falls back to an instant change.
"""

from __future__ import annotations

import os

PILL_MS = 200
MODE_MS = 300  # sidebar collapse / expand, whole sequence


def animations_enabled() -> bool:
    return os.environ.get("CHUI_ANIMATIONS", "1") != "0"
