from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ui.components.icons import IconLabel
from ui.styles import tokens


class SectionHeader(QWidget):
    """Icon + title row used above cards and sections."""

    def __init__(
        self,
        icon: str,
        title: str,
        *,
        level: str = "section",
        icon_color: str = tokens.PRIMARY,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10 if level == "section" else 8)

        size = 20 if level == "section" else 16
        self.icon = IconLabel(icon, size, icon_color, stroke=1.9)

        self.title = QLabel(title)
        self.title.setObjectName("section_heading" if level == "section" else "panel_title")

        layout.addWidget(self.icon)
        layout.addWidget(self.title)
        layout.addStretch(1)
