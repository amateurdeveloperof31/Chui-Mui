"""Chui-Mui's own dialogs: confirm, ask for text, notice.

Native QMessageBox/QInputDialog take their background from the operating
system (dark under Windows dark mode) but their text colour from the app
stylesheet, which made them unreadable. These dialogs paint their own
light surface, so they always match the app.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ui.components.icons import IconLabel
from ui.components.surfaces import NeuButton, NeuSurface
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens
from ui.theme import APP_STYLE

DIALOG_WIDTH = 420


class ChuiDialog(QDialog):
    """Frameless themed dialog. Enter accepts, Esc rejects."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        title: str,
        message: str = "",
        detail: str = "",
        icon: str = "info",
        accept_text: str = "OK",
        reject_text: str | None = "Cancel",
        destructive: bool = False,
        input_value: str | None = None,
        input_label: str = "",
        extra: list[tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.chosen = ""
        self.setWindowTitle(title)
        flags = Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        if parent is None:
            # No app window to sit over (startup error): keep it in front
            # so it can't hide behind other windows and look like a hang.
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setStyleSheet(APP_STYLE)
        self.setObjectName("chui_dialog")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        panel = NeuSurface(radius=tokens.RADIUS_PANEL, depth=tokens.DEPTH_MID)
        panel.setObjectName("dialog_panel")
        panel.setFixedWidth(DIALOG_WIDTH + 40)
        outer.addWidget(panel)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        badge_color = tokens.DANGER if destructive else tokens.PRIMARY
        header.addWidget(IconLabel(icon, 20, badge_color, badge=tokens.SURFACE_SOFT, badge_size=40))

        title_label = QLabel(title)
        title_label.setObjectName("dialog_title")
        header.addWidget(title_label, 1)
        layout.addLayout(header)

        self.message_label = WrapLabel(message)
        self.message_label.setObjectName("dialog_message")
        self.message_label.setVisible(bool(message))
        layout.addWidget(self.message_label)

        self.detail_label = WrapLabel(detail)
        self.detail_label.setObjectName("dialog_detail")
        self.detail_label.setVisible(bool(detail))
        layout.addWidget(self.detail_label)

        self.input: QLineEdit | None = None
        if input_value is not None:
            if input_label:
                label = QLabel(input_label)
                label.setObjectName("dialog_detail")
                layout.addWidget(label)

            field = NeuSurface(variant="inset", radius=16)
            field_layout = QHBoxLayout(field)
            field_layout.setContentsMargins(14, 2, 10, 2)
            self.input = QLineEdit(input_value)
            self.input.setObjectName("dialog_input")
            self.input.selectAll()
            self.input.returnPressed.connect(self.accept)
            field_layout.addWidget(self.input)
            layout.addWidget(field)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)

        for key, label in extra or []:
            pill = NeuButton(label, variant="pill")
            pill.setObjectName(f"dialog_extra_{key}")
            pill.clicked.connect(lambda _=False, k=key: self._pick(k))
            buttons.addWidget(pill)

        self.reject_button: NeuButton | None = None
        if reject_text:
            self.reject_button = NeuButton(reject_text, variant="pill")
            self.reject_button.setObjectName("dialog_reject")
            self.reject_button.clicked.connect(self.reject)
            buttons.addWidget(self.reject_button)

        self.accept_button = NeuButton(accept_text, variant="primary")
        self.accept_button.setObjectName("dialog_danger" if destructive else "dialog_accept")
        self.accept_button.setMinimumWidth(96)
        self.accept_button.clicked.connect(self.accept)
        if destructive:
            self.accept_button.set_danger(True)
        buttons.addWidget(self.accept_button)
        layout.addLayout(buttons)

        # Destructive actions default to the safe choice.
        if destructive and self.reject_button is not None:
            self.reject_button.setFocus()
        elif self.input is not None:
            self.input.setFocus()
        else:
            self.accept_button.setFocus()

    def _pick(self, key: str) -> None:
        self.chosen = key
        self.done(QDialog.DialogCode.Accepted)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            focused = self.focusWidget()
            if focused is self.reject_button:
                self.reject()
            else:
                self.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._place()

    def _place(self) -> None:
        """Centre on the app window, but always fully on a screen: the
        dialog is frameless, so one opened off-screen couldn't be dragged back."""
        parent = self.parentWidget()
        screen = None
        if parent is not None:
            window = parent.window()
            center = window.mapToGlobal(window.rect().center())
            screen = QGuiApplication.screenAt(center) or window.screen()
        else:
            screen = QGuiApplication.primaryScreen()
            center = screen.availableGeometry().center() if screen else None

        if center is None:
            return

        x = center.x() - self.width() // 2
        y = center.y() - self.height() // 2
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() + 1 - self.width()))
            y = max(area.top(), min(y, area.bottom() + 1 - self.height()))
        self.move(x, y)


def confirm(
    parent: QWidget | None,
    title: str,
    message: str,
    detail: str = "",
    *,
    accept_text: str = "OK",
    destructive: bool = False,
) -> bool:
    dialog = ChuiDialog(
        parent,
        title=title,
        message=message,
        detail=detail,
        icon="trash" if destructive else "info",
        accept_text=accept_text,
        destructive=destructive,
    )
    result = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return result


def choose(
    parent: QWidget | None,
    title: str,
    message: str,
    detail: str,
    choices: list[tuple[str, str]],
) -> str:
    """Several actions plus Cancel. Returns the chosen key, or "" for Cancel."""
    first_key, first_label = choices[0]
    dialog = ChuiDialog(
        parent,
        title=title,
        message=message,
        detail=detail,
        icon="info",
        accept_text=first_label,
        extra=choices[1:],
    )
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    key = (dialog.chosen or first_key) if accepted else ""
    dialog.deleteLater()
    return key


def ask_text(
    parent: QWidget | None,
    title: str,
    label: str,
    value: str = "",
    *,
    accept_text: str = "Save",
) -> tuple[str, bool]:
    dialog = ChuiDialog(
        parent,
        title=title,
        icon="edit",
        accept_text=accept_text,
        input_value=value,
        input_label=label,
    )
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    text = dialog.input.text() if dialog.input is not None else ""
    dialog.deleteLater()
    return text, accepted


def notice(parent: QWidget | None, title: str, message: str) -> None:
    dialog = ChuiDialog(parent, title=title, message=message, icon="info", reject_text=None)
    dialog.exec()
    dialog.deleteLater()
