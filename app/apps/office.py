"""Filling Excel and Word files from templates.

Two ways of doing it, tried in this order:
  * ``ComEngine``: drives the installed Microsoft Office (Windows). Formulas
    recalculate, and PDFs can be made.
  * ``FileEngine``: edits the files directly (openpyxl / python-docx). Works
    without Office; formulas recalculate when the file is next opened in
    Excel, and no PDF is made.
Both only ever write a *copy* of the template.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Protocol

from app.agent.tools import ToolError
from app.apps.values import MAX_TEXT

log = logging.getLogger("chui.apps")

EXCEL_TEMPLATE_SUFFIXES = {".xlsx", ".xltx"}
WORD_TEMPLATE_SUFFIXES = {".docx", ".dotx"}
PREVIEW_CELLS = 60
_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.\- ]{1,60}?)\s*\}\}")


class OfficeEngine(Protocol):
    name: str
    can_pdf: bool

    def inspect_workbook(self, path: Path) -> list[str]: ...
    def fill_workbook(self, template: Path, output: Path, sheet: str | None, cells: dict, rows: list[list] | None,
                      rows_at: str | None, pdf: Path | None) -> list[str]: ...
    def placeholders(self, path: Path) -> list[str]: ...
    def edit_workbook(self, path: Path, sheet: str | None, placed: dict) -> tuple[str, dict]: ...
    def fill_document(self, template: Path, output: Path, values: dict[str, str], pdf: Path | None) -> list[str]: ...


# ---------------------------------------------------------------- shared

def _split_ref(ref: str) -> tuple[str, int]:
    match = re.fullmatch(r"([A-Za-z]{1,3})([0-9]+)", ref)
    if not match:
        raise ToolError(f"'{ref}' is not a cell like A12.")
    return match.group(1).upper(), int(match.group(2))


def _column_number(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def _column_letters(number: int) -> str:
    out = ""
    while number:
        number, rest = divmod(number - 1, 26)
        out = chr(65 + rest) + out
    return out


def row_cells(start: str, rows: list[list]) -> dict[str, tuple]:
    """Where each value of a table lands, starting at ``start`` (like A12)."""
    letters, first_row = _split_ref(start)
    first_col = _column_number(letters)
    placed = {}
    for r, row in enumerate(rows):
        for c, item in enumerate(row):
            if item[0] is None:
                continue
            placed[f"{_column_letters(first_col + c)}{first_row + r}"] = item
    return placed


# ---------------------------------------------------------------- files only

class FileEngine:
    name = "file"
    can_pdf = False

    def inspect_workbook(self, path: Path) -> list[str]:
        import openpyxl

        book = openpyxl.load_workbook(path, data_only=False, read_only=False)
        lines = []
        try:
            for sheet in book.worksheets[:8]:
                lines.append(f"Sheet '{sheet.title}' ({sheet.dimensions})")
                shown = 0
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.value not in (None, ""):
                            lines.append(f"  {cell.coordinate}: {str(cell.value)[:80]}")
                            shown += 1
                            if shown >= PREVIEW_CELLS:
                                break
                    if shown >= PREVIEW_CELLS:
                        lines.append("  … (more cells not shown)")
                        break
        finally:
            book.close()
        return lines

    def fill_workbook(self, template, output, sheet, cells, rows, rows_at, pdf):
        import openpyxl

        book = openpyxl.load_workbook(template)
        try:
            if sheet:
                if sheet not in book.sheetnames:
                    raise ToolError(f"There is no sheet called '{sheet}'. Sheets: {', '.join(book.sheetnames)}.")
                target = book[sheet]
            else:
                target = book.active
            placed = dict(cells)
            if rows:
                placed.update(row_cells(rows_at or "A1", rows))
            for ref, (value, is_formula) in placed.items():
                cell = target[ref]
                cell.value = value
                if isinstance(value, str) and not is_formula:
                    cell.data_type = "s"
            book.calculation.fullCalcOnLoad = True
            book.save(output)
        finally:
            book.close()
        notes = [f"Wrote {len(placed)} cells on '{target.title}'."]
        notes.append("Totals and formulas update when the file is opened in Excel.")
        return notes

    def edit_workbook(self, path: Path, sheet: str | None, placed: dict) -> tuple[str, dict]:
        """Write cells into the workbook itself. Returns (sheet name, what each cell now holds)."""
        import openpyxl

        from app.apps.documents import safe_replace

        book = openpyxl.load_workbook(path)
        try:
            target = _pick_sheet(book, sheet)
            for ref, (value, is_formula) in placed.items():
                cell = target[ref]
                cell.value = value
                if isinstance(value, str) and not is_formula:
                    cell.data_type = "s"
            book.calculation.fullCalcOnLoad = True
            safe_replace(path, lambda temp: book.save(temp))
            name = target.title
        finally:
            book.close()
        # Read it back from disk: what is really there now.
        check = openpyxl.load_workbook(path)
        try:
            ws = check[name]
            now = {ref: ws[ref].value for ref in placed}
        finally:
            check.close()
        return name, now

    def placeholders(self, path: Path) -> list[str]:
        import docx

        found: list[str] = []
        document = docx.Document(path)
        for paragraph in _all_paragraphs(document):
            for name in _PLACEHOLDER.findall(paragraph.text):
                if name not in found:
                    found.append(name)
        return found

    def fill_document(self, template, output, values, pdf):
        import docx

        document = docx.Document(template)
        replaced = 0
        for paragraph in _all_paragraphs(document):
            replaced += _fill_paragraph(paragraph, values)
        document.save(output)
        return [f"Filled {replaced} placeholder(s)."]


def _pick_sheet(book, sheet: str | None):
    if not sheet:
        return book.active
    names = list(book.sheetnames)
    for name in names:
        if name.casefold() == sheet.strip().casefold():
            return book[name]
    raise ToolError(f"There is no sheet called '{sheet}'. Sheets: {', '.join(names)}.")


def _all_paragraphs(document):
    yield from document.paragraphs
    for table in document.tables:
        yield from _table_paragraphs(table)
    for section in document.sections:
        for part in (section.header, section.footer):
            yield from part.paragraphs
            for table in part.tables:
                yield from _table_paragraphs(table)


def _table_paragraphs(table):
    for row in table.rows:
        for cell in row.cells:
            yield from cell.paragraphs
            for inner in cell.tables:
                yield from _table_paragraphs(inner)


def _fill_paragraph(paragraph, values: dict[str, str]) -> int:
    text = paragraph.text
    if "{{" not in text:
        return 0
    count = 0

    def swap(match):
        nonlocal count
        key = match.group(1).strip()
        if key in values:
            count += 1
            return values[key]
        return match.group(0)

    new = _PLACEHOLDER.sub(swap, text)
    if new == text:
        return 0
    # Keep the first run's look; put the whole new text in it (placeholders are
    # often split across runs by Word, so working run by run would miss them).
    runs = paragraph.runs
    if not runs:
        return 0
    runs[0].text = new
    for extra in runs[1:]:
        extra.text = ""
    return count


# ---------------------------------------------------------------- Microsoft Office

class ComEngine(FileEngine):
    """Uses the installed Excel / Word. Falls back to the file engine for what Office isn't needed for."""

    name = "office"
    can_pdf = True

    def fill_workbook(self, template, output, sheet, cells, rows, rows_at, pdf):
        import pythoncom
        import win32com.client

        placed = dict(cells)
        if rows:
            placed.update(row_cells(rows_at or "A1", rows))
        pythoncom.CoInitialize()
        app = book = None
        try:
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            app.AutomationSecurity = 3  # never run macros in a file we open
            book = app.Workbooks.Open(str(template))
            if sheet:
                names = [ws.Name for ws in book.Worksheets]
                if sheet not in names:
                    raise ToolError(f"There is no sheet called '{sheet}'. Sheets: {', '.join(names)}.")
                target = book.Worksheets(sheet)
            else:
                target = book.ActiveSheet
            for ref, (value, is_formula) in placed.items():
                cell = target.Range(ref)
                if isinstance(value, str) and not is_formula:
                    cell.NumberFormat = "@"
                cell.Value = value if not is_formula else None
                if is_formula:
                    cell.Formula = value
            app.Calculate()
            book.SaveAs(str(output), 51)  # xlOpenXMLWorkbook
            notes = [f"Wrote {len(placed)} cells on '{target.Name}' in Excel and recalculated."]
            if pdf is not None:
                target.ExportAsFixedFormat(0, str(pdf))
                notes.append(f"Saved a PDF as {pdf.name}.")
            return notes
        except ToolError:
            raise
        except Exception as error:  # noqa: BLE001 - COM raises many kinds
            raise ToolError(f"Excel couldn't do that: {error}") from error
        finally:
            _close(book, app)
            pythoncom.CoUninitialize()

    def edit_workbook(self, path: Path, sheet: str | None, placed: dict) -> tuple[str, dict]:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        app = book = None
        try:
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            app.AutomationSecurity = 3
            book = app.Workbooks.Open(str(path), UpdateLinks=0, ReadOnly=False)
            if book.ReadOnly:
                raise ToolError(f"{path.name} opened read-only (it may be open elsewhere), so it wasn't changed.")
            if sheet:
                names = [ws.Name for ws in book.Worksheets]
                match = next((n for n in names if n.casefold() == sheet.strip().casefold()), None)
                if match is None:
                    raise ToolError(f"There is no sheet called '{sheet}'. Sheets: {', '.join(names)}.")
                target = book.Worksheets(match)
            else:
                target = book.ActiveSheet
            for ref, (value, is_formula) in placed.items():
                cell = target.Range(ref)
                if is_formula:
                    cell.Formula = value
                else:
                    if isinstance(value, str) and re.fullmatch(r"[\d\s.,/:+-]+", value):
                        cell.NumberFormat = "@"      # keep '1-2' as text, not a date
                    cell.Value = value
            app.Calculate()
            book.Save()
            now = {ref: target.Range(ref).Value for ref in placed}
            return str(target.Name), now
        except ToolError:
            raise
        except Exception as error:  # noqa: BLE001
            raise ToolError(f"Excel couldn't change the file: {error}") from error
        finally:
            _close(book, app)
            pythoncom.CoUninitialize()

    def fill_document(self, template, output, values, pdf):
        notes = FileEngine.fill_document(self, template, output, values, None)
        if pdf is None:
            return notes
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        app = doc = None
        try:
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            app.AutomationSecurity = 3
            doc = app.Documents.Open(str(output), ReadOnly=True)
            doc.ExportAsFixedFormat(str(pdf), 17)  # wdExportFormatPDF
            notes.append(f"Saved a PDF as {pdf.name}.")
            return notes
        except Exception as error:  # noqa: BLE001
            notes.append(f"The document was saved, but Word couldn't make the PDF: {error}")
            return notes
        finally:
            try:
                if doc is not None:
                    doc.Close(False)
                if app is not None:
                    app.Quit()
            except Exception:  # noqa: BLE001
                pass
            pythoncom.CoUninitialize()


def _close(book, app) -> None:
    try:
        if book is not None:
            book.Close(False)
    except Exception:  # noqa: BLE001
        pass
    try:
        if app is not None:
            app.Quit()
    except Exception:  # noqa: BLE001
        pass


def office_installed() -> bool:
    """Is Microsoft Office there to drive? (Windows only.)"""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        for name in ("Excel.Application", "Word.Application"):
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, name))
                return True
            except OSError:
                continue
    except ImportError:
        pass
    return False


def default_engine() -> OfficeEngine:
    if office_installed():
        try:
            import pythoncom  # noqa: F401
            import win32com.client  # noqa: F401

            return ComEngine()
        except ImportError:
            log.info("Office is installed but pywin32 isn't; filing documents directly instead.")
    return FileEngine()

