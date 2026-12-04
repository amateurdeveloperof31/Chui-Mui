from PySide6.QtWidgets import QLabel, QProgressBar, QSizePolicy, QVBoxLayout

from ui.components.surfaces import NeuSurface
from ui.styles import tokens


class StatCard(NeuSurface):
    def __init__(
        self,
        title: str,
        value: str,
        percentage: int,
    ) -> None:
        super().__init__(radius=tokens.RADIUS_CARD, depth=tokens.DEPTH_MID)

        self.setObjectName("stat_card")
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(7)

        title_label = QLabel(title)
        title_label.setObjectName("stat_title")

        self.value_label = QLabel(value)
        self.value_label.setObjectName("stat_value")

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(int(percentage))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)

        layout.addWidget(title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.progress)
