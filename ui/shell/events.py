from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class AppEvents(QObject):
    """App-wide notifications that several parts of the UI react to."""

    # The set or order of chats changed (created, renamed, deleted, new message).
    chats_changed = Signal()

    # The chat open in the Chat module changed; int id, or None for a new chat.
    current_chat_changed = Signal(object)

    # A reply started (True) or finished (False).
    busy_changed = Signal(bool)

    # Something was added to the activity log (Home > Recent Activity).
    activity_logged = Signal()

    # Stop whatever Chui-Mui is doing (the Ctrl+Alt+Esc key, from any window).
    stop_requested = Signal()

    # A setting was saved (Settings page): the greeting and similar read it again.
    settings_changed = Signal()

    # The sidebar's chat options menu asked to rename / delete a chat.
    # The Chat module owns the dialogs and the chat session, so it handles these.
    chat_rename_requested = Signal(int)
    chat_delete_requested = Signal(int)
