"""Turning Word, Excel and PowerPoint files into PDF, so they can be printed
with real page choices and settings.

Word files don't store pages: page 2 only exists once Word (or LibreOffice)
has laid the text out. So printing them goes through one of those first:
Microsoft Office if it is installed, otherwise LibreOffice. With neither, it
can't be done, and the caller says so.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from app.agent.tools import ToolError
from app.apps.office import office_installed

log = logging.getLogger("chui.apps")

CONVERT_TIMEOUT = 120
WORD_TYPES = {".docx", ".doc", ".rtf", ".odt", ".txt"}
EXCEL_TYPES = {".xlsx", ".xls", ".ods", ".csv"}
SLIDE_TYPES = {".pptx", ".ppt", ".odp"}


def find_libreoffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                candidate = Path(base) / "LibreOffice" / "program" / "soffice.exe"
                if candidate.is_file():
                    return str(candidate)
    return None


def _has_pywin32() -> bool:
    try:
        import pythoncom  # noqa: F401
        import win32com.client  # noqa: F401
    except ImportError:
        return False
    return True


def available() -> str | None:
    """'office', 'libreoffice', or None."""
    if office_installed() and _has_pywin32():
        return "office"
    if find_libreoffice():
        return "libreoffice"
    return None


def to_pdf(source: Path, out_dir: Path) -> Path:
    """A PDF made from ``source`` inside ``out_dir``. ``source`` is only read."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (source.stem + ".pdf")
    how = available()
    if how == "office":
        try:
            _with_office(source, target)
            return target
        except ToolError:
            if not find_libreoffice():
                raise
            log.info("Office couldn't convert %s; trying LibreOffice", source.name)
    if find_libreoffice():
        return _with_libreoffice(source, out_dir)
    raise ToolError(
        "To print a Word, Excel or PowerPoint file with page or layout choices, Microsoft Office or LibreOffice "
        "has to be on this computer, and neither was found."
    )


def _with_office(source: Path, target: Path) -> None:
    import pythoncom
    import win32com.client

    suffix = source.suffix.lower()
    pythoncom.CoInitialize()
    app = doc = None
    try:
        if suffix in EXCEL_TYPES:
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            app.AutomationSecurity = 3
            doc = app.Workbooks.Open(str(source), UpdateLinks=0, ReadOnly=True)
            doc.ExportAsFixedFormat(0, str(target))
            doc.Close(False)
        elif suffix in SLIDE_TYPES:
            app = win32com.client.DispatchEx("PowerPoint.Application")
            app.AutomationSecurity = 3
            doc = app.Presentations.Open(str(source), ReadOnly=True, WithWindow=False)
            doc.SaveAs(str(target), 32)  # ppSaveAsPDF
            doc.Close()
        else:
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            app.AutomationSecurity = 3
            doc = app.Documents.Open(str(source), ReadOnly=True, AddToRecentFiles=False)
            doc.ExportAsFixedFormat(str(target), 17)  # wdExportFormatPDF
            doc.Close(False)
        doc = None
    except Exception as error:  # noqa: BLE001 - COM raises many kinds
        raise ToolError(f"Office couldn't turn {source.name} into a PDF: {error}") from error
    finally:
        try:
            if app is not None:
                app.Quit()
        except Exception:  # noqa: BLE001
            pass
        pythoncom.CoUninitialize()
    if not target.is_file():
        raise ToolError(f"Office didn't produce a PDF for {source.name}.")


def _with_libreoffice(source: Path, out_dir: Path) -> Path:
    soffice = find_libreoffice()
    if not soffice:
        raise ToolError("LibreOffice wasn't found.")
    profile = out_dir / "lo-profile"
    command = [
        soffice, f"-env:UserInstallation={profile.resolve().as_uri()}",
        "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(out_dir), str(source),
    ]
    try:
        subprocess.run(command, capture_output=True, timeout=CONVERT_TIMEOUT, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as error:
        raise ToolError(f"LibreOffice couldn't turn {source.name} into a PDF: {error}") from error
    target = out_dir / (source.stem + ".pdf")
    if not target.is_file():
        raise ToolError(f"LibreOffice didn't produce a PDF for {source.name}.")
    return target
