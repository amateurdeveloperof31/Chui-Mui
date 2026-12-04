"""The tools the model sees: open apps, files and folders, print, read and change documents.

Looking is free. Opening and printing ask first (the agent's approval step),
and the question shows the real thing: the resolved file, the printer that
will actually be used, the copies.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from app.agent.folders import AllowedFolders
from app.agent.tools import Param, Risk, Tool, ToolError
from app.apps import documents, guard, policy, printing, values
from app.apps.catalog import AllowedApps
from app.apps.media_tools import media_tools
from app.apps.office import FileEngine, OfficeEngine, row_cells
from app.apps.office_tools import OFFICE_TIMEOUT, OfficeTools
from app.apps.system import Printer, SystemOps

PRINTER_CACHE_SECONDS = 30.0
PRINT_TIMEOUT = 300.0


class AppsService:
    def __init__(self, apps: AllowedApps, folders: AllowedFolders, ops: SystemOps, *, config=None,
                 engine: OfficeEngine | None = None, backup_dir: Path | None = None) -> None:
        self.apps = apps
        self.folders = folders
        self.ops = ops
        self.config = config
        self.engine = engine or FileEngine()
        self.backup_dir = Path(backup_dir) if backup_dir else Path(".") / "backups"
        self.ai = None   # AiTasks, set by the core context
        self.print_backend = printing.PrintBackend()
        self._printers: list[Printer] = []
        self._printers_at = 0.0

    # ------------------------------------------------------------ printers

    def printers(self, *, fresh: bool = False) -> list[Printer]:
        now = time.monotonic()
        if fresh or not self._printers or now - self._printers_at > PRINTER_CACHE_SECONDS:
            self._printers = self.ops.printers()
            self._printers_at = now
        return list(self._printers)

    def pick_printer(self, requested: str | None) -> Printer:
        """The printer a job will really use, or ToolError saying what's available."""
        found = self.printers()
        if not found:
            raise ToolError("No printers were found on this computer.")
        if not requested:
            default = next((p for p in found if p.is_default), None)
            if default is None:
                raise ToolError("There is no default printer. Choose one of: " + "; ".join(p.name for p in found))
            return default
        wanted = requested.strip().casefold()
        exact = [p for p in found if p.name.casefold() == wanted]
        if exact:
            return exact[0]
        partial = [p for p in found if wanted in p.name.casefold()]
        if len(partial) == 1:
            return partial[0]
        raise ToolError(f"No printer called '{requested}'. Available: " + "; ".join(p.name for p in found))

    # ------------------------------------------------------------ asking

    def relaxed(self, tool: Tool, args: dict) -> bool:
        """True when the person switched asking off for this kind of job."""
        if self.config is None or not tool.job:
            return False
        if not getattr(self.config, "apps_ask_all", True):
            return True
        return not getattr(self.config, f"apps_ask_{tool.job}", True)

    # ------------------------------------------------------------ tools

    def tools(self) -> list[Tool]:
        path_param = Param("string", "Full path, or just the name of the file, inside an allowed folder "
                                     "(find_files can find it first).")

        # -------------------------------------------------- apps

        def list_apps(_args: dict) -> str:
            names = self.apps.names()
            if not names:
                return "No apps are allowed yet. The person can add some on the Apps page."
            return "Allowed apps: " + ", ".join(names)

        def find_app(name: str):
            app = self.apps.find(name)
            if app is None:
                names = self.apps.names()
                raise ToolError(
                    f"'{name}' isn't on the allowed apps list, so it can't be used. Tell the person they can add it "
                    "on the Apps page. " + ("Allowed now: " + ", ".join(names) + "." if names else "No apps are allowed yet.")
                )
            policy.check_program(app.name, app.target)
            if not Path(app.target).is_file():
                raise ToolError(f"'{app.name}' can't be found where it was added. Add it again on the Apps page.")
            return app

        def open_app(args: dict) -> str:
            app = find_app(args["name"])
            self.ops.open_target(app.target)
            return f"Opened {app.name}."

        def open_app_summary(args: dict) -> str:
            app = self.apps.find(args.get("name", ""))
            return f"Open the app {app.name if app else args.get('name', '')}"

        # -------------------------------------------------- files and folders

        def file_for_opening(raw: str) -> Path:
            path = self.folders.resolve(raw)
            policy.check_openable(path)
            return path

        def open_file_check(args: dict) -> None:
            file_for_opening(args["path"])
            if args.get("app"):
                find_app(args["app"])

        def open_file(args: dict) -> str:
            path = file_for_opening(args["path"])
            if args.get("app"):
                app = find_app(args["app"])
                self.ops.open_with(app.target, str(path))
                return f"Opened {path} with {app.name}."
            self.ops.open_target(str(path))
            return f"Opened {path} with the app Windows uses for {path.suffix or 'it'} files."

        def open_file_summary(args: dict) -> str:
            try:
                where = str(self.folders.resolve(args.get("path", "")))
            except ToolError:
                where = str(args.get("path", ""))
            app = self.apps.find(args["app"]) if args.get("app") else None
            return f"Open {where}" + (f" with {app.name}" if app else (f" with {args['app']}" if args.get("app") else ""))

        def folder_for_opening(raw: str) -> Path:
            text = str(raw or "").strip().strip('"')
            candidate = Path(text)
            # A whole drive ("D:\") may be opened in Explorer: that shows it to the person,
            # it doesn't let Chui-Mui read anything there.
            drive = re.fullmatch(r"([A-Za-z])(?::[\\/]?| drive|:? drive)", text, flags=re.IGNORECASE)
            if drive:
                candidate = Path(drive.group(1).upper() + ":\\")
            if candidate.is_absolute() and candidate == Path(candidate.anchor):
                if not candidate.exists():
                    raise ToolError(f"There is no drive {candidate}.")
                return candidate
            path = self.folders.resolve(text, kind="folder")
            policy.check_not_system(path)
            if not path.is_dir():
                raise ToolError(f"{path} is a file, not a folder. Use open_file for files.")
            return path

        def open_folder(args: dict) -> str:
            path = folder_for_opening(args["path"])
            self.ops.open_target(str(path))
            return f"Opened {path} in File Explorer."

        def open_folder_summary(args: dict) -> str:
            try:
                return f"Open {folder_for_opening(args.get('path', ''))} in File Explorer"
            except ToolError:
                return f"Open the folder {args.get('path', '')}"

        # -------------------------------------------------- printing

        def list_printers(_args: dict) -> str:
            found = self.printers(fresh=True)
            if not found:
                return "No printers were found."
            return "Printers: " + "; ".join(p.name + (" (default)" if p.is_default else "") for p in found)

        def print_check(args: dict) -> int | None:
            path = self.folders.resolve(args["path"])
            policy.check_printable(path)
            settings = printing.settings_from(args)
            policy.check_copies(settings.copies)
            self.pick_printer(args.get("printer"))
            return printing.check(path, settings)

        def print_file(args: dict) -> str:
            path = self.folders.resolve(args["path"])
            policy.check_printable(path)
            settings = printing.settings_from(args)
            policy.check_copies(settings.copies)
            printer = self.pick_printer(args.get("printer"))
            printing.check(path, settings)
            return printing.run(path, printer.name, settings, self.print_backend, self.ops.print_file)

        def print_summary(args: dict) -> str:
            try:
                path = self.folders.resolve(args.get("path", ""))
            except ToolError:
                path = Path(str(args.get("path", "")))
            try:
                printer = self.pick_printer(args.get("printer")).name
            except ToolError:
                printer = args.get("printer") or "the default printer"
            try:
                settings = printing.settings_from(args)
                total = documents.page_count(path) if isinstance(path, Path) and path.is_file() else None
                pages = printing.pages_phrase(printing.parse_pages(settings.pages_text, total), total)
                plural = "copy" if settings.copies == 1 else "copies"
                return f"Print {pages} of {path} on {printer}, {settings.copies} {plural}: {settings.describe()}"
            except (ToolError, ValueError):
                return f"Print {path} on {printer}"

        # -------------------------------------------------- documents (read, change in place)

        def read_document(args: dict) -> str:
            path = self.folders.resolve(args["path"])
            policy.check_not_system(path)
            pages = printing.parse_pages(str(args.get("pages") or ""), documents.page_count(path)) if args.get("pages") else None
            return documents.read(path, self.engine, pages)

        def editable(raw: str, wanted: str) -> Path:
            path = self.folders.resolve(raw, kind="spreadsheet" if wanted == "excel" else "document")
            policy.check_not_system(path)
            if documents.kind(path) != wanted:
                raise ToolError(f"{path.name} isn't {'an Excel (.xlsx)' if wanted == 'excel' else 'a Word (.docx)'} file.")
            documents.check_editable(path, office=self.engine.can_pdf)
            return path

        def backup(path: Path) -> str:
            if self.config is not None and not getattr(self.config, "apps_keep_backups", True):
                return " No backup was kept (backups are switched off)."
            kept = guard.backup_file(path, self.backup_dir)
            return f" The previous version was saved as {kept.name} in the backups folder." if kept else ""

        def sheet_changes(args: dict) -> dict:
            placed = values.read_cells(args["cells"]) if args.get("cells") else {}
            if args.get("rows"):
                if not args.get("rows_start"):
                    raise ToolError("rows needs rows_start, the cell where the first row goes (like A12).")
                placed.update(row_cells(values.check_cell(args["rows_start"]), values.read_rows(args["rows"])))
            if not placed:
                raise ToolError("Give cells and/or rows to write.")
            return placed

        def edit_sheet_check(args: dict) -> None:
            editable(args["path"], "excel")
            sheet_changes(args)

        def edit_sheet(args: dict) -> str:
            path = editable(args["path"], "excel")
            placed = sheet_changes(args)
            kept = backup(path)
            sheet, now = self.engine.edit_workbook(path, args.get("sheet"), placed)
            shown = ", ".join(f"{ref} = {now[ref]!r}" for ref in list(now)[:12])
            wrong = [ref for ref, (value, is_formula) in placed.items()
                     if not is_formula and value is not None and str(now.get(ref)) != str(value)
                     and not (isinstance(value, (int, float)) and now.get(ref) == value)]
            check = (f" Read back: {shown}{' …' if len(now) > 12 else ''}." if not wrong else
                     f" Warning: after saving, {', '.join(wrong)} didn't hold what was written. Tell the person.")
            return f"Changed {path} itself (sheet '{sheet}', {len(placed)} cell(s)); no copy was made.{kept}{check}"

        def edit_sheet_summary(args: dict) -> str:
            try:
                path = self.folders.resolve(args.get("path", ""), kind="spreadsheet")
            except ToolError:
                path = args.get("path", "")
            try:
                placed = sheet_changes(args)
                refs = list(placed)
                what = ", ".join(f"{r} = {str(placed[r][0])[:30]}" for r in refs[:3]) + (f" and {len(refs) - 3} more" if len(refs) > 3 else "")
            except ToolError:
                what = "cells"
            return f"Change {path}: {what}"

        def edit_doc_changes(args: dict) -> dict[str, str]:
            data = values.parse_json(args["replace"], "replace")
            if not isinstance(data, dict) or not data:
                raise ToolError('replace must be a JSON object like {"old words": "new words"}.')
            out = {}
            for old, new in data.items():
                if not str(old) or len(str(old)) > values.MAX_TEXT or len(str(new)) > values.MAX_TEXT:
                    raise ToolError("Each text to replace must be 1 to 2000 characters.")
                out[str(old)] = str(new)
            return out

        def edit_doc_check(args: dict) -> None:
            path = editable(args["path"], "word")
            changes = edit_doc_changes(args)
            text = documents.read(path)
            missing = [old for old in changes if old not in text]
            if len(missing) == len(changes):
                raise ToolError(f"None of that text is in {path.name}: {', '.join(repr(m[:40]) for m in missing)}. "
                                "Read the document first and use its exact words.")

        def edit_doc(args: dict) -> str:
            path = editable(args["path"], "word")
            changes = edit_doc_changes(args)
            kept = backup(path)
            count = {"n": 0}

            def write(temp: Path) -> None:
                count["n"] = documents.replace_in_word(path, changes, temp)

            documents.safe_replace(path, write)
            after = documents.read(path)
            still = [old for old, new in changes.items() if old in after and old not in new]
            note = f" Not found, so not changed: {', '.join(repr(s[:40]) for s in still)}." if still else ""
            return f"Changed {path} itself: {count['n']} replacement(s); no copy was made.{kept}{note}"

        def edit_doc_summary(args: dict) -> str:
            try:
                path = self.folders.resolve(args.get("path", ""), kind="document")
                changes = edit_doc_changes(args)
                first = next(iter(changes.items()))
                more = f" and {len(changes) - 1} more change(s)" if len(changes) > 1 else ""
                return f"Change {path}: '{first[0][:30]}' → '{first[1][:30]}'{more}"
            except (ToolError, StopIteration):
                return f"Change the document {args.get('path', '')}"

        base = [
            Tool("list_apps", "List the apps Chui-Mui is allowed to open.", Risk.READ, list_apps,
                 summarise=lambda a: "List the allowed apps"),
            Tool("open_app", "Open one of the allowed apps by name. Only apps on the allowed list can be opened.",
                 Risk.CHANGE, open_app, {"name": Param("string", "The app's name, as listed by list_apps.")},
                 summarise=open_app_summary, job="open", check=lambda a: find_app(a["name"])),
            Tool("open_file", "Open a document, picture, PDF, song or video from an allowed folder. By default it opens "
                 "in the app Windows uses for that kind of file. Only if the person names an app (e.g. 'with VLC'), "
                 "pass it as app; it must be on the allowed apps list. Programs and scripts are never opened.",
                 Risk.CHANGE, open_file,
                 {"path": path_param,
                  "app": Param("string", "Only when the person named an app to use. An allowed app's name.", required=False)},
                 summarise=open_file_summary, job="open", check=open_file_check),
            Tool("open_folder", "Show a folder in File Explorer: an allowed folder (or one inside it), or a whole drive "
                 "such as D:\\ (opening a drive only shows it to the person).", Risk.CHANGE, open_folder,
                 {"path": Param("string", "A folder path, a folder name, or a drive like D:\\.")},
                 summarise=open_folder_summary, job="open", check=lambda a: folder_for_opening(a["path"])),
            Tool("list_printers", "List the printers on this computer and which one is the default.", Risk.READ, list_printers,
                 summarise=lambda a: "List the printers"),
            Tool("print_file", "Print a PDF, Word, Excel or PowerPoint file, text file or picture from an allowed folder. "
                 "Settings: pages, colour or grayscale, shrink to fit or fill the page, portrait/landscape/auto. "
                 "Leave a setting out unless the person asked for it (defaults: every page, colour, shrink to fit, "
                 "orientation as each page is shaped). In your answer, tell the person which settings were used.",
                 Risk.CHANGE, print_file,
                 {"path": path_param,
                  "printer": Param("string", "Printer name from list_printers. Leave out for the default.", required=False),
                  "copies": Param("integer", f"How many copies, 1 to {policy.MAX_COPIES}. Default 1.", required=False),
                  "pages": Param("string", "Only if asked: which pages, e.g. '2', '1-3', '1,3,5', 'last'.", required=False),
                  "color": Param("string", "Only if asked: 'color' or 'grayscale'.", required=False),
                  "fit": Param("string", "Only if asked: 'fit' (shrink to fit) or 'fill' (fill the page, may crop edges).", required=False),
                  "orientation": Param("string", "Only if asked: 'portrait', 'landscape' or 'auto'.", required=False)},
                 summarise=print_summary, job="print", check=print_check, timeout=PRINT_TIMEOUT),
            Tool("read_document", "Read what is in a Word, Excel, PDF or text file (and a PDF's page count and which "
                 "pages are landscape). Use it before changing, filling or printing parts of a file.", Risk.READ,
                 read_document,
                 {"path": path_param,
                  "pages": Param("string", "PDF only: which pages to read, e.g. '2' or '1-3'.", required=False)},
                 summarise=lambda a: f"Read {a.get('path', '')}", timeout=60),
            Tool("edit_spreadsheet", "Change cells in an existing Excel (.xlsx) file itself, when the person asks to "
                 "write into that file. Not a copy. A backup is kept first (unless switched off). For making a new "
                 "file from a template use fill_spreadsheet instead.", Risk.CHANGE, edit_sheet,
                 {"path": path_param,
                  "cells": Param("string", 'JSON object of cells, e.g. {"A2": "Banka", "B4": 120}.', required=False),
                  "rows": Param("string", 'JSON list of rows written from rows_start, e.g. [["Widget", 2, 10.5]].', required=False),
                  "rows_start": Param("string", "Cell where the first row goes, e.g. A12.", required=False),
                  "sheet": Param("string", "Sheet name. Default: the sheet that opens first.", required=False)},
                 summarise=edit_sheet_summary, job="edit", check=edit_sheet_check, timeout=OFFICE_TIMEOUT),
            Tool("edit_document", "Change text in an existing Word (.docx) file itself (body, tables, headers), when the "
                 "person asks to change that file. Not a copy. A backup is kept first (unless switched off). Read the "
                 "document first so you use its exact words.", Risk.CHANGE, edit_doc,
                 {"path": path_param,
                  "replace": Param("string", 'JSON object of exact old text -> new text, e.g. {"15 Nov": "15 Dec"}.')},
                 summarise=edit_doc_summary, job="edit", check=edit_doc_check, timeout=OFFICE_TIMEOUT),
        ]
        office = OfficeTools(self.folders, self.engine, self.backup_dir).tools()
        return base + office + media_tools(self.ops)
