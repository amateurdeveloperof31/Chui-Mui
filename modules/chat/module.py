from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from modules.base import ChuiModule, ModuleContext, ModulePage
from modules.chat.session import ChatBusyError, ChatSession
from ui.components import dialogs
from ui.components.chat_view import ChatView
from ui.components.menu import chat_options_menu
from ui.components.pins_dialog import PinsDialog
from ui.workers.engine_worker import CallWorker


class ChatPage(ModulePage):
    """The conversation view, full width.

    Chats are listed in the sidebar (Recents); renaming and deleting are
    requested from there through ``AppEvents`` and handled here, because
    this page owns the chat session and its dialogs.

    Navigation params understood by ``activate``:
        chat_id=<int>   open that chat
        new=True        open a blank new chat
        text="..."      with new=True, immediately send this message
    """

    joint_height = ChatView.TITLE_BAR_HEIGHT

    def __init__(self, ctx: ModuleContext) -> None:
        super().__init__()
        self.setObjectName("chat_page")

        self._ctx = ctx
        self._repository = ctx.core.chats
        self._current: int | None = None

        self._engine = ctx.core.conversation
        self._seed_worker: CallWorker | None = None
        self._pending_image: Path | None = None     # chosen, not sent yet
        self._sent_image: Path | None = None        # on its way (shown with the user bubble)
        self.session = ChatSession(
            self._repository, ctx.events, ctx.core.ollama, ctx.core.activity, engine=self._engine
        )
        self.session.message_added.connect(self._on_message_added)
        self.session.reply_failed.connect(self._on_reply_failed)
        self.session.thinking_changed.connect(self._on_thinking_changed)
        self.session.context_changed.connect(self._on_context_changed)
        self.session.compacting_changed.connect(self._on_compacting_changed)
        self.session.guard_blocked.connect(self._on_guard_blocked)
        self.session.cut_off.connect(self._on_cut_off)
        self.session.memory_updated.connect(self._on_memory_updated)
        self.session.send_refused.connect(self._on_send_refused)
        self.session.approval_needed.connect(self._on_approval_needed)
        self.session.agent_status.connect(self._on_agent_status)
        self.session.agent_job.connect(self._on_agent_job)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.view = ChatView()
        self.view.message_submitted.connect(self.send)
        self.view.options_requested.connect(self._show_options)
        self.view.banner_action.connect(self._on_banner_action)
        self.view.attach_requested.connect(self.attach_image)
        self.view.attachment_removed.connect(self._clear_pending_image)
        self.view.stop_requested.connect(self.session.stop)
        ctx.events.stop_requested.connect(self.session.stop)
        layout.addWidget(self.view)

        # "Ollama online" under the title: checked on opening, after each
        # reply, and every 20 seconds while this page is showing.
        self._status_worker: CallWorker | None = None
        self._waiting_text: str | None = None     # a message held while Ollama is turned on
        self._wake_token = 0
        self._wake_workers: set = set()
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(20_000)
        self._status_timer.timeout.connect(self._refresh_ollama_status)
        self._status_timer.start()

        ctx.events.busy_changed.connect(self._on_busy_changed)
        ctx.events.chat_rename_requested.connect(self._rename_chat)
        ctx.events.chat_delete_requested.connect(self._delete_chat)

        self._show_blank()

    # ---------------------------------------------------------- navigation

    def activate(self, params: dict) -> None:
        chat_id = params.get("chat_id")

        if chat_id is not None:
            self.open_chat(int(chat_id))
        elif params.get("new"):
            text = str(params.get("text") or "").strip()

            if text and self.session.is_busy():
                # Never drop a request: open the new chat with the text
                # waiting in the composer, ready to send once free.
                self.new_chat()
                self.view.input.setText(text)
            else:
                self.new_chat()
                if text:
                    self.send(text)
        elif self._current is not None:
            self.open_chat(self._current)

        self.view.focus_input()
        self._refresh_ollama_status()

    @property
    def current_chat_id(self) -> int | None:
        return self._current

    def new_chat(self) -> None:
        self._set_current(None)
        self._show_blank()
        self.view.focus_input()

    def open_chat(self, chat_id: int) -> None:
        self._forget_wake()
        chat = self._repository.get_chat(chat_id)

        if chat is None:
            self.new_chat()
            return

        self._set_current(chat_id)
        self.view.set_title(str(chat["title"]))
        self.view.clear_messages()

        if chat["continued_from"]:
            origin = self._repository.get_chat(int(chat["continued_from"]))
            if origin is not None:
                self.view.add_divider(f"Continued from “{origin['title']}”")

        marker = self._engine.marker(chat_id)
        resets = set(self._engine.context_events(chat_id))

        rows = list(self._repository.messages(chat_id))
        attached = self._ctx.core.attachments.get_for_messages([int(r["id"]) for r in rows])
        jobs = self._saved_jobs(chat_id)

        for message in rows:
            images = attached.get(int(message["id"]), [])
            image = self._image_path(str(images[0]["storage_path"])) if images else None
            self.view.add_message(str(message["role"]), str(message["content"]), image)
            for job in jobs.get(int(message["id"]), []):
                self.view.update_job(
                    {"id": f"saved-{job['id']}", "state": str(job["state"]), "summary": str(job["summary"]),
                     "detail": str(job["detail"])},
                    animate=False,
                )
            if marker and int(message["id"]) == marker:
                self.view.add_divider(
                    "Context reset" if marker in resets else "Earlier messages summarised"
                )

        if self.session.pending_chat_id == chat_id:
            self.view.show_thinking()

        self.view.hide_banner()
        self._refresh_context(chat_id)
        self._clear_pending_image()

    def _saved_jobs(self, chat_id: int) -> dict:
        repo = getattr(self._ctx.core, "jobs", None)
        if repo is None:
            return {}
        try:
            return repo.for_chat(chat_id)
        except Exception:  # noqa: BLE001 - a chat still opens without its cards
            return {}

    # ---------------------------------------------------------- messaging

    def send(self, text: str) -> None:
        text = text.strip()

        if not text or self.session.is_busy():
            return

        launcher = self._ctx.core.launcher
        if launcher is None:
            self._deliver(text)
            return

        # A second message while the card is up just replaces the waiting one.
        if self._waiting_text is not None:
            self._waiting_text = text
            card = self.view.show_ollama_card(text)
            card.set_waiting_text(text)
            return

        # Look live before sending. Never blocks the page; a running Ollama
        # sends straight away, a stopped one asks first.
        self._wake_token += 1
        token = self._wake_token
        worker = CallWorker(launcher.check)
        worker.result.connect(lambda state, t=token, x=text: self._after_check(t, x, state))
        worker.failed.connect(lambda _e, t=token, x=text: self._after_check(t, x, None))
        worker.done.connect(lambda w=worker: (self._wake_workers.discard(w), w.deleteLater()))
        self._wake_workers.add(worker)
        worker.start()

    def _after_check(self, token: int, text: str, state) -> None:
        if token != self._wake_token:
            return
        if state is not None and state.kind == "stopped":
            self._waiting_text = text
            card = self.view.show_ollama_card(text)
            try:
                card.turn_on.disconnect()
                card.not_now.disconnect()
            except (RuntimeError, TypeError):
                pass
            card.turn_on.connect(self._turn_ollama_on)
            card.not_now.connect(self._leave_ollama_off)
            return
        # Running, or something we can't fix here (not installed, remote):
        # send as usual; a real problem is explained in the reply.
        self._deliver(text)

    def _turn_ollama_on(self) -> None:
        launcher = self._ctx.core.launcher
        card = getattr(self.view, "_ollama_card", None)
        if launcher is None or card is None or self._waiting_text is None:
            return
        card.set_state("starting")
        self._wake_token += 1
        token = self._wake_token
        worker = CallWorker(launcher.open)
        worker.result.connect(lambda state, t=token: self._ollama_started(t, state))
        worker.failed.connect(lambda err, t=token: self._ollama_started(t, err))
        worker.done.connect(lambda w=worker: (self._wake_workers.discard(w), w.deleteLater()))
        self._wake_workers.add(worker)
        worker.start()

    def _ollama_started(self, token: int, state) -> None:
        if token != self._wake_token or self._waiting_text is None:
            return
        card = getattr(self.view, "_ollama_card", None)
        if card is None:
            return
        if getattr(state, "running", False):
            text, self._waiting_text = self._waiting_text, None
            card.set_state("up")
            self._deliver(text)
            self._refresh_ollama_status()
            return
        message = state if isinstance(state, str) else getattr(state, "message", "")
        card.set_state("failed", message or "It didn't start. You can try again.")

    def _leave_ollama_off(self) -> None:
        """Not now: the card goes away and the message goes back in the box."""
        text, self._waiting_text = self._waiting_text, None
        self._wake_token += 1
        self.view.remove_ollama_card()
        if text:
            self.view.input.setText(text)
        self.view.focus_input()

    def _forget_wake(self) -> None:
        """Leaving the chat drops an unanswered offer."""
        self._wake_token += 1
        self._waiting_text = None

    def _deliver(self, text: str) -> None:
        if self.session.is_busy():
            self.view.input.setText(text)
            return

        chat_id = self.session.ensure_chat(self._current, text)

        if chat_id != self._current:
            chat = self._repository.get_chat(chat_id)
            self._set_current(chat_id)
            self.view.set_title(str(chat["title"]) if chat else "New Chat")

        image = self._pending_image
        if self.session.send(chat_id, text, image):
            self._sent_image = image
            self._clear_pending_image()

    def _on_message_added(self, chat_id: int, role: str, content: str) -> None:
        if chat_id != self._current:
            return
        image = None
        if role == "user" and self._sent_image is not None:
            image, self._sent_image = str(self._sent_image), None
        self.view.add_message(role, content, image, animate=True)

    # ---------------------------------------------------------- attachments

    def attach_image(self) -> None:
        if self.session.is_busy():
            return
        path = self.pick_image()
        if path is None:
            return
        decision = self._engine.check_attachment(path)
        if not decision.allowed:
            self.show_notice("Can't attach that", decision.reason)
            return
        self._pending_image = path
        self.view.set_attachment(path.name)
        self.view.focus_input()

    def _clear_pending_image(self) -> None:
        self._pending_image = None
        self.view.set_attachment(None)

    def _image_path(self, relative: str) -> str | None:
        try:
            return str(self._engine.store.resolve(relative))
        except Exception:  # noqa: BLE001 - a missing file just shows no thumbnail
            return None

    def pick_image(self) -> Path | None:
        """The file picker (a seam for tests)."""
        name, _ = QFileDialog.getOpenFileName(
            self, "Attach an image", "", "Images (*.png *.jpg *.jpeg *.webp)"
        )
        return Path(name) if name else None

    def _on_reply_failed(self, chat_id: int, error: str) -> None:
        if chat_id == self._current:
            self.view.add_message("assistant", f"Chui-Mui couldn't respond.\n\n{error}", animate=True)

    def _on_thinking_changed(self, chat_id: int, thinking: bool) -> None:
        if chat_id != self._current:
            return

        if thinking:
            self.view.show_thinking(animate=True)
        else:
            self.view.hide_thinking(animate=True)

    def _on_busy_changed(self, busy: bool) -> None:
        self.view.set_busy(busy)
        if not busy:
            self._refresh_ollama_status()

    # ---------------------------------------------------------- ollama status line

    def _refresh_ollama_status(self) -> None:
        launcher = self._ctx.core.launcher
        if launcher is None or self._status_worker is not None:
            return
        if not self.isVisible() and self._current is not None:
            return
        worker = CallWorker(launcher.check)
        worker.result.connect(self._show_ollama_status)
        worker.done.connect(self._status_done)
        self._status_worker = worker
        worker.start()

    def _status_done(self) -> None:
        worker, self._status_worker = self._status_worker, None
        if worker is not None:
            worker.deleteLater()

    def _show_ollama_status(self, state) -> None:
        model = (self._ctx.core.config.ollama_model or "").strip()
        where = "Settings → Model & Runtime"
        if state.kind == "running":
            self.view.set_ollama_status("ok", f"Ollama online · {model}" if model else "Ollama online", "")
        elif state.kind == "no_models":
            self.view.set_ollama_status("warn", "Ollama online · no models installed", state.message)
        elif state.kind == "model_missing":
            short = "no model selected" if not model else f"“{model}” isn't installed"
            self.view.set_ollama_status("warn", f"Ollama online · {short}", state.message)
        elif state.kind == "not_installed":
            self.view.set_ollama_status("off", "Ollama not installed", state.message)
        else:
            self.view.set_ollama_status("off", "Ollama offline", f"Open it from {where}.")

    def _on_agent_status(self, chat_id: int, text: str) -> None:
        if chat_id != self._current:
            return
        # Only an agent run reports status, so this is also when Stop makes sense.
        self.view.set_stoppable(True)
        self.view.set_thinking_text(text)

    def _on_agent_job(self, chat_id: int, event) -> None:
        if chat_id == self._current:
            self.view.update_job(event)

    def _on_approval_needed(self, chat_id: int, pending) -> None:
        from app.agent.approval import Decision

        request = pending.request
        kind = {"change": "This changes something on your computer.", "dangerous": "This can't be undone easily."}.get(
            request.risk, ""
        )
        choices = [("once", "Allow once")]
        if request.can_remember:
            choices.append(("chat", "Allow for this chat"))
        key = dialogs.choose(self, "Chui-Mui wants to act", request.summary, kind, choices)
        pending.answer({"once": Decision.ALLOW_ONCE, "chat": Decision.ALLOW_CHAT}.get(key, Decision.DENY))

    # ---------------------------------------------------------- context

    def _refresh_context(self, chat_id: int) -> None:
        if chat_id != self._current:
            return
        try:
            info = self.session.info(chat_id)
        except Exception:  # noqa: BLE001 - the meter must never break the chat
            self.view.set_context_info(None)
            return

        self.view.set_context_info(info)

        if info.nudge == "slots_full":
            self.view.show_banner(
                "slots_full",
                "This chat's memory is full. Continue in a new chat to keep the story going.",
                [("continue", "Continue in a new chat")],
            )
        elif info.nudge == "rolling_old" and self.view.banner.kind != "rolling_old":
            self.view.show_banner(
                "rolling_old",
                "This chat's summary has been rewritten many times, so early details may have faded. "
                "Start a new chat with a fresh summary?",
                [("continue", "Continue in a new chat")],
            )
        elif info.state.value == "tight" and self.view.banner.kind != "tight":
            self.view.show_banner(
                "tight",
                "This chat is close to its context limit. Older messages will be summarised soon.",
                [("reset", "Reset context")],
            )

    def _on_context_changed(self, chat_id: int) -> None:
        self._refresh_context(chat_id)

    def _on_compacting_changed(self, chat_id: int, active: bool) -> None:
        if chat_id != self._current:
            return
        if active:
            self.view.show_banner("compacting", "Summarising earlier messages so this chat can continue…")
        elif self.view.banner.kind == "compacting":
            self.view.hide_banner()

    def _on_cut_off(self, chat_id: int) -> None:
        if chat_id == self._current:
            self.view.show_banner(
                "cut_off",
                "The reply was cut short because it ran out of room. Ask it to continue, or reset the context.",
                [("reset", "Reset context")],
            )

    def _on_memory_updated(self, chat_id: int) -> None:
        # Redraw so the "summarised" divider appears; never mid-reply.
        if chat_id == self._current and not self.session.is_busy():
            self.open_chat(chat_id)

    def _on_send_refused(self, chat_id: int, text: str, why: str) -> None:
        if chat_id == self._current:
            self.view.input.setText(text)

    def _on_guard_blocked(self, chat_id: int, kind: str, text: str) -> None:
        if chat_id != self._current:
            return
        if kind == "message_too_large":
            self.show_notice(
                "Message too large",
                "That message is too big for this chat's context window. Shorten it, or start a new chat "
                "with a larger window.",
            )
            return

        choice = self.ask_blocked()
        if choice == "reset":
            self.reset_context(chat_id)
        elif choice == "continue":
            self.continue_in_new_chat(chat_id)

    def _on_banner_action(self, key: str) -> None:
        chat_id = self._current
        if chat_id is None:
            return
        if key == "reset":
            self.reset_context(chat_id)
        elif key == "continue":
            self.continue_in_new_chat(chat_id)

    def manage_pins(self, chat_id: int) -> None:
        dialog = PinsDialog(self, self._engine, chat_id)
        dialog.exec()
        dialog.deleteLater()
        self._refresh_context(chat_id)

    def reset_context(self, chat_id: int) -> None:
        if self.session.is_busy():
            return
        if not self.confirm_reset():
            return
        self.session.reset_context(chat_id)
        self.open_chat(chat_id)

    def continue_in_new_chat(self, chat_id: int) -> None:
        if self.session.is_busy() or self._seed_worker is not None:
            return

        self.view.show_banner("seed", "Writing a summary of this chat for the new one…")
        worker = CallWorker(lambda: self.session.preview_seed(chat_id))
        worker.result.connect(lambda seed, c=chat_id: self._seed_ready(c, str(seed)))
        worker.failed.connect(self._seed_failed)
        worker.done.connect(self._seed_done)
        self._seed_worker = worker
        worker.start()

    def _seed_done(self) -> None:
        worker, self._seed_worker = self._seed_worker, None
        if worker is not None:
            worker.deleteLater()

    def _seed_failed(self, error: str) -> None:
        self.view.hide_banner()
        self.show_notice("Couldn't summarise this chat", error)

    def _seed_ready(self, chat_id: int, seed: str) -> None:
        self.view.hide_banner()
        if not self.confirm_seed(seed):
            return
        new_id = self.session.continue_in_new_chat(chat_id, seed)
        self.open_chat(new_id)
        self.view.focus_input()

    # Dialog hooks for the context flows (tests replace these).

    def ask_blocked(self) -> str:
        return dialogs.choose(
            self,
            "This chat is full",
            "There's no room left for another message in this chat's context window.",
            "Reset context keeps the messages on screen but lets the model start fresh. "
            "Start a new chat carries a summary and your pinned facts across.",
            [("continue", "Start a new chat"), ("reset", "Reset context")],
        )

    def confirm_reset(self) -> bool:
        return dialogs.confirm(
            self,
            "Reset context",
            "Let Chui-Mui forget this chat's earlier messages?",
            "Your messages stay visible and pinned facts are kept, but the model will no longer "
            "see anything above the divider.",
            accept_text="Reset",
        )

    def confirm_seed(self, seed: str) -> bool:
        body = seed.strip() or "Nothing to carry over yet. The new chat will start empty."
        return dialogs.confirm(
            self,
            "Continue in a new chat",
            "The new chat will start with this summary:",
            body[:1500],
            accept_text="Start new chat",
        )

    # ---------------------------------------------------------- manage

    def _rename_chat(self, chat_id: int) -> None:
        chat = self._repository.get_chat(chat_id)

        if chat is None:
            return

        title, accepted = self.ask_title(str(chat["title"]))

        if accepted and title.strip():
            self.session.rename(chat_id, title)

            if chat_id == self._current:
                renamed = self._repository.get_chat(chat_id)
                self.view.set_title(str(renamed["title"]) if renamed else title)

    def _delete_chat(self, chat_id: int) -> None:
        chat = self._repository.get_chat(chat_id)

        if chat is None:
            return

        if not self.session.can_delete(chat_id):
            self.show_notice("Chat is busy", "Wait for Chui-Mui to finish replying in this chat.")
            return

        if not self.confirm_delete(str(chat["title"])):
            return

        try:
            self.session.delete(chat_id)
        except ChatBusyError as error:
            self.show_notice("Chat is busy", str(error))
            return

        if chat_id == self._current:
            self.new_chat()

    # Dialog hooks (themed; tests replace these).

    def ask_title(self, current: str) -> tuple[str, bool]:
        return dialogs.ask_text(self, "Rename chat", "Chat title", current)

    def confirm_delete(self, title: str) -> bool:
        return dialogs.confirm(
            self,
            "Delete chat",
            f"Delete “{title}”?",
            "This cannot be undone.",
            accept_text="Delete",
            destructive=True,
        )

    def show_notice(self, title: str, message: str) -> None:
        dialogs.notice(self, title, message)

    # ---------------------------------------------------------- internals

    def _show_options(self, global_pos) -> None:
        chat_id = self._current
        if chat_id is None:
            return
        menu = chat_options_menu(
            self,
            can_delete=self.session.can_delete(chat_id),
            context_actions=True,
            can_change=not self.session.is_busy(),
        )
        chosen = self.exec_menu(menu, global_pos)
        menu.deleteLater()
        if chosen == "rename":
            self._rename_chat(chat_id)
        elif chosen == "delete":
            self._delete_chat(chat_id)
        elif chosen == "reset":
            self.reset_context(chat_id)
        elif chosen == "continue":
            self.continue_in_new_chat(chat_id)
        elif chosen == "pins":
            self.manage_pins(chat_id)

    def exec_menu(self, menu, global_pos):
        """Runs the popup (a seam for tests, which can't click menus)."""
        return menu.exec(global_pos)

    def _set_current(self, chat_id: int | None) -> None:
        self._current = chat_id
        self.view.set_options_enabled(chat_id is not None)
        self._ctx.events.current_chat_changed.emit(chat_id)

    def _show_blank(self) -> None:
        self._forget_wake()
        self.view.set_context_info(None)
        self.view.hide_banner()
        self.view.set_options_enabled(False)
        self.view.set_title("New Chat")
        self.view.clear_messages()


class ChatModule(ChuiModule):
    id = "chat"
    label = "Chat"
    icon = "chat"
    order = 20
    summary = "Talk with Chui-Mui."

    def create_page(self, ctx: ModuleContext) -> QWidget:
        return ChatPage(ctx)

