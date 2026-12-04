from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ui.components.context_ui import ChatDivider, ContextBanner
from ui.components.chat_title_bar import TITLE_BAR_HEIGHT, BarShadow, ChatTitleBar
from ui.components import message_motion
from ui.components.fade_overlay import FadeOverlay
from ui.components.job_card import JobCard
from ui.components.message_motion import DotsWave, RowMotion, Shimmer, ThinkingClock
from ui.components.ollama_card import OllamaCard
from ui.components.surfaces import NeuButton, NeuSurface
from ui.shell.motion import animations_enabled
from ui.styles import tokens

BUBBLE_MAX_WIDTH = 720
MAX_INPUT_CHARS = 200_000   # QLineEdit's default (32,767) silently truncates pastes
BUBBLE_WIDTH_RATIO = 0.78   # of the visible message area
BUBBLE_PADDING_X = 32       # left + right content margins inside a bubble


class BubbleText(QTextBrowser):
    """Read-only message text.

    Unlike a word-wrapped QLabel, it can break inside long words, so URLs
    and file paths wrap instead of being clipped. No scrollbars: the
    bubble sizes it to fit its text exactly.
    """

    def __init__(self, text: str, object_name: str) -> None:
        super().__init__()
        self.setObjectName(object_name)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # Click focus lets Ctrl+C copy a selection. Read-only text with mouse
        # selection only never shows a caret, and it is not a Tab stop.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.viewport().setAutoFillBackground(False)
        self.document().setDocumentMargin(0)
        self.setPlainText(text)

    def text(self) -> str:
        return self.toPlainText()

    def wheelEvent(self, event) -> None:  # noqa: N802
        # Let the conversation scroll, not the (non-scrolling) bubble.
        event.ignore()


class MessageBubble(QFrame):
    """A chat bubble that sizes itself to its text.

    Width is min(the text's natural width, the space available), so short
    messages stay on one line and long ones wrap at the available width.
    """

    def __init__(self, role: str, content: str, image_path: str | None = None) -> None:
        super().__init__()
        self.is_user = role == "user"
        self.image_label: QLabel | None = None
        self.setObjectName("chat_user_bubble" if self.is_user else "chat_assistant_bubble")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(BUBBLE_PADDING_X // 2, 12, BUBBLE_PADDING_X // 2, 12)
        layout.setSpacing(8)

        if image_path:
            self.image_label = self._thumbnail(image_path)
            layout.addWidget(self.image_label)

        self.label = BubbleText(
            content,
            "chat_user_text" if self.is_user else "chat_assistant_text",
        )
        layout.addWidget(self.label)

    @staticmethod
    def _thumbnail(path: str) -> QLabel:
        label = QLabel()
        label.setObjectName("chat_attachment_thumb")
        pixmap = QPixmap(path)
        if pixmap.isNull():
            label.setText("Image unavailable")
            return label
        label.setPixmap(pixmap.scaled(260, 200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        label.setStyleSheet("background: transparent; border-radius: 10px;")
        return label

    def fit_to(self, available: int) -> None:
        limit = max(120, min(BUBBLE_MAX_WIDTH, int(available * BUBBLE_WIDTH_RATIO)))
        max_text_width = limit - BUBBLE_PADDING_X

        # The stylesheet font is only resolved once the bubble sits inside
        # the window, so measure with the widget's current font each time.
        self.label.ensurePolished()
        document = self.label.document()
        document.setDefaultFont(self.label.font())

        document.setTextWidth(-1)
        natural = math.ceil(document.idealWidth()) + 2
        if self.image_label is not None and self.image_label.pixmap() is not None:
            natural = max(natural, self.image_label.pixmap().width())
        width = max(1, min(natural, max_text_width))

        document.setTextWidth(width)
        height = math.ceil(document.size().height())
        self.label.setFixedSize(width, max(1, height))


class ThinkingBubble(MessageBubble):
    """The "Chui-Mui is thinking" bubble, alive: three dots that bounce in a
    wave, text that breathes, and a faint light that crosses the bubble now
    and then. One timer drives it, only while it is showing."""

    DOTS_ROOM = 38

    def __init__(self, text: str) -> None:
        super().__init__("assistant", text)
        self.setObjectName("chat_thinking_bubble")

        layout = self.layout()
        layout.removeWidget(self.label)
        self.dots = DotsWave()
        message_motion.horizontal(layout, self.label, self.dots)

        self._breath = message_motion.attach_pulse(self.label)
        self._effects_paused = False
        self._swapped_at: float | None = None
        self._now = 0.0
        self.shimmer = Shimmer(self)
        self.shimmer.raise_()
        self._clock = ThinkingClock(self)

    def pause_effects(self) -> None:
        """Qt can't paint one effect inside another, so the breathing steps
        aside while this bubble slides in or out."""
        self._effects_paused = True
        if self._breath is not None:
            self.label.setGraphicsEffect(None)    # Qt deletes the effect
            self._breath = None

    def resume_effects(self) -> None:
        self._effects_paused = False
        if self._breath is None:
            self._breath = message_motion.attach_pulse(self.label)

    def swap_text(self, text: str) -> None:
        """New status line: the words fade in rather than jumping."""
        self.label.setPlainText(text)
        self._swapped_at = self._now

    def advance(self, seconds: float) -> None:
        self._now = seconds
        self.dots.set_time(seconds)
        self.shimmer.set_time(seconds)
        breathing = 0.80 + 0.20 * (0.5 + 0.5 * math.sin(2 * math.pi * seconds / 2.4))
        if self._swapped_at is not None and seconds < self._swapped_at:
            self._swapped_at = None            # the clock restarted: never hold the words hidden
        if self._swapped_at is not None:
            settle = max(0.0, min(1.0, (seconds - self._swapped_at) / 0.22))
            breathing *= 0.25 + 0.75 * settle
            if settle >= 1.0:
                self._swapped_at = None
        if self._breath is not None:
            self._breath.setOpacity(breathing)

    def fit_to(self, available: int) -> None:
        super().fit_to(max(160, available - self.DOTS_ROOM))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.shimmer.setGeometry(self.rect())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._swapped_at = None                # a fresh clock starts at zero
        self._now = 0.0
        self._clock.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._clock.stop()


HEADER_HEIGHT = TITLE_BAR_HEIGHT   # the raised title bar
COMPOSER_SIDE = 28        # composer inset from the page sides
COMPOSER_BOTTOM = 18      # composer inset from the window bottom
FADE_HEIGHT = 36          # soft edge between messages and the floating bars
CONTENT_SIDE = 28         # message padding inside the full-width scroller


class ChatView(QWidget):
    """Conversation page.

    The message list fills the whole page, edge to edge, so it scrolls
    right up to the window's top, bottom and right edges. The title and
    the composer float on top of it with a soft fade, and the list keeps
    enough padding that the last message clears the composer.
    """

    message_submitted = Signal(str)
    options_requested = Signal(object)   # global position for the options menu
    banner_action = Signal(str)
    attach_requested = Signal()
    attachment_removed = Signal()
    stop_requested = Signal()
    TITLE_BAR_HEIGHT = TITLE_BAR_HEIGHT

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("chat_view")

        self._busy = False
        self._stoppable = False
        self._refocus_after_busy = False
        self._thinking: QWidget | None = None
        self._motions: list[RowMotion] = []
        self._bubbles: list[MessageBubble] = []

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("chat_scroll")
        self.scroll.setProperty("page_scroll", True)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        self.message_area = QWidget()
        self.message_area.setObjectName("chat_messages")
        # Holds focus while the composer is locked, so focus never lands
        # inside a selectable message label (which draws a text caret).
        self.message_area.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.message_layout = QVBoxLayout(self.message_area)
        self.message_layout.setContentsMargins(CONTENT_SIDE, HEADER_HEIGHT + 8, CONTENT_SIDE, 120)
        self.message_layout.setSpacing(12)

        self.empty_state = QLabel(
            "Say something to start.\nChui-Mui is listening."
        )
        self.empty_state.setObjectName("chat_empty_state")
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.message_layout.addWidget(self.empty_state)
        self.message_layout.addStretch()

        self.scroll.setWidget(self.message_area)

        # Floating chrome, stacked above the scroller: the raised title bar
        # at the top, the fade and composer at the bottom.
        self._bottom_fade = FadeOverlay(self, direction="up")
        self._bottom_fade.setObjectName("chat_bottom_fade")

        self.header = ChatTitleBar(self)
        self.header.wheel_target = self.scroll.verticalScrollBar()
        self.header.options_clicked.connect(self._emit_options)
        self.title = self.header.title
        self._bar_shadow = BarShadow(self)

        self.banner = ContextBanner(self)
        self.banner.action_clicked.connect(self.banner_action)

        composer = NeuSurface(self, variant="inset", radius=tokens.RADIUS_FIELD + 4)
        composer.setObjectName("chat_composer")
        self.composer = composer

        composer_layout = QHBoxLayout(composer)
        composer_layout.setContentsMargins(10, 6, 6, 6)
        composer_layout.setSpacing(8)

        self.attach_button = NeuButton(icon="plus", variant="ghost", icon_size=18)
        self.attach_button.setObjectName("chat_attach")
        self.attach_button.setFixedSize(40, 40)
        self.attach_button.setToolTip("Attach an image")
        self.attach_button.clicked.connect(self.attach_requested)

        self.chip = QPushButton()
        self.chip.setObjectName("chat_attachment_chip")
        self.chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chip.setToolTip("Click to remove")
        self.chip.setStyleSheet(
            f"QPushButton {{ background: {tokens.SURFACE_SELECTED}; color: {tokens.PRIMARY_TEXT};"
            f" border: none; border-radius: 14px; padding: 5px 12px; max-width: 170px; }}"
        )
        self.chip.clicked.connect(self._remove_attachment)
        self.chip.hide()

        self.input = QLineEdit()
        self.input.setObjectName("chat_input")
        self.input.setMaxLength(MAX_INPUT_CHARS)
        self.input.setPlaceholderText("Message Chui-Mui...")
        self.input.returnPressed.connect(self._submit)

        self.send_button = NeuButton(icon="send", variant="primary", icon_size=18)
        self.send_button.setObjectName("chat_send")
        self.send_button.setFixedSize(52, 53)
        self.send_button.setToolTip("Send message")
        self.send_button.clicked.connect(self._submit)

        composer_layout.addWidget(self.attach_button)
        composer_layout.addWidget(self.chip)
        composer_layout.addWidget(self.input, 1)
        composer_layout.addWidget(self.send_button)

        self.setMinimumSize(360, 300)
        # The scrollbar appearing/disappearing changes the free width.
        self.scroll.verticalScrollBar().rangeChanged.connect(
            lambda *_a: QTimer.singleShot(0, self._place_chrome)
        )

    def _place_chrome(self) -> None:
        width, height = self.width(), self.height()
        scrollbar = self.scroll.verticalScrollBar()
        bar = scrollbar.sizeHint().width() if scrollbar.isVisible() else 0
        self.scroll.setGeometry(0, 0, width, height)

        self.header.setGeometry(0, 0, width, HEADER_HEIGHT)
        self._bar_shadow.setGeometry(0, HEADER_HEIGHT, width - bar, 16)
        self._bar_shadow.stackUnder(self.header)

        banner_width = min(560, max(0, width - 2 * COMPOSER_SIDE - bar))
        self.banner.setFixedWidth(banner_width)
        self.banner.adjustSize()
        self.banner.move(max(0, (width - bar - banner_width) // 2), HEADER_HEIGHT + 12)
        self.banner.raise_()

        composer_height = self.composer.sizeHint().height()
        composer_top = height - COMPOSER_BOTTOM - composer_height
        self.composer.setGeometry(COMPOSER_SIDE, composer_top, max(0, width - 2 * COMPOSER_SIDE - bar), composer_height)
        self._bottom_fade.setGeometry(0, composer_top - FADE_HEIGHT, width - bar, height - composer_top + FADE_HEIGHT)

        margins = self.message_layout.contentsMargins()
        bottom_pad = height - composer_top + 16
        if margins.bottom() != bottom_pad:
            self.message_layout.setContentsMargins(margins.left(), margins.top(), margins.right(), bottom_pad)

    # ------------------------------------------------------------------ API

    def set_title(self, title: str) -> None:
        self.header.set_title(title)

    def full_title(self) -> str:
        return self.header.full_title()

    def set_options_enabled(self, enabled: bool) -> None:
        """The ⋯ button only makes sense for a chat that exists."""
        self.header.set_options_enabled(enabled)

    def _emit_options(self) -> None:
        button = self.header.options_button
        self.options_requested.emit(button.mapToGlobal(button.rect().bottomRight()))

    def clear_messages(self) -> None:
        self._settle_motions(everything=True)
        self._thinking = None
        self._jobs = {}
        self._ollama_card = None
        self._ollama_row = None
        self._bubbles.clear()

        for index in reversed(range(self.message_layout.count())):
            item = self.message_layout.itemAt(index)
            widget = item.widget()

            if widget is None or widget is self.empty_state:
                continue

            self.message_layout.takeAt(index)
            widget.hide()
            widget.deleteLater()

        self.empty_state.show()

    def update_job(self, event: dict, *, animate: bool = True) -> None:
        """Show or update the card for one action (see JobCard). Saved jobs
        come back the same way when a chat is opened, already settled."""
        jobs = self.__dict__.setdefault("_jobs", {})
        key = event.get("id")
        card = jobs.get(key)
        if card is None:
            card = JobCard(len(jobs) + 1, str(event.get("summary", "")))
            jobs[key] = card
            self._insert_row(card, is_user=False, animate=animate)
        card.set_state(str(event.get("state", "failed")), str(event.get("detail", "")))
        if not animate:
            card.settle()

    def show_ollama_card(self, waiting_text: str = "") -> OllamaCard:
        """The card that offers to turn Ollama on. One at a time."""
        card = getattr(self, "_ollama_card", None)
        if card is not None:
            card.set_waiting_text(waiting_text)
            card.set_state("ask")
            return card
        card = OllamaCard(waiting_text)
        self._ollama_card = card
        self._ollama_row = self._insert_row(card, is_user=False, animate=True)
        return card

    def remove_ollama_card(self) -> None:
        row = getattr(self, "_ollama_row", None)
        self._ollama_card = None
        self._ollama_row = None
        if row is not None:
            self._drop_row(row)

    def add_message(self, role: str, content: str, image_path: str | None = None, animate: bool = False) -> None:
        """``animate`` is for a message that has just been sent or received:
        it slides into place. Loading a chat's history stays instant."""
        self._insert_row(self._build_bubble(role, content, image_path), role == "user", animate=animate)

    def set_attachment(self, name: str | None) -> None:
        """Show (or clear) the pending-image chip in the composer."""
        if not name:
            self.chip.hide()
            return
        text = self.chip.fontMetrics().elidedText(f"🖼 {name}  ✕", Qt.TextElideMode.ElideMiddle, 150)
        self.chip.setText(text)
        self.chip.setToolTip(f"{name}\nClick to remove")
        self.chip.show()

    def _remove_attachment(self) -> None:
        self.chip.hide()
        self.attachment_removed.emit()

    def add_divider(self, text: str) -> None:
        self.empty_state.hide()
        self.message_layout.insertWidget(self.message_layout.count() - 1, ChatDivider(text))

    def set_ollama_status(self, kind: str, text: str, tooltip: str = "") -> None:
        self.header.set_status(kind, text, tooltip)

    def set_context_info(self, info) -> None:
        self.header.meter.set_info(info)

    def show_banner(self, kind: str, text: str, actions=None) -> None:
        self.banner.show_notice(kind, text, actions)
        self._place_chrome()

    def hide_banner(self) -> None:
        self.banner.hide()

    def show_thinking(self, animate: bool = False) -> None:
        if self._thinking is not None:
            return

        self._thinking_default = "Chui-Mui is thinking"
        bubble = ThinkingBubble(self._thinking_default)
        self._thinking = self._insert_row(bubble, is_user=False, thinking=True, animate=animate)

    def hide_thinking(self, animate: bool = False) -> None:
        row = self._thinking
        self._thinking = None

        if row is None:
            return

        bubble = row.findChild(MessageBubble)
        if animate and bubble is not None and animations_enabled() and self.isVisible() and row.height() > 0:
            # It closes while the reply opens in the same place.
            motion = RowMotion(
                row, bubble, opening=False, target=row.height(),
                bar=self.scroll.verticalScrollBar(), follow=False,
            )
            motion.finished.connect(lambda m, r=row: self._drop_row(r, m))
            self._motions.append(motion)
            motion.start()
            return

        self._drop_row(row)

    def _drop_row(self, row: QWidget, motion=None) -> None:
        if motion is not None and motion in self._motions:
            self._motions.remove(motion)
        self.message_layout.removeWidget(row)
        row.hide()
        row.deleteLater()

    def set_stoppable(self, stoppable: bool) -> None:
        """While the agent works, the send button becomes Stop."""
        self._stoppable = bool(stoppable)
        self.send_button.set_icon_name("close" if self._stoppable else "send")
        self.send_button.setToolTip("Stop" if self._stoppable else "Send message")
        self.send_button.setEnabled(not self._busy or self._stoppable)

    def set_thinking_text(self, text: str) -> None:
        if self._thinking is None:
            return
        bubble = self._thinking.findChild(MessageBubble)
        if isinstance(bubble, ThinkingBubble):
            bubble.swap_text(text)
            bubble.fit_to(self._available_width())
        elif bubble is not None:
            bubble.label.setPlainText(text)
            bubble.fit_to(self._available_width())

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)

        if self._busy:
            # Remember whether the user was typing here, so focus only
            # returns to the composer if it was taken from it.
            self._refocus_after_busy = self.input.hasFocus()

            if self._refocus_after_busy:
                self.message_area.setFocus()

        if not self._busy:
            self.set_stoppable(False)
        self.input.setEnabled(not self._busy)
        self.send_button.setEnabled(not self._busy or self._stoppable)
        self.attach_button.setEnabled(not self._busy)
        self.input.setPlaceholderText(
            "Chui-Mui is replying…" if self._busy else "Message Chui-Mui..."
        )

        if not self._busy and self._refocus_after_busy:
            self._refocus_after_busy = False
            focus = QApplication.focusWidget()

            # Only return focus if the user hasn't moved on to something else.
            if self.isVisible() and (focus is None or focus is self.message_area):
                self.input.setFocus()

    def is_busy(self) -> bool:
        return self._busy

    def focus_input(self) -> None:
        self.input.setFocus()

    # ------------------------------------------------------------ internals

    def _build_bubble(self, role: str, content: str, image_path: str | None = None) -> MessageBubble:
        bubble = MessageBubble(role, content, image_path)
        self._bubbles.append(bubble)
        bubble.destroyed.connect(lambda *_args, b=bubble: self._forget_bubble(b))
        bubble.fit_to(self._available_width())
        return bubble

    def _forget_bubble(self, bubble: MessageBubble) -> None:
        try:
            self._bubbles.remove(bubble)
        except ValueError:
            pass

    def _available_width(self) -> int:
        return max(200, self.scroll.viewport().width() - 2 * CONTENT_SIDE - 4)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_chrome()
        available = self._available_width()

        for bubble in list(self._bubbles):
            bubble.fit_to(available)

    def _insert_row(self, bubble: QFrame, is_user: bool, thinking: bool = False, animate: bool = False) -> QWidget:
        self.empty_state.hide()
        bar = self.scroll.verticalScrollBar()
        was_near_bottom = message_motion.near_bottom(bar)

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)

        if is_user:
            row_layout.addStretch(1)
            row_layout.addWidget(bubble)
        else:
            row_layout.addWidget(bubble)
            row_layout.addStretch(1)

        # Insert above the trailing stretch. While Chui-Mui is thinking, its
        # bubble stays last: a message that lands after it (your own message is
        # saved a moment after the thinking starts) goes above it, in order.
        position = self.message_layout.count() - 1
        if not thinking and self._thinking is not None:
            at = self.message_layout.indexOf(self._thinking)
            if at >= 0:
                position = at
        self.message_layout.insertWidget(position, row)

        if isinstance(bubble, MessageBubble):
            bubble.fit_to(self._available_width())

        if animate and animations_enabled() and self.isVisible():
            self._settle_motions()
            # Your own message always carries the view down; anything else only
            # does if you were already at the bottom (never yank someone who
            # scrolled up to read).
            follow = is_user or was_near_bottom
            motion = RowMotion(row, bubble, opening=True, bar=bar, follow=follow, anchor_right=is_user)
            motion.settleable = not thinking     # the thinking bubble keeps its own pace
            motion.finished.connect(lambda m: self._motions.remove(m) if m in self._motions else None)
            self._motions.append(motion)
            motion.start()
            if follow:
                QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))
        else:
            self._scroll_to_bottom()
        return row

    def _settle_motions(self, everything: bool = False) -> None:
        """Finish any slide-in still running, so quick messages never queue up.
        A closing thinking bubble is left to finish alongside the reply that
        replaces it (unless ``everything``)."""
        for motion in list(self._motions):
            if everything or (motion.opening and getattr(motion, "settleable", True)):
                motion.finish()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._place_chrome()

    def _scroll_to_bottom(self) -> None:
        def move() -> None:
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())

        for delay in (0, 40, 120):
            QTimer.singleShot(delay, move)

    def _submit(self) -> None:
        if self._busy:
            if self._stoppable:
                self.stop_requested.emit()
            return

        text = self.input.text().strip()

        if text:
            self.input.clear()
            self.message_submitted.emit(text)
