"""Apps: what Chui-Mui may open and print, and what it has done.

The tools themselves live in ``app/apps``; this page is where the person
decides what is allowed and sees what happened. Asking before acting is done
by the agent, in the chat, every time.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.errors import ChuiError
from app.core.settings_store import SettingsError
from modules.base import ChuiModule, ModuleContext, ModulePage
from ui.components import dialogs
from ui.components.animated_rows import AnimatedRows
from ui.components.page_scroll import PageScroll
from ui.components.section_header import SectionHeader
from ui.components.form_controls import SelectField, TextArea, TextField, form_row
from ui.components.surfaces import NeuButton, NeuSurface
from ui.shell.stop_hotkey import LABEL as STOP_KEY
from ui.components.wrap_label import WrapLabel
from ui.styles import tokens
from ui.workers.engine_worker import CallWorker


class AppsPage(ModulePage):
    def __init__(self, ctx: ModuleContext) -> None:
        super().__init__()
        self.setObjectName("apps_page")
        self._ctx = ctx
        self._apps = ctx.core.apps
        self._workers: set[CallWorker] = set()
        self._first_show = True

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll()
        outer.addWidget(self.scroll)
        self._layout = self.scroll.content_layout
        self._layout.setSpacing(6)

        title = QLabel("Apps")
        title.setObjectName("page_title")
        subtitle = WrapLabel(
            "Decide which apps and folders Chui-Mui may use on this computer. "
            "Chui-Mui asks before each job unless you say otherwise below."
        )
        subtitle.setObjectName("page_subtitle")
        self._layout.addWidget(title)
        self._layout.addWidget(subtitle)
        self._layout.addSpacing(8)

        self._build_status()
        self._build_folders()
        self._build_allowed_apps()
        self._build_printers()
        self._build_asking()
        self._build_documents()
        self._build_ai_tools()
        self._build_activity()
        self._layout.addStretch(1)

    # ------------------------------------------------------------ pieces

    def _card(self, icon: str, title: str) -> QVBoxLayout:
        card = NeuSurface(radius=tokens.RADIUS_CARD, depth=tokens.DEPTH_LOW + 1)
        card.setObjectName("apps_card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(8)
        layout.addWidget(SectionHeader(icon, title, level="panel"))
        self._layout.addWidget(card)
        return layout

    def _hint(self, text: str) -> WrapLabel:
        label = WrapLabel(text)
        label.setObjectName("settings_note")
        return label

    def _background(self, function, on_result=None, on_error=None) -> None:
        worker = CallWorker(function)
        if on_result is not None:
            worker.result.connect(on_result)
        if on_error is not None:
            worker.failed.connect(on_error)
        worker.done.connect(lambda w=worker: (self._workers.discard(w), w.deleteLater()))
        self._workers.add(worker)
        worker.start()

    def _build_status(self) -> None:
        layout = self._card("info", "Status")
        self.status = WrapLabel("Checking…")
        self.status.setObjectName("settings_value")
        layout.addWidget(self.status)
        self.status_button = NeuButton("Open Settings", variant="pill")
        self.status_button.setObjectName("apps_open_settings")
        self.status_button.clicked.connect(self._status_action)
        self._status_turns_on = False
        layout.addWidget(self.status_button, 0)

    def _status_action(self) -> None:
        if self._status_turns_on:
            try:
                self._ctx.core.settings.update({"agent_enabled": True})
            except SettingsError as error:
                dialogs.notice(self, "Couldn't turn it on", str(error))
            self.check_status()
        else:
            self._ctx.navigator.go("settings")

    def _build_allowed_apps(self) -> None:
        layout = self._card("apps", "Allowed apps")
        layout.addWidget(self._hint("Chui-Mui can only open apps on this list."))
        self.app_rows = AnimatedRows()
        layout.addWidget(self.app_rows)
        self.apps_empty = self._hint("None yet. Add the apps you want Chui-Mui to be able to open.")
        layout.addWidget(self.apps_empty)
        self.add_app_button = NeuButton("Add app…", icon="plus", variant="pill")
        self.add_app_button.setObjectName("apps_add_app")
        self.add_app_button.clicked.connect(self.add_app)
        layout.addWidget(self.add_app_button, 0)

    def _build_printers(self) -> None:
        layout = self._card("files", "Printers")
        layout.addWidget(self._hint("Chui-Mui prints on the default printer unless you ask for another."))
        self.printer_rows = AnimatedRows()
        layout.addWidget(self.printer_rows)
        self.printers_note = self._hint("")
        layout.addWidget(self.printers_note)
        self.refresh_printers_button = NeuButton("Refresh", variant="pill")
        self.refresh_printers_button.setObjectName("apps_refresh_printers")
        self.refresh_printers_button.clicked.connect(lambda: self.load_printers(fresh=True))
        layout.addWidget(self.refresh_printers_button, 0)

    def _build_folders(self) -> None:
        layout = self._card("files", "Allowed folders")
        layout.addWidget(self._hint(
            "Chui-Mui can only find, open, read, change or print files inside these folders (and the folders in them)."
        ))
        self.folder_rows = AnimatedRows()
        layout.addWidget(self.folder_rows)
        self.folders_note = self._hint("")
        layout.addWidget(self.folders_note)
        self.add_folder_button = NeuButton("Add folder…", icon="plus", variant="pill")
        self.add_folder_button.setObjectName("apps_add_folder")
        self.add_folder_button.clicked.connect(self.add_folder)
        layout.addWidget(self.add_folder_button, 0)

    def _folder_row(self, folder: str) -> QWidget:
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        label = WrapLabel(folder)
        label.setObjectName("settings_value")
        rl.addWidget(label, 1)
        remove = NeuButton("Remove", variant="pill")
        remove.setObjectName("apps_remove_folder")
        remove.clicked.connect(lambda _=False, f=folder: self.remove_folder(f))
        rl.addWidget(remove)
        return row

    def add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Allow a folder")
        if not folder:
            return
        try:
            self._ctx.core.agent.folders.add(folder)
        except ChuiError as error:
            dialogs.notice(self, "Can't allow that folder", str(error))
            return
        self.refresh()

    def remove_folder(self, folder: str) -> None:
        if dialogs.confirm(self, "Remove this folder?", f"Chui-Mui will no longer be able to reach {folder}.",
                           accept_text="Remove", destructive=True):
            self._ctx.core.agent.folders.remove(folder)
            self.refresh()

    ASK_ROWS = [
        ("apps_ask_all", "Ask before every job", "Turn off to let the kinds below run without asking."),
        ("apps_ask_open", "Opening apps and files", ""),
        ("apps_ask_print", "Printing", ""),
        ("apps_ask_office", "Creating documents", "New Excel and Word files made from your templates."),
        ("apps_ask_edit", "Editing files", "Changing an existing Excel or Word file itself."),
        ("apps_ask_media", "Media control", "Play, pause, volume and Spotify links."),
    ]

    def _build_asking(self) -> None:
        layout = self._card("bell", "Asking first")
        layout.addWidget(self._hint(
            "Chui-Mui asks before each job by default. Replacing a file that already exists, sending anything "
            "off this computer, payments, and password managers or banking always ask, whatever you set here."
        ))
        self.ask_fields: dict[str, SelectField] = {}
        for key, label, hint in self.ASK_ROWS:
            field = SelectField([("on", "Ask"), ("off", "Don't ask")])
            field.setObjectName(f"apps_{key}")
            field.changed.connect(lambda k=key, f=field: self._ask_changed(k, f))
            self.ask_fields[key] = field
            layout.addWidget(form_row(label, field, hint))
        self.backups_field = SelectField([("on", "Keep"), ("off", "Don't keep")])
        self.backups_field.setObjectName("apps_apps_keep_backups")
        self.backups_field.changed.connect(lambda: self._ask_changed("apps_keep_backups", self.backups_field))
        layout.addWidget(form_row("Backups before changing files", self.backups_field,
                                  "A copy of the old version goes to the backups folder in your data folder."))
        layout.addWidget(self._hint(f"To stop a job at any time: the Stop button in the chat, or {STOP_KEY} from any window (Windows)."))

    def _ask_changed(self, key: str, field: SelectField) -> None:
        try:
            self._ctx.core.settings.update({key: field.value() == "on"})
        except SettingsError as error:
            dialogs.notice(self, "Couldn't save that", str(error))
        self._sync_asking()

    def _sync_asking(self) -> None:
        config = self._ctx.core.config
        for key, field in self.ask_fields.items():
            field.set_value("on" if getattr(config, key) else "off")
            if key != "apps_ask_all":
                field.setEnabled(bool(config.apps_ask_all))
        self.backups_field.set_value("on" if config.apps_keep_backups else "off")

    def _build_documents(self) -> None:
        layout = self._card("notes", "Excel and Word")
        self.documents_note = self._hint("")
        layout.addWidget(self.documents_note)

    def _build_ai_tools(self) -> None:
        layout = self._card("sparkle", "AI tools")
        layout.addWidget(self._hint("Small jobs on your local model. Nothing here is saved to a chat."))
        self.ai_task = SelectField([])
        self.ai_task.setObjectName("apps_ai_task")
        self.ai_task.changed.connect(self._ai_task_changed)
        layout.addWidget(form_row("Task", self.ai_task))
        self.ai_option = TextField("")
        self.ai_option.setObjectName("apps_ai_option")
        self.ai_option_row = form_row("Option", self.ai_option)
        layout.addWidget(self.ai_option_row)
        self.ai_input = TextArea("Paste or type the text to work on…", 120)
        self.ai_input.setObjectName("apps_ai_input")
        layout.addWidget(self.ai_input)
        buttons = QHBoxLayout()
        self.ai_run = NeuButton("Run", icon="sparkle", variant="primary")
        self.ai_run.setObjectName("apps_ai_run")
        self.ai_run.clicked.connect(self.run_ai)
        self.ai_copy = NeuButton("Copy result", variant="pill")
        self.ai_copy.setObjectName("apps_ai_copy")
        self.ai_copy.clicked.connect(self.copy_ai)
        self.ai_save = NeuButton("Save as template…", variant="pill")
        self.ai_save.setObjectName("apps_ai_save_template")
        self.ai_save.clicked.connect(self.add_template)
        self.ai_remove = NeuButton("Remove template", variant="pill")
        self.ai_remove.setObjectName("apps_ai_remove_template")
        self.ai_remove.clicked.connect(self.remove_template)
        for b in (self.ai_run, self.ai_copy, self.ai_save, self.ai_remove):
            buttons.addWidget(b)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.ai_status = self._hint("")
        layout.addWidget(self.ai_status)
        self.ai_output = TextArea("The result appears here.", 150)
        self.ai_output.setObjectName("apps_ai_output")
        self.ai_output.edit.setReadOnly(True)
        layout.addWidget(self.ai_output)

    def _ai_options(self) -> list[tuple[str, str]]:
        ai = self._apps.ai
        return [(t.key, t.label) for t in ai.tasks()] if ai is not None else []

    def _ai_task_changed(self) -> None:
        task = self._apps.ai.get(self.ai_task.value()) if self._apps.ai is not None else None
        has_option = bool(task and task.option_label)
        self.ai_option_row.setVisible(has_option)
        if has_option:
            self.ai_option.set_text(task.option_default)
            self.ai_option.edit.setPlaceholderText(task.option_label)
        self.ai_remove.setVisible(bool(task and not task.builtin))

    def run_ai(self) -> None:
        ai = self._apps.ai
        if ai is None:
            return
        key, text, option = self.ai_task.value(), self.ai_input.text(), self.ai_option.text()
        self.ai_run.setEnabled(False)
        self.ai_status.setText("Working…")
        self.ai_status.setVisible(True)

        def done(result: str) -> None:
            self.ai_output.set_text(result)
            self.ai_status.setVisible(False)
            self.ai_run.setEnabled(True)

        def failed(message: str) -> None:
            self.ai_status.setText(message or "That didn't work.")
            self.ai_run.setEnabled(True)

        self._background(lambda: ai.run(key, text, option), done, failed)

    def copy_ai(self) -> None:
        QGuiApplication.clipboard().setText(self.ai_output.text())

    def add_template(self) -> None:
        ai = self._apps.ai
        if ai is None:
            return
        name, ok = dialogs.ask_text(self, "Name this template", "A short name for it", "", accept_text="Next")
        if not ok:
            return
        prompt, ok = dialogs.ask_text(self, "What should it do?", "Write the instruction. Put {text} where the text goes.",
                                      "Turn {text} into ", accept_text="Save")
        if not ok:
            return
        try:
            task = ai.add_template(name, prompt)
        except ChuiError as error:
            dialogs.notice(self, "Can't save that template", str(error))
            return
        self.ai_task.set_options(self._ai_options())
        self.ai_task.set_value(task.key)
        self._ai_task_changed()

    def remove_template(self) -> None:
        ai = self._apps.ai
        task = ai.get(self.ai_task.value()) if ai is not None else None
        if task is None or task.builtin:
            return
        if dialogs.confirm(self, "Remove this template?", f"'{task.label}' will be deleted.", accept_text="Remove", destructive=True):
            ai.remove_template(task.key)
            self.ai_task.set_options(self._ai_options())
            self.ai_task.set_value("rewrite")
            self._ai_task_changed()

    def _build_activity(self) -> None:
        layout = self._card("bolt", "What Chui-Mui did")
        self.activity_rows = AnimatedRows()
        layout.addWidget(self.activity_rows)
        self.activity_empty = self._hint("Nothing yet.")
        layout.addWidget(self.activity_empty)

    # ------------------------------------------------------------ rows

    def _app_row(self, name: str, target: str) -> QWidget:
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        text = QVBoxLayout()
        text.setSpacing(0)
        title = QLabel(name)
        title.setObjectName("settings_value")
        where = QLabel(Path(target).name)
        where.setObjectName("settings_note")
        text.addWidget(title)
        text.addWidget(where)
        rl.addLayout(text, 1)
        remove = NeuButton("Remove", variant="pill")
        remove.setObjectName("apps_remove_app")
        remove.clicked.connect(lambda _=False, n=name: self.remove_app(n))
        rl.addWidget(remove)
        return row

    def _text_row(self, text: str, hint: str = "") -> QWidget:
        row = QWidget()
        rl = QVBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        main = WrapLabel(text)
        main.setObjectName("settings_value")
        rl.addWidget(main)
        if hint:
            sub = WrapLabel(hint)
            sub.setObjectName("settings_note")
            rl.addWidget(sub)
        return row

    # ------------------------------------------------------------ actions

    def add_app(self) -> None:
        start = self._apps.ops.start_menu_folder() or str(Path.home())
        target, _ = QFileDialog.getOpenFileName(
            self, "Choose an app (its Start Menu shortcut or .exe)", start, "Apps (*.lnk *.exe)"
        )
        if not target:
            return
        name, ok = dialogs.ask_text(self, "Name this app", "What should Chui-Mui call it?", Path(target).stem, accept_text="Allow")
        if not ok:
            return
        try:
            self._apps.apps.add(name, target)
        except ChuiError as error:
            dialogs.notice(self, "Can't allow that app", str(error))
            return
        self.refresh()

    def remove_app(self, name: str) -> None:
        if dialogs.confirm(self, "Remove this app?", f"Chui-Mui will no longer be able to open {name}.", accept_text="Remove", destructive=True):
            self._apps.apps.remove(name)
            self.refresh()

    # ------------------------------------------------------------ data

    def activate(self, params: dict) -> None:
        self.refresh(animate=self._first_show)
        self._first_show = False
        self.load_printers()

    def refresh(self, animate: bool = True) -> None:
        self._sync_asking()
        engine = self._apps.engine
        self.documents_note.setText(
            "Using Microsoft Office on this computer: formulas recalculate and PDFs can be saved."
            if engine.can_pdf else
            "Working on the files directly. It works without Office; formulas update when you open the file in Excel, "
            "and PDF copies need Microsoft Office."
        )
        if self._apps.ai is not None:
            current = self.ai_task.value() or "rewrite"
            self.ai_task.set_options(self._ai_options())
            self.ai_task.set_value(current if self._apps.ai.get(current) else "rewrite")
            self._ai_task_changed()
        agent = self._ctx.core.agent
        self.check_status()

        apps = self._apps.apps.list()
        self.app_rows.set_rows([(a.name, self._app_row(a.name, a.target)) for a in apps], animate=animate)
        self.apps_empty.setVisible(not apps)

        folders = agent.folders.list() if agent is not None else []
        self.folder_rows.set_rows([(f, self._folder_row(f)) for f in folders], animate=animate)
        self.folders_note.setText("None yet. Chui-Mui can't reach any files until you add one.")
        self.folders_note.setVisible(not folders)

        rows = [r for r in self._ctx.core.activity.recent(80) if str(r["kind"]) == "cpu"][:8]
        self.activity_rows.set_rows(
            [(f"a{r['id']}", self._text_row(str(r["title"]), str(r["detail"]))) for r in rows], animate=animate
        )
        self.activity_empty.setVisible(not rows)

    def check_status(self) -> None:
        """Ask live whether the agent is usable. The answer comes from Ollama, so it
        is fetched in the background and the page never waits for it."""
        agent = self._ctx.core.agent
        if agent is None:
            self._show_status((False, "The agent isn't available."))
            return
        self._status_token = getattr(self, "_status_token", 0) + 1
        token = self._status_token
        if not self.status.text():
            self.status.setText("Checking…")
        self._background(
            agent.readiness,
            lambda result, t=token: t == self._status_token and self._show_status(result),
            lambda message, t=token: t == self._status_token and self._show_status((False, message or "Couldn't check the model.")),
        )

    def _show_status(self, result) -> None:
        ready, why = result
        self.status.setText("Ready. Chui-Mui can use these apps and folders in chat." if ready else why)
        self._status_turns_on = (not ready) and not self._ctx.core.config.agent_enabled
        self.status_button.setText("Turn the agent on" if self._status_turns_on else "Open Settings")
        self.status_button.setVisible(not ready)

    def load_printers(self, fresh: bool = False) -> None:
        self.printers_note.setText("Looking for printers…")
        self._background(lambda: self._apps.printers(fresh=fresh), self._show_printers, self._printers_failed)

    def _show_printers(self, printers) -> None:
        self.printer_rows.set_rows(
            [(p.name, self._text_row(p.name, "Default" if p.is_default else "")) for p in printers], animate=True
        )
        self.printers_note.setText("" if printers else "No printers were found.")
        self.printers_note.setVisible(not printers)

    def _printers_failed(self, message: str) -> None:
        self.printers_note.setText(message or "Couldn't ask Windows for the printers.")
        self.printers_note.setVisible(True)


class AppsModule(ChuiModule):
    id = "apps"
    label = "Apps"
    icon = "apps"
    order = 40
    status = "ready"
    summary = "Open apps, print, fill Excel and Word templates, control media and run small AI jobs, with your say-so first."

    def create_page(self, ctx: ModuleContext) -> QWidget:
        return AppsPage(ctx)
