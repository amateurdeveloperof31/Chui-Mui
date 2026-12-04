from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.conversation.budget import Budget, Ratios
from app.core.errors import ChuiError
from app.core.settings_store import SPECS, SettingsError
from app.migration import vaartaa
from modules.base import ChuiModule, ModuleContext, ModulePage
from ui.components import dialogs
from ui.components.form_controls import SavedBadge, SelectField, TextArea, TextField, form_row
from ui.components.page_scroll import PageScroll
from ui.components.section_header import SectionHeader
from ui.components.slide_section import SlideSection
from ui.components.surfaces import NeuButton, NeuSurface
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens
from ui.workers.engine_worker import CallWorker

BUDGET_FIELDS = [
    ("budget_soft", "Summarise from", "Share of the window at which older messages start being summarised."),
    ("budget_target", "Summarise down to", "How full the chat is after summarising."),
    ("budget_summary", "Memory size", "Share of the window the summary may use."),
    ("budget_seed", "New-chat summary", "Size of the summary a continued chat starts with."),
    ("budget_pins", "Pinned facts", "Share of the window pinned facts may use."),
    ("budget_reserve", "Reply room", "Kept free so the model has space to answer."),
]
ONOFF_OPTIONS = [("on", "On"), ("off", "Off")]
STEP_OPTIONS = [(str(n), f"{n} steps") for n in (1, 2, 3, 4, 6, 8, 10, 12)]
MODE_OPTIONS = [("rolling", "Rolling summary"), ("slots", "Separate chapters")]
SLOT_OPTIONS = [(str(n), f"{n} chapters") for n in range(2, 6)]


class SettingsPage(ModulePage):
    """Settings: edit, save, and the values take effect straight away.

    Edits are collected and compared with what is saved; the Save bar slides
    in only while something differs. Everything that talks to Ollama (model
    list, connection test) runs off the UI thread.
    """

    def __init__(self, ctx: ModuleContext) -> None:
        super().__init__()
        self.setObjectName("settings_page")
        self._ctx = ctx
        self._store = ctx.core.settings
        self._workers: set[CallWorker] = set()
        self._import_worker = None
        self._loading = True

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll()
        outer.addWidget(self.scroll)
        self._layout = self.scroll.content_layout
        self._layout.setSpacing(6)

        title = QLabel("Settings")
        title.setObjectName("page_title")
        subtitle = WrapLabel("Changes apply as soon as you save. They are kept in your data folder.")
        subtitle.setObjectName("page_subtitle")
        self._layout.addWidget(title)
        self._layout.addWidget(subtitle)
        self._layout.addSpacing(8)

        self._build_profile()
        self._build_model()
        self._build_memory()
        self._import_card()
        self._build_storage()
        self._build_connections()
        self._build_agent()
        self._build_save_bar()
        self._layout.addStretch(1)

        self._loading = False
        self._load_values()

    # ------------------------------------------------------------ building blocks

    def _card(self, icon: str, title: str) -> QVBoxLayout:
        card = NeuSurface(radius=tokens.RADIUS_CARD, depth=tokens.DEPTH_LOW + 1)
        card.setObjectName("settings_card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(SectionHeader(icon, title, level="panel"))
        self._layout.addWidget(card)
        return layout

    def _note(self, text: str) -> WrapLabel:
        note = WrapLabel(text)
        note.setObjectName("settings_note")
        return note

    def _watch(self, control) -> None:
        control.changed.connect(self._on_edit)

    def _background(self, function, on_result=None, on_error=None) -> None:
        worker = CallWorker(function)
        if on_result is not None:
            worker.result.connect(on_result)
        if on_error is not None:
            worker.failed.connect(on_error)
        worker.done.connect(lambda w=worker: (self._workers.discard(w), w.deleteLater()))
        self._workers.add(worker)
        worker.start()

    # ------------------------------------------------------------ sections

    def _build_profile(self) -> None:
        layout = self._card("info", "Profile")
        self.f_user_name = TextField("What should Chui-Mui call you?")
        self._watch(self.f_user_name)
        layout.addWidget(form_row("Greeting name", self.f_user_name))

        self.f_system_prompt = TextArea("Optional. Instructions sent at the start of every chat.")
        self._watch(self.f_system_prompt)
        layout.addWidget(form_row("Instructions", self.f_system_prompt, "Counts toward every chat's context window."))

    def _build_model(self) -> None:
        layout = self._card("cpu", "Model & Runtime")

        self.f_ollama_base_url = TextField("http://127.0.0.1:11434")
        self._watch(self.f_ollama_base_url)
        layout.addWidget(form_row("Ollama endpoint", self.f_ollama_base_url))

        model_row = QWidget()
        mr = QHBoxLayout(model_row)
        mr.setContentsMargins(0, 0, 0, 0)
        mr.setSpacing(10)
        self.f_ollama_model = SelectField()
        self._watch(self.f_ollama_model)
        mr.addWidget(self.f_ollama_model)
        self.refresh_button = NeuButton("Refresh", variant="pill")
        self.refresh_button.setObjectName("refresh_models")
        self.refresh_button.clicked.connect(self.refresh_models)
        mr.addWidget(self.refresh_button)
        mr.addStretch(1)
        layout.addWidget(form_row("Model", model_row))

        # Open Ollama (never asks for a model; the model is chosen above).
        open_row = QWidget()
        orow = QHBoxLayout(open_row)
        orow.setContentsMargins(0, 0, 0, 0)
        orow.setSpacing(12)
        self.open_ollama_button = NeuButton("Open Ollama", variant="primary")
        self.open_ollama_button.setObjectName("open_ollama")
        self.open_ollama_button.clicked.connect(self.open_ollama)
        orow.addWidget(self.open_ollama_button)
        self.ollama_state_label = WrapLabel("Checking…")
        self.ollama_state_label.setObjectName("settings_value")
        orow.addWidget(self.ollama_state_label, 1)
        layout.addWidget(form_row("Ollama", open_row))

        self.f_ollama_autostart = SelectField(ONOFF_OPTIONS)
        self._watch(self.f_ollama_autostart)
        layout.addWidget(form_row(
            "Start with Chui-Mui", self.f_ollama_autostart,
            "Opens Ollama in the background when Chui-Mui starts, if it isn't running already.",
        ))

        self.f_ollama_timeout = TextField("600", width=120)
        self._watch(self.f_ollama_timeout)
        layout.addWidget(form_row("Timeout (seconds)", self.f_ollama_timeout))

        self.f_ollama_temperature = TextField("0.7", width=120)
        self._watch(self.f_ollama_temperature)
        layout.addWidget(form_row("Temperature", self.f_ollama_temperature, "0 is precise, 2 is very loose."))

        test_row = QWidget()
        tr = QHBoxLayout(test_row)
        tr.setContentsMargins(0, 0, 0, 0)
        tr.setSpacing(12)
        self.test_button = NeuButton("Test connection", variant="pill")
        self.test_button.setObjectName("test_connection")
        self.test_button.clicked.connect(self.test_connection)
        tr.addWidget(self.test_button)
        self.status_label = WrapLabel("")
        self.status_label.setObjectName("settings_note")
        tr.addWidget(self.status_label, 1)
        layout.addWidget(form_row("", test_row))

    def _build_memory(self) -> None:
        layout = self._card("memory", "Context & Memory")

        self.f_ollama_context_window = TextField("8192", width=140)
        self._watch(self.f_ollama_context_window)
        self.window_hint = QLabel("")
        self.window_hint.setObjectName("settings_hint")
        self.window_hint.setWordWrap(True)
        layout.addWidget(form_row("Context window", self.f_ollama_context_window, "Tokens. Applies to new chats; existing chats keep theirs."))
        layout.addWidget(form_row("", self.window_hint))

        self.f_memory_mode = SelectField(MODE_OPTIONS)
        self._watch(self.f_memory_mode)
        layout.addWidget(form_row("Memory", self.f_memory_mode, "Fixed per chat when it starts. Rolling rewrites one summary; chapters keep separate ones, then offer a new chat."))

        self.f_memory_slots = SelectField(SLOT_OPTIONS)
        self._watch(self.f_memory_slots)
        layout.addWidget(form_row("Chapters", self.f_memory_slots, "Only used with separate chapters."))

        # Advanced: fold open with a short slide.
        self.advanced_toggle = NeuButton("Advanced  ▾", variant="pill")
        self.advanced_toggle.setObjectName("advanced_toggle")
        layout.addWidget(self.advanced_toggle, 0, Qt.AlignmentFlag.AlignLeft)

        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 4, 0, 0)
        bl.setSpacing(10)
        bl.addWidget(self._note("Percent of each chat's window. These apply to every chat. The defaults are the tested ones."))
        self.f_budget: dict[str, TextField] = {}
        for key, label, hint in BUDGET_FIELDS:
            field = TextField("", width=90)
            self._watch(field)
            self.f_budget[key] = field
            bl.addWidget(form_row(label, field, hint))
        self.reset_budget_button = NeuButton("Restore tested defaults", variant="pill")
        self.reset_budget_button.setObjectName("reset_budget")
        self.reset_budget_button.clicked.connect(self._restore_budget_defaults)
        bl.addWidget(self.reset_budget_button, 0, Qt.AlignmentFlag.AlignLeft)

        self.advanced = SlideSection(box, expanded=False)
        self.advanced.setObjectName("advanced_section")
        self.advanced_toggle.clicked.connect(self._toggle_advanced)
        layout.addWidget(self.advanced)

    def _build_storage(self) -> None:
        layout = self._card("files", "Storage")
        config = self._ctx.core.config
        self._storage_values = {}
        for label, text in (("Data folder", str(config.data_dir)), ("Database", str(config.database_path))):
            value = WrapLabel(text)
            value.setObjectName("settings_value")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(form_row(label, value))

        self.backups_label = WrapLabel("")
        self.backups_label.setObjectName("settings_value")
        layout.addWidget(form_row("Backups", self.backups_label))

        self.open_button = NeuButton("Open data folder", variant="pill")
        self.open_button.setObjectName("open_data_folder")
        self.open_button.clicked.connect(self.open_data_folder)
        layout.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignLeft)

    def _build_connections(self) -> None:
        layout = self._card("link", "Connections")
        layout.addWidget(self._note(
            "Let your phone use Chui-Mui over your Wi-Fi. It is off until you turn it on, "
            "and only phones you pair with a one-time code can connect."
        ))

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        self.bridge_button = NeuButton("Turn on", variant="primary")
        self.bridge_button.setObjectName("bridge_toggle")
        self.bridge_button.clicked.connect(self.toggle_bridge)
        rl.addWidget(self.bridge_button)
        self.pair_button = NeuButton("Pair a phone…", variant="pill")
        self.pair_button.setObjectName("bridge_pair")
        self.pair_button.clicked.connect(self.pair_phone)
        rl.addWidget(self.pair_button)
        rl.addStretch(1)
        layout.addWidget(row)

        self.bridge_status = WrapLabel("")
        self.bridge_status.setObjectName("settings_value")
        layout.addWidget(self.bridge_status)

        layout.addWidget(self._note(
            "How the phone reaches this computer. Phone hotspot / same Wi-Fi: both are on one network and this "
            "computer announces itself, so the phone finds it. This PC's hotspot: this computer shares its own Wi-Fi "
            "(Windows only) and the phone joins it."
        ))
        mode_row = QWidget()
        ml = QHBoxLayout(mode_row)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(10)
        self.mode_hub_button = NeuButton("Phone hotspot / same Wi-Fi", variant="pill")
        self.mode_hub_button.setObjectName("mode_mobile_hub")
        self.mode_hub_button.clicked.connect(lambda: self.set_connection_mode("mobile_hub"))
        ml.addWidget(self.mode_hub_button)
        self.mode_hotspot_button = NeuButton("This PC's hotspot", variant="pill")
        self.mode_hotspot_button.setObjectName("mode_desktop_hotspot")
        self.mode_hotspot_button.clicked.connect(lambda: self.set_connection_mode("desktop_hotspot"))
        ml.addWidget(self.mode_hotspot_button)
        ml.addStretch(1)
        layout.addWidget(mode_row)

        self.hotspot_box = QWidget()
        hl = QHBoxLayout(self.hotspot_box)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)
        self.hotspot_button = NeuButton("Start hotspot", variant="primary")
        self.hotspot_button.setObjectName("hotspot_toggle")
        self.hotspot_button.clicked.connect(self.toggle_hotspot)
        hl.addWidget(self.hotspot_button)
        self.hotspot_status = WrapLabel("")
        self.hotspot_status.setObjectName("settings_value")
        hl.addWidget(self.hotspot_status, 1)
        layout.addWidget(self.hotspot_box)

        self.devices_box = QVBoxLayout()
        self.devices_box.setSpacing(8)
        layout.addLayout(self.devices_box)
        self._refresh_bridge()

    # ------------------------------------------------------------ agent

    def _build_agent(self) -> None:
        layout = self._card("tools", "Agent")
        layout.addWidget(self._note(
            "Lets Chui-Mui use tools on this computer, such as looking inside folders you allow. "
            "It is off until you turn it on. Anything that changes something asks you first, and "
            "it can only reach the folders you allow on the Apps page. Phones never use tools."
        ))
        self.f_agent_enabled = SelectField(ONOFF_OPTIONS)
        self._watch(self.f_agent_enabled)
        layout.addWidget(form_row("Agent", self.f_agent_enabled, "Tools only work with models that support them."))
        self.f_agent_steps = SelectField(STEP_OPTIONS)
        self._watch(self.f_agent_steps)
        layout.addWidget(form_row("Steps per request", self.f_agent_steps, "How many rounds of tool use one message may take."))
        self.f_agent_remember = SelectField(ONOFF_OPTIONS)
        self._watch(self.f_agent_remember)
        layout.addWidget(form_row("Allow for this chat", self.f_agent_remember, "Offer to stop asking again for the same tool in one chat. Risky actions always ask."))

        self.agent_status = WrapLabel("")
        self.agent_status.setObjectName("settings_value")
        layout.addWidget(self.agent_status)

        layout.addWidget(self._note("Allowed folders, allowed apps and what Chui-Mui did are on the Apps page."))
        self.open_apps_button = NeuButton("Open the Apps page", variant="pill")
        self.open_apps_button.setObjectName("agent_open_apps")
        self.open_apps_button.clicked.connect(lambda: self._ctx.navigator.go("apps"))
        layout.addWidget(self.open_apps_button, 0, Qt.AlignmentFlag.AlignLeft)
        self._refresh_agent()

    def _refresh_agent(self) -> None:
        agent = self._ctx.core.agent
        if agent is None:
            return
        self.agent_status.setText("Checking…")
        self._background(agent.readiness, self._agent_ready, lambda _e: self.agent_status.setText("Couldn't check the model."))

    def _agent_ready(self, outcome) -> None:
        ok, why = outcome
        self.agent_status.setText("Ready. Chui-Mui can use tools in chat." if ok else why)

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    # ------------------------------------------------------------ bridge

    def _refresh_bridge(self) -> None:
        bridge = self._ctx.core.bridge
        status = bridge.status() if bridge is not None else None
        running = bool(status and status.running)
        self.bridge_button.setText("Turn off" if running else "Turn on")
        self.pair_button.setEnabled(running)
        if running:
            urls = ", ".join(f"http://{a}:{status.port}" for a in status.addresses) or f"port {status.port}"
            self.bridge_status.setText(f"On · phones connect to {urls}")
        else:
            self.bridge_status.setText(status.error if status and status.error else "Off")

        mode = bridge.mode if bridge is not None else "mobile_hub"
        if running and mode == "desktop_hotspot" and self._ctx.core.config.bridge_port != 8000:
            self.bridge_status.setText(self.bridge_status.text() + "  ·  The phone app looks for port 8000 in hotspot mode, so change the bridge port back to 8000 for it.")
        self.mode_hub_button.set_variant("primary" if mode == "mobile_hub" else "pill")
        self.mode_hotspot_button.set_variant("primary" if mode == "desktop_hotspot" else "pill")
        self.hotspot_box.setVisible(mode == "desktop_hotspot")
        if mode == "desktop_hotspot" and not getattr(self, "_hotspot_known", False):
            self.hotspot_status.setText("Hotspot status unknown. Press Start hotspot.")

        self._clear_layout(self.devices_box)
        devices = bridge.pairing.devices() if bridge is not None else []
        for device in devices:
            self.devices_box.addWidget(self._device_row(device))
        if not devices:
            empty = QLabel("No phones paired yet.")
            empty.setObjectName("settings_hint")
            self.devices_box.addWidget(empty)

    def _device_row(self, device: dict) -> QWidget:
        row = QWidget()
        row.setObjectName(f"device_row_{device['device_id']}")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        seen = device.get("last_seen_at") or "never connected"
        label = WrapLabel(f"{device['device_name']}  ·  last seen {seen} UTC" if device.get("last_seen_at") else f"{device['device_name']}  ·  {seen}")
        label.setObjectName("settings_value")
        layout.addWidget(label, 1)
        revoke = NeuButton("Revoke", variant="pill")
        revoke.setObjectName(f"device_revoke_{device['device_id']}")
        revoke.clicked.connect(lambda _=False, d=device: self.revoke_device(d))
        layout.addWidget(revoke)
        return row

    def toggle_bridge(self) -> None:
        core = self._ctx.core
        bridge = core.bridge
        if bridge is None or getattr(self, "_bridge_busy", False):
            return
        turning_on = not bridge.is_running()
        self._bridge_busy = True
        self.bridge_button.setEnabled(False)
        self.bridge_status.setText("Starting…" if turning_on else "Stopping…")

        def work():
            if turning_on:
                bridge.start()
            else:
                bridge.stop()
            return turning_on

        def done(_value):
            try:
                self._store.update({"bridge_enabled": turning_on})
            except SettingsError:
                pass
            self._finish_bridge_change()

        def failed(error: str):
            self._finish_bridge_change()
            self.bridge_status.setText(error)

        self._background(work, done, failed)

    def set_connection_mode(self, mode: str) -> None:
        bridge = self._ctx.core.bridge
        if bridge is None or bridge.mode == mode or getattr(self, "_bridge_busy", False):
            return
        self._bridge_busy = True
        self.bridge_status.setText("Switching…")

        def failed(error: str):
            self._finish_bridge_change()
            self.bridge_status.setText(error)

        def done(_value):
            self._hotspot_known = False
            self._finish_bridge_change()

        self._background(lambda: bridge.set_mode(mode), done, failed)

    def toggle_hotspot(self) -> None:
        bridge = self._ctx.core.bridge
        if bridge is None or getattr(self, "_hotspot_busy", False):
            return
        starting = self.hotspot_button.text() == "Start hotspot"
        self._hotspot_busy = True
        self.hotspot_button.setEnabled(False)
        self.hotspot_status.setText("Starting the hotspot…" if starting else "Stopping the hotspot…")

        def finish():
            self._hotspot_busy = False
            self.hotspot_button.setEnabled(True)

        def done(state: dict):
            finish()
            self._hotspot_known = True
            on = bool(state.get("is_ours"))
            self.hotspot_button.setText("Stop hotspot" if on else "Start hotspot")
            self.hotspot_status.setText(
                f"On · join Wi-Fi “{state['ssid']}” with password {state['passphrase']}" if on else "Off"
            )

        def failed(error: str):
            finish()
            self.hotspot_status.setText(error)

        self._background(bridge.hotspot.start if starting else bridge.hotspot.stop, done, failed)

    def _finish_bridge_change(self) -> None:
        self._bridge_busy = False
        self.bridge_button.setEnabled(True)
        self._refresh_bridge()

    def pair_phone(self) -> None:
        bridge = self._ctx.core.bridge
        if bridge is None or not bridge.is_running():
            return
        info = bridge.pairing.start()
        status = bridge.status()
        code = info["pairing_code"]
        where = "\n".join(f"http://{a}:{status.port}" for a in status.addresses) or f"port {status.port}"
        dialogs.notice(
            self,
            "Pair a phone",
            f"Code:  {code[:3]} {code[3:]}\n\nOpen the phone app, choose this computer at:\n{where}\nand enter the code. "
            "It works once and expires in 5 minutes.",
        )
        self._refresh_bridge()

    def revoke_device(self, device: dict) -> None:
        if not dialogs.confirm(
            self, "Revoke phone", f"Remove “{device['device_name']}”?",
            "It will need to be paired again before it can connect.", accept_text="Revoke", destructive=True,
        ):
            return
        self._ctx.core.bridge.pairing.revoke(device["device_id"])
        self._refresh_bridge()

    def _build_save_bar(self) -> None:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 10, 4, 4)
        row.setSpacing(12)
        self.error_label = WrapLabel("")
        self.error_label.setObjectName("settings_note")
        self.error_label.setStyleSheet(f"color: {tokens.DANGER};")
        row.addWidget(self.error_label, 1)
        self.discard_button = NeuButton("Discard", variant="pill")
        self.discard_button.setObjectName("settings_discard")
        self.discard_button.clicked.connect(self._load_values)
        row.addWidget(self.discard_button)
        self.save_button = NeuButton("Save changes", variant="primary")
        self.save_button.setObjectName("settings_save")
        self.save_button.clicked.connect(self.save)
        row.addWidget(self.save_button)

        self.save_bar = SlideSection(bar, expanded=False)
        self.save_bar.setObjectName("settings_save_bar")
        self._layout.addWidget(self.save_bar)

        self.saved_badge = SavedBadge()
        self._layout.addWidget(self.saved_badge, 0, Qt.AlignmentFlag.AlignRight)

    # ------------------------------------------------------------ Vaartaa import

    def _import_card(self) -> None:
        card = NeuSurface(radius=tokens.RADIUS_CARD, depth=tokens.DEPTH_LOW + 1)
        card.setObjectName("settings_card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(SectionHeader("memory", "Import from Vaartaa", level="panel"))

        note = WrapLabel(
            "Bring over chats, summaries, pinned facts, images and paired phones from a Vaartaa "
            "database (the file named “vcs” in Vaartaa's db folder). Your current chats are backed up first, "
            "and importing twice never duplicates anything."
        )
        note.setObjectName("settings_note")
        layout.addWidget(note)

        self.import_button = NeuButton("Import from Vaartaa…", variant="pill")
        self.import_button.setObjectName("import_vaartaa")
        self.import_button.clicked.connect(self.import_from_vaartaa)
        layout.addWidget(self.import_button, 0, Qt.AlignmentFlag.AlignLeft)
        self._layout.addWidget(card)

    def pick_vaartaa_db(self) -> Path | None:
        """The file picker (a seam for tests)."""
        name, _ = QFileDialog.getOpenFileName(self, "Choose Vaartaa's database (vcs)", "", "All files (*)")
        return Path(name) if name else None

    def import_from_vaartaa(self) -> None:
        if getattr(self, "_import_worker", None) is not None:
            return
        source = self.pick_vaartaa_db()
        if source is None:
            return
        core = self._ctx.core
        try:
            preview = vaartaa.scan(source, core.database)
        except ChuiError as error:
            dialogs.notice(self, "Can't import that", str(error))
            return

        new_chats = max(0, preview.chats - preview.already_imported)
        if new_chats == 0:
            dialogs.notice(self, "Nothing new to import", "Every chat in that database has already been imported.")
            return
        detail = (
            f"{new_chats} chats, {preview.messages} messages, {preview.attachments} images, "
            f"{preview.pins} pinned facts, {preview.devices} paired phones."
        )
        if not dialogs.confirm(self, "Import from Vaartaa", "Import these into Chui-Mui?", detail, accept_text="Import"):
            return

        self.import_button.setEnabled(False)
        worker = CallWorker(
            lambda: vaartaa.import_vaartaa(
                core.database, source, store=core.conversation.store, backups_dir=core.config.backups_dir
            )
        )
        worker.result.connect(self._import_done)
        worker.failed.connect(lambda error: dialogs.notice(self, "Import failed", f"Nothing was changed.\n\n{error}"))
        worker.done.connect(self._import_finished)
        self._import_worker = worker
        worker.start()

    def _import_done(self, report) -> None:
        self._ctx.events.chats_changed.emit()
        text = f"{report.chats} chats and {report.messages} messages imported."
        if report.warnings:
            text += f"\n\n{len(report.warnings)} items were skipped, for example: {report.warnings[0]}"
        dialogs.notice(self, "Import finished", text)

    def _import_finished(self) -> None:
        worker, self._import_worker = self._import_worker, None
        self.import_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()

    # ------------------------------------------------------------ values

    def activate(self, params: dict) -> None:
        if not self.is_dirty():
            self._load_values()
        self._refresh_backups()
        self._refresh_bridge()
        self._refresh_agent()
        self._refresh_ollama()
        if self._ctx.core.config.ollama_model or not self.f_ollama_model.options():
            self.refresh_models()

    def _load_values(self) -> None:
        self._loading = True
        values = self._store.values()
        self.f_user_name.set_text(values["user_name"])
        self.f_system_prompt.set_text(values["system_prompt"])
        self.f_ollama_base_url.set_text(values["ollama_base_url"])
        self.f_ollama_autostart.set_value("on" if values["ollama_autostart"] else "off")
        self.f_ollama_timeout.set_text(f"{values['ollama_timeout']:g}")
        self.f_ollama_temperature.set_text(f"{values['ollama_temperature']:g}")
        self.f_ollama_context_window.set_text(str(values["ollama_context_window"]))
        self.f_memory_mode.set_value(values["memory_mode"])
        self.f_memory_slots.set_value(str(values["memory_slots"]))
        self.f_agent_enabled.set_value("on" if values["agent_enabled"] else "off")
        self.f_agent_steps.set_value(str(values["agent_max_steps"]))
        self.f_agent_remember.set_value("on" if values["agent_remember_grants"] else "off")
        for key, field in self.f_budget.items():
            field.set_text(f"{values[key] * 100:g}")

        model = values["ollama_model"]
        options = self.f_ollama_model.options()
        if model and all(k != model for k, _ in options):
            options = [(model, model), *options]
        self.f_ollama_model.set_options(options or ([(model, model)] if model else []))
        self.f_ollama_model.set_value(model)

        self.error_label.setText("")
        self._loading = False
        self._update_window_hint()
        self._set_dirty_ui(False)

    def _collect(self) -> dict:
        values = {
            "user_name": self.f_user_name.text(),
            "system_prompt": self.f_system_prompt.text(),
            "ollama_base_url": self.f_ollama_base_url.text(),
            "ollama_model": self.f_ollama_model.value(),
            "ollama_autostart": self.f_ollama_autostart.value(),
            "ollama_timeout": self.f_ollama_timeout.text(),
            "ollama_temperature": self.f_ollama_temperature.text(),
            "ollama_context_window": self.f_ollama_context_window.text(),
            "memory_mode": self.f_memory_mode.value(),
            "memory_slots": self.f_memory_slots.value(),
            "agent_enabled": self.f_agent_enabled.value(),
            "agent_max_steps": self.f_agent_steps.value(),
            "agent_remember_grants": self.f_agent_remember.value(),
        }
        for key, field in self.f_budget.items():
            text = field.text().strip()
            try:
                values[key] = float(text) / 100
            except ValueError:
                values[key] = text          # the store reports it as "must be a number"
        return values

    def changes(self) -> dict:
        saved = self._store.values()
        changed = {}
        for key, raw in self._collect().items():
            try:
                clean = self._clean(key, raw)
            except SettingsError:
                changed[key] = raw          # invalid edits still count as unsaved changes
                continue
            if clean != saved[key] and not (isinstance(clean, float) and abs(clean - float(saved[key])) < 1e-9):
                changed[key] = raw
        return changed

    @staticmethod
    def _clean(key: str, raw):
        from app.core.settings_store import _clean
        return _clean(SPECS[key], raw)

    def is_dirty(self) -> bool:
        return bool(self.changes())

    def _on_edit(self) -> None:
        if self._loading:
            return
        self._update_window_hint()
        self.error_label.setText("")
        self._set_dirty_ui(self.is_dirty())

    def _set_dirty_ui(self, dirty: bool) -> None:
        if self.save_bar.is_expanded() != dirty:
            self.save_bar.set_expanded(dirty)

    def _update_window_hint(self) -> None:
        try:
            window = int(float(self.f_ollama_context_window.text()))
            ratios = Ratios.from_config(self._ctx.core.config)
            b = Budget.for_window(window, ratios)
            self.window_hint.setText(
                f"≈ summarises from {b.soft_limit:,} tokens · {b.reply_reserve:,} kept free for replies · "
                f"memory up to {b.summary_cap:,}"
            )
        except (ValueError, OverflowError):
            self.window_hint.setText("")

    def save(self) -> None:
        changes = self.changes()
        if not changes:
            self._set_dirty_ui(False)
            return
        try:
            self._store.update(changes)
        except SettingsError as error:
            self.error_label.setText(str(error))
            return
        core = self._ctx.core
        if {"ollama_base_url", "ollama_model"} & changes.keys():
            core.capabilities.invalidate()
        self._load_values()
        self.saved_badge.flash()
        self._ctx.events.settings_changed.emit()
        if {"agent_enabled"} & changes.keys():
            self._refresh_agent()
        if {"ollama_base_url", "ollama_model"} & changes.keys():
            self.refresh_models()

    def _restore_budget_defaults(self) -> None:
        defaults = self._store.defaults()
        for key, field in self.f_budget.items():
            field.set_text(f"{defaults[key] * 100:g}")
        self._on_edit()

    def _toggle_advanced(self) -> None:
        expanded = not self.advanced.is_expanded()
        self.advanced.set_expanded(expanded)
        self.advanced_toggle.setText("Advanced  ▴" if expanded else "Advanced  ▾")

    # ------------------------------------------------------------ open Ollama

    def _show_ollama_state(self, state) -> None:
        """One line that says what is going on, in a colour that matches."""
        version = f"Ollama {state.version}" if state.version else "Ollama"
        if state.kind == "running":
            text = f"Running · {version} · {len(state.models)} model{'s' if len(state.models) != 1 else ''} installed"
            color = tokens.TEXT_STRONG
        elif state.kind in ("no_models", "model_missing"):
            text = state.message if state.kind == "no_models" else f"Running · {version}. {state.message}"
            color = tokens.DANGER
        elif state.kind == "stopped":
            text = "Not running. Press Open Ollama."
            color = tokens.TEXT_STRONG
        else:
            text = state.message
            color = tokens.DANGER
        self.ollama_state_label.setText(text)
        self.ollama_state_label.setStyleSheet(f"color: {color};")
        self.open_ollama_button.setEnabled(not state.running)
        self.open_ollama_button.setText("Open Ollama")

    def _refresh_ollama(self) -> None:
        launcher = self._ctx.core.launcher
        if launcher is None or getattr(self, "_ollama_busy", False):
            return
        self._background(launcher.check, self._show_ollama_state, lambda e: self.ollama_state_label.setText(str(e)))

    def open_ollama(self) -> None:
        """Opens Ollama (if needed), shows the result, then fills the model list."""
        launcher = self._ctx.core.launcher
        if launcher is None or getattr(self, "_ollama_busy", False):
            return
        self._ollama_busy = True
        self.open_ollama_button.setEnabled(False)
        self.open_ollama_button.setText("Opening…")
        self.ollama_state_label.setStyleSheet("")
        self.ollama_state_label.setText("Opening Ollama…")

        def finish() -> None:
            self._ollama_busy = False

        def done(state) -> None:
            finish()
            self._show_ollama_state(state)
            if state.running:
                self.refresh_models()

        def failed(error: str) -> None:
            finish()
            self.open_ollama_button.setEnabled(True)
            self.open_ollama_button.setText("Open Ollama")
            self.ollama_state_label.setStyleSheet(f"color: {tokens.DANGER};")
            self.ollama_state_label.setText(error)

        self._background(launcher.open, done, failed)

    # ------------------------------------------------------------ Ollama (background)

    def _client(self):
        """A client for the endpoint as typed, without touching saved settings."""
        from app.services.ollama_client import OllamaClient
        draft = self._ctx.core.config.model_copy(update={"ollama_base_url": self.f_ollama_base_url.text().strip() or self._ctx.core.config.ollama_base_url})
        return OllamaClient(draft)

    def refresh_models(self) -> None:
        client = self._client()
        self._background(client.list_model_names, self._models_ready, lambda _e: self._models_ready(None))

    def _models_ready(self, names) -> None:
        current = self.f_ollama_model.value()
        if names is None:
            return                              # keep whatever is listed; the test button explains why
        options = [(n, n) for n in names]
        if current and all(k != current for k, _ in options):
            options.insert(0, (current, f"{current} (not installed)"))
        self.f_ollama_model.set_options(options)

    def test_connection(self) -> None:
        client = self._client()
        model = self.f_ollama_model.value()
        self.test_button.setEnabled(False)
        self.status_label.setText("Checking…")

        def probe():
            version = client.get_version()
            names = client.list_model_names()
            detail = ""
            if model:
                if model not in names:
                    return f"Connected to Ollama {version}, but “{model}” isn't installed. {len(names)} models available."
                from app.capabilities.model_capabilities import ModelCapabilitiesService
                try:
                    snap = ModelCapabilitiesService(client).get_model_snapshot(model, force_refresh=True)
                    mark = lambda ok: "yes" if ok else "no"  # noqa: E731
                    detail = f" · vision {mark(snap.supports_vision)}, thinking {mark(snap.supports_thinking)}, tools {mark(snap.supports_tools)}"
                except ChuiError:
                    detail = " · couldn't read the model's abilities"
            return f"Connected to Ollama {version} · {len(names)} models installed{detail}"

        self._background(probe, self._test_done, self._test_failed)

    def _test_done(self, text) -> None:
        self.test_button.setEnabled(True)
        self.status_label.setText(str(text))
        self._refresh_ollama()

    def _test_failed(self, error: str) -> None:
        self.test_button.setEnabled(True)
        self.status_label.setText(error)

    # ------------------------------------------------------------ storage

    def _refresh_backups(self) -> None:
        folder = self._ctx.core.config.backups_dir
        files = sorted(folder.glob("*.db")) if folder.is_dir() else []
        if files:
            self.backups_label.setText(f"{len(files)} backups · latest: {files[-1].name}")
        else:
            self.backups_label.setText("None yet. One is made before every upgrade and import.")

    def open_data_folder(self) -> None:
        folder = self._ctx.core.config.data_dir
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class SettingsModule(ChuiModule):
    id = "settings"
    label = "Settings"
    icon = "settings"
    order = 900
    summary = "Configure Chui-Mui."

    def create_page(self, ctx: ModuleContext) -> QWidget:
        return SettingsPage(ctx)
