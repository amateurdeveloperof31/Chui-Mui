"""Chui-Mui's own printing: pages, colour, size and orientation that really apply.

Windows' plain "print this file" can't pick pages or change settings, so for
anything printed from here Chui-Mui does the work itself:

    PDF               used as it is
    Word/Excel/...    turned into a PDF first (Office or LibreOffice, see convert.py)
    text files        laid out into a PDF by Qt
    pictures          printed as one page

then each chosen page is drawn (pdfium, 300 dpi) and sent to the printer with
Qt, in grayscale if asked (the pixels themselves are made gray, so the printer
can't print them in colour), fitted or filled to the paper, portrait,
landscape, or each page the way it is shaped.

Settings that weren't asked for use the defaults, and every result says which
settings were used.
"""

from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.agent.tools import ToolError
from app.apps import convert, documents

log = logging.getLogger("chui.apps")

DPI = 300
MAX_PAGES = 200

COLOR_WORDS = {"color": "color", "colour": "color", "grayscale": "grayscale", "greyscale": "grayscale",
               "gray": "grayscale", "grey": "grayscale", "black and white": "grayscale", "bw": "grayscale",
               "b&w": "grayscale", "mono": "grayscale", "monochrome": "grayscale"}
FIT_WORDS = {"fit": "fit", "shrink": "fit", "shrink to fit": "fit", "fit to page": "fit", "fill": "fill",
             "fill page": "fill", "fill the page": "fill", "full page": "fill"}
ORIENT_WORDS = {"auto": "auto", "automatic": "auto", "portrait": "portrait", "vertical": "portrait",
                "landscape": "landscape", "horizontal": "landscape"}
DEFAULTS = {"color": "color", "fit": "fit", "orientation": "auto"}
LABELS = {
    "color": {"color": "colour", "grayscale": "grayscale"},
    "fit": {"fit": "shrink to fit", "fill": "fill the page"},
    "orientation": {"auto": "orientation as each page is shaped", "portrait": "portrait", "landscape": "landscape"},
}


@dataclass
class PrintSettings:
    color: str = "color"
    fit: str = "fit"
    orientation: str = "auto"
    pages_text: str = ""                    # what was asked, e.g. "2" or "1-3, 5"
    copies: int = 1
    asked: set[str] = field(default_factory=set)

    def custom(self) -> bool:
        return bool(self.asked) or bool(self.pages_text)

    def describe(self) -> str:
        parts = []
        for key in ("color", "fit", "orientation"):
            value = LABELS[key][getattr(self, key)]
            parts.append(value + ("" if key in self.asked else " (default)"))
        return ", ".join(parts)


def _choice(raw, table: dict, what: str) -> str | None:
    if raw is None or str(raw).strip() == "":
        return None
    key = " ".join(str(raw).strip().casefold().replace("-", " ").split())
    if key in table:
        return table[key]
    raise ToolError(f"'{raw}' isn't a {what} choice. Use one of: {', '.join(sorted(set(table.values())))}.")


def settings_from(args: dict) -> PrintSettings:
    s = PrintSettings()
    for key, table, what in (("color", COLOR_WORDS, "colour"), ("fit", FIT_WORDS, "size"),
                             ("orientation", ORIENT_WORDS, "orientation")):
        value = _choice(args.get(key), table, what)
        if value is not None:
            setattr(s, key, value)
            s.asked.add(key)
    s.pages_text = str(args.get("pages") or "").strip()
    if s.pages_text.casefold() in ("all", "every page", "all pages"):
        s.pages_text = ""
    s.copies = int(args.get("copies", 1) or 1)
    return s


def parse_pages(text: str, total: int | None) -> list[int] | None:
    """'2' -> [2], '1-3, 5' -> [1, 2, 3, 5], 'last' -> [total]. None means every page."""
    text = (text or "").strip().casefold()
    if not text:
        return None
    text = text.replace("pages", "").replace("page", "").replace(" to ", "-").replace("–", "-").strip()
    out: list[int] = []
    for part in re.split(r"[,;&]|\band\b", text):
        part = part.strip()
        if not part:
            continue
        if part in ("last", "the last"):
            if total is None:
                raise ToolError("'last page' needs the page count, which isn't known for this file yet.")
            out.append(total)
            continue
        if part in ("first", "the first"):
            out.append(1)
            continue
        match = re.fullmatch(r"(\d+)\s*-\s*(\d+|last)", part)
        if match:
            start = int(match.group(1))
            end = total if match.group(2) == "last" else int(match.group(2))
            if end is None:
                raise ToolError("'to last' needs the page count, which isn't known for this file yet.")
            if end < start:
                start, end = end, start
            out.extend(range(start, end + 1))
            continue
        if part.isdigit():
            out.append(int(part))
            continue
        raise ToolError(f"'{part}' isn't a page choice. Use numbers like 2, 1-3 or 1,3,5.")
    if not out:
        return None
    if len(out) > MAX_PAGES:
        raise ToolError(f"That is more than {MAX_PAGES} pages; print in parts.")
    if total is not None:
        bad = [p for p in out if p < 1 or p > total]
        if bad:
            raise ToolError(f"Page {bad[0]} doesn't exist: the file has {total} page(s).")
    seen: set[int] = set()
    return [p for p in out if not (p in seen or seen.add(p))]


def pages_phrase(pages: list[int] | None, total: int | None) -> str:
    of = f" of {total}" if total else ""
    if not pages:
        return f"all {total} pages" if total else "every page"
    if len(pages) == 1:
        return f"page {pages[0]}{of}"
    return f"pages {_ranges(pages)}{of}"


def _ranges(pages: list[int]) -> str:
    out, start, prev = [], pages[0], pages[0]
    for p in pages[1:] + [None]:
        if p is not None and p == prev + 1:
            prev = p
            continue
        out.append(str(start) if start == prev else f"{start}-{prev}")
        if p is not None:
            start = prev = p
    return ", ".join(out)


# ------------------------------------------------------------------ what can be printed how

def route(path: Path) -> str:
    """'pdf', 'image', 'text', 'convert' or 'shell' (only Windows' own print)."""
    k = documents.kind(path)
    if k == "pdf":
        return "pdf"
    if k == "image":
        return "image"
    if path.suffix.lower() in {".txt", ".md", ".log", ".rst"}:
        return "text"
    if path.suffix.lower() in convert.WORD_TYPES | convert.EXCEL_TYPES | convert.SLIDE_TYPES:
        return "convert"
    return "shell"


def engine_ready() -> bool:
    try:
        import pypdfium2  # noqa: F401
    except ImportError:
        return False
    return True


def check(path: Path, settings: PrintSettings) -> int | None:
    """Everything that can be known before asking. Returns the page count when known."""
    how = route(path)
    if how == "shell":
        if settings.custom():
            raise ToolError(f"'{path.suffix}' files can only be printed whole with their app's own settings; "
                            "pages and print settings can't be chosen for them. Ask the person if that's fine.")
        return None
    if how in ("pdf", "text", "convert") and not engine_ready():
        if settings.custom():
            raise ToolError("Choosing pages or print settings needs the pypdfium2 package (pip install pypdfium2). "
                            "Without it only the whole file can be printed with the printer's own settings.")
        return None
    if how == "convert" and convert.available() is None:
        if settings.custom():
            raise ToolError("To choose pages or settings for this kind of file, Microsoft Office or LibreOffice must "
                            "be installed, and neither was found. It can only be printed whole with its app's "
                            "settings. Ask the person if that's fine.")
        return None
    if how == "image":
        if settings.pages_text and parse_pages(settings.pages_text, 1) != [1]:
            raise ToolError("A picture has only one page.")
        return 1
    total = documents.page_count(path) if how == "pdf" else None
    parse_pages(settings.pages_text, total)
    return total


# ------------------------------------------------------------------ doing it

class PrintBackend:
    """Draws pages on a real printer with Qt. Replaceable (tests use a fake)."""

    def print_images(self, printer_name: str, pages, settings: PrintSettings) -> int:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPageLayout, QPainter
        from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

        info = next((p for p in QPrinterInfo.availablePrinters() if p.printerName() == printer_name), None)
        if info is None:
            raise ToolError(f"The printer '{printer_name}' isn't available to Chui-Mui right now.")
        printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
        printer.setDocName("Chui-Mui")
        printer.setColorMode(QPrinter.ColorMode.GrayScale if settings.color == "grayscale" else QPrinter.ColorMode.Color)
        printer.setFullPage(False)

        def orient(width: int, height: int) -> None:
            want = settings.orientation
            if want == "auto":
                want = "landscape" if width > height else "portrait"
            printer.setPageOrientation(QPageLayout.Orientation.Landscape if want == "landscape"
                                       else QPageLayout.Orientation.Portrait)

        painter = QPainter()
        count = 0
        try:
            for image in pages:
                if count == 0:
                    orient(image.width, image.height)
                    if not painter.begin(printer):
                        raise ToolError(f"Couldn't start printing on {printer_name}.")
                else:
                    orient(image.width, image.height)
                    if not printer.newPage():
                        raise ToolError("The printer stopped taking pages.")
                if settings.color == "grayscale":
                    image = image.convert("L")
                    data = image.tobytes()
                    qimage = QImage(data, image.width, image.height, image.width, QImage.Format.Format_Grayscale8)
                else:
                    image = image.convert("RGB")
                    data = image.tobytes()
                    qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format.Format_RGB888)
                area = printer.pageLayout().paintRectPixels(printer.resolution())
                aw, ah = area.width(), area.height()
                scale = (min if settings.fit == "fit" else max)(aw / image.width, ah / image.height)
                w, h = image.width * scale, image.height * scale
                painter.save()
                painter.setClipRect(0, 0, aw, ah)
                painter.drawImage(QRectF((aw - w) / 2, (ah - h) / 2, w, h), qimage)
                painter.restore()
                count += 1
                del data
        finally:
            if painter.isActive():
                painter.end()
        if count == 0:
            raise ToolError("There was nothing to print.")
        return count


def _text_to_pdf(source: Path, target: Path) -> None:
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    text = source.read_text(encoding="utf-8", errors="replace")
    writer = QPdfWriter(str(target))
    writer.setResolution(DPI)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                     QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter))
    document = QTextDocument()
    document.setDefaultFont(QFont("Segoe UI", 10))
    if source.suffix.lower() == ".md":
        document.setMarkdown(text)
    else:
        document.setPlainText(text)
    document.print_(writer)


def _pdf_pages(pdf: Path, pages: list[int] | None):
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(str(pdf))
    try:
        total = len(document)
        for number in pages or range(1, total + 1):
            page = document[number - 1]
            bitmap = page.render(scale=DPI / 72)
            image = bitmap.to_pil()
            bitmap.close()
            page.close()
            yield image
    finally:
        document.close()


def run(path: Path, printer_name: str, settings: PrintSettings, backend: PrintBackend, shell_print) -> str:
    """Print ``path``. ``shell_print(path, printer)`` is Windows' own printing, used only
    when no settings were asked and Chui-Mui can't draw this kind of file."""
    how = route(path)
    plural = "copy" if settings.copies == 1 else "copies"
    can_draw = engine_ready() and (how in ("pdf", "image", "text") or (how == "convert" and convert.available()))
    if how == "image":
        can_draw = True
    if not can_draw:
        if settings.custom():
            check(path, settings)        # raises the right explanation
        for _ in range(settings.copies):
            shell_print(path, printer_name)
        return (f"Sent {settings.copies} {plural} of the whole of {path} to {printer_name}, using its app's own print "
                "settings (Chui-Mui can't set pages, colour, size or orientation for this file here). "
                "It is in the printer's queue.")

    with tempfile.TemporaryDirectory(prefix="chui-print-") as tmp:
        tmp_dir = Path(tmp)
        if how == "image":
            from PIL import Image

            def source():
                with Image.open(path) as picture:
                    picture.load()
                    yield picture.copy()
            total, chosen = 1, None
        else:
            if how == "pdf":
                pdf = path
            elif how == "text":
                pdf = tmp_dir / (path.stem + ".pdf")
                _text_to_pdf(path, pdf)
            else:
                pdf = convert.to_pdf(path, tmp_dir)
            total = documents.page_count(pdf)
            chosen = parse_pages(settings.pages_text, total)

            def source():
                yield from _pdf_pages(pdf, chosen)

        sent = 0
        for _ in range(settings.copies):
            sent = backend.print_images(printer_name, source(), settings)

    which = pages_phrase(chosen, total)
    return (f"Sent {which} of {path} to {printer_name}, {settings.copies} {plural}. "
            f"Settings used: {settings.describe()}. It is in the printer's queue"
            + ("; the printer may still use colour ink for gray." if settings.color == "grayscale" else ".")
            + (f" ({sent} page(s) per copy.)" if sent and not chosen else ""))
