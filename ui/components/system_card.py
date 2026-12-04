from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QGridLayout, QLabel, QProgressBar, QSizePolicy, QVBoxLayout

from ui.components.icons import IconLabel
from ui.components.section_header import SectionHeader
from ui.components.surfaces import NeuSurface
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens

try:
    import psutil
except ImportError:  # pragma: no cover - surfaced in the card instead
    psutil = None

REFRESH_MS = 2000


def system_drive() -> str:
    if sys.platform == "win32":
        return os.environ.get("SystemDrive", "C:") + "\\"
    return "/"


class SystemStatusCard(NeuSurface):
    """Live CPU / RAM / disk usage in one compact card.

    Samples only while visible (``start``/``stop``), using psutil's
    non-blocking CPU counter, so it costs nothing when Home is hidden.
    """

    def __init__(self) -> None:
        super().__init__(radius=tokens.RADIUS_CARD, depth=tokens.DEPTH_MID)
        self.setObjectName("system_card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(12)

        layout.addWidget(SectionHeader("pulse", "System Status", level="panel"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(2, 1)

        self._rows: dict[str, tuple[QLabel, QProgressBar]] = {}

        for row, (key, icon, label) in enumerate(
            (("cpu", "cpu", "CPU"), ("ram", "memory", "RAM"), ("disk", "disk", "Disk"))
        ):
            name = QLabel(label)
            name.setObjectName("system_label")
            name.setFixedWidth(38)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setFixedHeight(7)

            value = QLabel("—")
            value.setObjectName("system_value")
            value.setFixedWidth(44)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            grid.addWidget(IconLabel(icon, 18, tokens.PRIMARY), row, 0)
            grid.addWidget(name, row, 1)
            grid.addWidget(bar, row, 2)
            grid.addWidget(value, row, 3)
            self._rows[key] = (value, bar)

        layout.addLayout(grid)

        self._note = WrapLabel("")
        self._note.setObjectName("system_note")
        self._note.hide()
        layout.addWidget(self._note)

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)

        if psutil is not None:
            psutil.cpu_percent(interval=None)  # prime the non-blocking counter
        else:
            self._note.setText("Install psutil to see live system usage.")
            self._note.show()

    def start(self) -> None:
        if psutil is None:
            return
        self.refresh()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def is_running(self) -> bool:
        return self._timer.isActive()

    def refresh(self) -> None:
        if psutil is None:
            return

        values = {
            "cpu": psutil.cpu_percent(interval=None),
            "ram": psutil.virtual_memory().percent,
        }

        try:
            values["disk"] = psutil.disk_usage(system_drive()).percent
        except OSError:
            values["disk"] = None

        for key, percent in values.items():
            label, bar = self._rows[key]

            if percent is None:
                label.setText("—")
                bar.setValue(0)
                continue

            label.setText(f"{percent:.0f}%")
            bar.setValue(int(round(percent)))
            bar.setProperty("level", "high" if percent >= 90 else "normal")
            bar.style().unpolish(bar)
            bar.style().polish(bar)
