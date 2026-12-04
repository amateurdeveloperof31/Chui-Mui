from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget


SURFACE = "#EEF3F9"
LIGHT = QColor(255, 255, 255, 185)
DARK = QColor(175, 188, 205, 82)


def apply_neumorphic_shadow(
    widget: QWidget,
    *,
    pressed: bool = False,
    blur: int = 18,
    distance: int = 6,
) -> None:
    """
    Apply the soft depth treatment used by Chui-Mui.

    Qt stylesheets do not provide a CSS box-shadow equivalent, so the
    reusable surface treatment is implemented with QGraphicsDropShadowEffect.
    The stylesheet supplies the pale surface and highlight border, while
    this function supplies the ambient depth.
    """
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)

    if pressed:
        effect.setOffset(1, 2)
        effect.setColor(QColor(165, 178, 197, 62))
    else:
        effect.setOffset(0, distance)
        effect.setColor(DARK)

    widget.setGraphicsEffect(effect)
