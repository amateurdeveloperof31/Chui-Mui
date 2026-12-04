"""Form controls for Settings, in the app's own style.

Select fields open Chui-Mui's themed menu (never a native combo popup, which
takes the operating system's colours). The "Saved" badge fades with a
single short property animation; nothing here animates continuously.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QEvent, QObject, QPropertyAnimation, QTimer, Signal, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from ui.components.menu import ChuiMenu
from ui.components.surfaces import NeuButton, NeuSurface
from ui.shell.motion import animations_enabled
from ui.styles import tokens

FIELD_RADIUS = 16


class TextField(NeuSurface):
    changed = Signal()

    def __init__(self, placeholder: str = "", *, width: int | None = None) -> None:
        super().__init__(variant="inset", radius=FIELD_RADIUS)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 2, 10, 2)
        self.edit = QLineEdit()
        self.edit.setObjectName("dialog_input")
        self.edit.setPlaceholderText(placeholder)
        self.edit.textChanged.connect(lambda _t: self.changed.emit())
        layout.addWidget(self.edit)
        if width:
            self.setFixedWidth(width)

    def text(self) -> str:
        return self.edit.text()

    def set_text(self, text: str) -> None:
        self.edit.blockSignals(True)
        self.edit.setText(str(text))
        self.edit.blockSignals(False)


class TextArea(NeuSurface):
    changed = Signal()

    def __init__(self, placeholder: str = "", height: int = 110) -> None:
        super().__init__(variant="inset", radius=FIELD_RADIUS)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 8)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.edit.setStyleSheet(
            f"QPlainTextEdit {{ background: transparent; color: {tokens.TEXT}; border: none;"
            f" font-size: {tokens.FONT_SIZE_BODY}px; selection-background-color: #B9CEF2; }}"
        )
        self.edit.textChanged.connect(self.changed)
        layout.addWidget(self.edit)
        self.setFixedHeight(height)

    def text(self) -> str:
        return self.edit.toPlainText()

    def set_text(self, text: str) -> None:
        self.edit.blockSignals(True)
        self.edit.setPlainText(str(text))
        self.edit.blockSignals(False)


class SelectField(NeuButton):
    """A pill showing the current choice; clicking opens a themed menu."""

    changed = Signal()

    def __init__(self, options: list[tuple[str, str]] | None = None) -> None:
        super().__init__("", variant="pill")
        self._options: list[tuple[str, str]] = []
        self._value = ""
        self.setMinimumWidth(180)
        self.clicked.connect(self.open_menu)
        self.set_options(options or [])

    def set_options(self, options: list[tuple[str, str]]) -> None:
        self._options = list(options)
        self._refresh_text()

    def options(self) -> list[tuple[str, str]]:
        return list(self._options)

    def value(self) -> str:
        return self._value

    def set_value(self, key: str) -> None:
        self._value = str(key)
        self._refresh_text()

    def _refresh_text(self) -> None:
        label = next((text for k, text in self._options if k == self._value), self._value or "Choose…")
        self.setText(f"{label}  ▾")

    def open_menu(self) -> None:
        menu = ChuiMenu(self)
        for key, text in self._options:
            menu.add_item(text, key=key, checked=(key == self._value))
        if not self._options:
            menu.add_item("Nothing to choose from", key=None, enabled=False)
        chosen = self.exec_menu(menu)
        menu.deleteLater()
        if chosen is not None and chosen != self._value:
            self._value = str(chosen)
            self._refresh_text()
            self.changed.emit()

    def exec_menu(self, menu: ChuiMenu):
        """The popup (a seam for tests)."""
        return menu.exec(self.mapToGlobal(self.rect().bottomLeft()))


class SavedBadge(QWidget):
    """'Saved' that fades in and out once. The only animated value is its alpha."""

    def __init__(self, text: str = "Saved ✓") -> None:
        super().__init__()
        self._text = text
        self._alpha = 0.0
        self.setFixedSize(80, 24)
        self._fade = QPropertyAnimation(self, b"alpha", self)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(lambda: self._to(0.0, 260))

    def _get_alpha(self) -> float:
        return self._alpha

    def _set_alpha(self, value: float) -> None:
        self._alpha = float(value)
        self.update()

    alpha = Property(float, _get_alpha, _set_alpha)

    def flash(self) -> None:
        self._to(1.0, 160)
        self._hold.start(1600)

    def _to(self, target: float, ms: int) -> None:
        self._fade.stop()
        if not animations_enabled() or not self.isVisible():
            self._set_alpha(target)
            return
        self._fade.setDuration(ms)
        self._fade.setStartValue(self._alpha)
        self._fade.setEndValue(target)
        self._fade.start()

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._alpha <= 0.01:
            return
        painter = QPainter(self)
        color = QColor(tokens.SUCCESS)
        color.setAlphaF(self._alpha)
        painter.setPen(color)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)
        painter.end()


class _LabelFollower(QObject):
    """Keeps a row label the height of its control's first line."""

    def __init__(self, label: QLabel, control: QWidget) -> None:
        super().__init__(label)
        self._label = label
        self._control = control
        control.installEventFilter(self)
        self._sync()

    def _one_line(self) -> int:
        return max(40, self._label.fontMetrics().height() + 26)

    def _sync(self) -> None:
        height = self._control.height() or self._control.sizeHint().height()
        height = min(height, self._one_line()) if height > self._one_line() + 8 else height
        self._label.setFixedHeight(max(24, height))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self._sync()
        return False


def form_row(label: str, control: QWidget, hint: str = "") -> QWidget:
    """A label on the left (fixed column), the control and an optional hint beside it."""
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(18)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    name = QLabel(label)
    name.setObjectName("settings_label")
    name.setFixedWidth(150)
    name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(name, 0, Qt.AlignmentFlag.AlignTop)
    # The label is as tall as the control's first line, so its text sits level
    # with the control's middle. A tall box (Instructions) keeps it at the top.
    _LabelFollower(name, control)

    narrow = control.minimumWidth() == control.maximumWidth() > 0 or isinstance(control, (SelectField, NeuButton))
    hint_label = None
    if hint:
        hint_label = QLabel(hint)
        hint_label.setObjectName("settings_hint")
        hint_label.setWordWrap(True)

    if narrow:
        # Short controls keep their hint beside them, where it has room to read.
        right = QHBoxLayout()
        right.setSpacing(14)
        right.addWidget(control, 0, Qt.AlignmentFlag.AlignTop)
        if hint_label is not None:
            right.addWidget(hint_label, 1, Qt.AlignmentFlag.AlignVCenter)
        else:
            right.addStretch(1)
    else:
        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(control)
        if hint_label is not None:
            right.addWidget(hint_label)
    layout.addLayout(right, 1)
    return row
