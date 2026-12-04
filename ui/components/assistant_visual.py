from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.styles import tokens

ASSET_PATH = Path(__file__).resolve().parents[1] / "assets" / "chui_mui.png"
VISUAL_SIZE = 290
ART_SIZE = 270


class AssistantVisual(QWidget):
    """Chui-Mui's portrait with a soft painted halo.

    The halo is painted (no QGraphicsDropShadowEffect). If the artwork is
    missing, a quiet placeholder orb with the name is shown instead.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

        self.setObjectName("assistant_visual")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(VISUAL_SIZE, VISUAL_SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self._source = QPixmap(str(ASSET_PATH)) if ASSET_PATH.exists() else QPixmap()
        self._pixmap = None
        self._side = 0
        self.set_side(VISUAL_SIZE)

    def set_side(self, side: int) -> None:
        """Resize the portrait (the hero shrinks it on short windows)."""
        side = max(60, int(side))
        if side == self._side:
            return

        self._side = side
        self.setFixedSize(side, side)
        art = int(side * ART_SIZE / VISUAL_SIZE)
        self._pixmap = (
            self._source.scaled(
                art,
                art,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            if not self._source.isNull()
            else None
        )
        self.update()

    def has_artwork(self) -> bool:
        return self._pixmap is not None

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        area = QRectF(self.rect())
        centre = QPointF(area.center().x(), area.center().y() + 10)

        halo = QRadialGradient(centre, area.width() * 0.48)
        halo.setColorAt(0.0, QColor(110, 145, 245, 60))
        halo.setColorAt(0.55, QColor(110, 145, 245, 26))
        halo.setColorAt(1.0, QColor(110, 145, 245, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(centre, area.width() * 0.48, area.width() * 0.48)

        if self._pixmap is not None:
            x = (self.width() - self._pixmap.width()) / 2.0
            y = self.height() - self._pixmap.height()
            painter.drawPixmap(QPointF(x, y), self._pixmap)
        else:
            orb_side = self._side * 0.59
            orb = QRectF(0, 0, orb_side, orb_side)
            orb.moveCenter(centre)
            painter.setBrush(QColor(tokens.SURFACE_INSET))
            painter.drawEllipse(orb)
            painter.setPen(QColor(tokens.TEXT_MUTED))
            font = painter.font()
            font.setPointSizeF(12)
            font.setLetterSpacing(font.SpacingType.AbsoluteSpacing, 2.0)
            painter.setFont(font)
            painter.drawText(orb, int(Qt.AlignmentFlag.AlignCenter), "CHUI-MUI")

        painter.end()
