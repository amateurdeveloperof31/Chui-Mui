from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QRadialGradient
from PySide6.QtWidgets import QWidget


class AssistantOrb(QWidget):
    def __init__(self) -> None:
        super().__init__()

        self.setMinimumSize(300, 300)
        self.setMaximumSize(380, 380)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        center = self.rect().center()

        radius = min(self.width(), self.height()) // 2 - 8

        # Outer glow
        gradient = QRadialGradient(center, radius)

        gradient.setColorAt(0.0, Qt.GlobalColor.white)
        gradient.setColorAt(0.45, Qt.GlobalColor.white)
        gradient.setColorAt(0.70, Qt.GlobalColor.transparent)
        gradient.setColorAt(1.0, Qt.GlobalColor.transparent)

        painter.setBrush(gradient)
        painter.setPen(Qt.PenStyle.NoPen)

        painter.drawEllipse(
            center,
            radius,
            radius,
        )

        # Inner ring
        painter.setBrush(Qt.GlobalColor.transparent)

        painter.setPen(
            Qt.GlobalColor.white
        )

        painter.drawEllipse(
            center,
            radius - 22,
            radius - 22,
        )

        # Core
        core_radius = int(radius * 0.38)

        core_gradient = QRadialGradient(
            center,
            core_radius,
        )

        core_gradient.setColorAt(
            0.0,
            Qt.GlobalColor.white,
        )

        core_gradient.setColorAt(
            0.35,
            Qt.GlobalColor.white,
        )

        core_gradient.setColorAt(
            0.65,
            Qt.GlobalColor.transparent,
        )

        painter.setBrush(core_gradient)
        painter.setPen(Qt.PenStyle.NoPen)

        painter.drawEllipse(
            center,
            core_radius,
            core_radius,
        )

        # Eyes
        painter.setPen(
            Qt.GlobalColor.white
        )

        painter.drawArc(
            center.x() - 55,
            center.y() - 12,
            32,
            22,
            20 * 16,
            140 * 16,
        )

        painter.drawArc(
            center.x() + 23,
            center.y() - 12,
            32,
            22,
            20 * 16,
            140 * 16,
        )

        painter.end()
