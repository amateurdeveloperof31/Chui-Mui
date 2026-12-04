"""The plain-code rules that decide what the Apps tools may touch.

These do not depend on the model behaving. A request that breaks a rule is
refused whatever the model or the person's settings say.
"""

from __future__ import annotations

import os
from pathlib import Path

from app.agent.tools import ToolError

# Programs that run commands or change the system. They can never be put on
# the allowed list, by name or by file name.
BLOCKED_PROGRAMS = {
    "cmd", "powershell", "pwsh", "powershell_ise", "wscript", "cscript", "mshta", "rundll32", "regsvr32",
    "regedit", "reg", "msiexec", "taskkill", "schtasks", "sc", "net", "netsh", "wmic", "bcdedit", "diskpart",
    "format", "cipher", "takeown", "icacls", "runas", "bash", "wsl", "sh", "python", "pythonw", "node",
    "windows terminal", "wt", "terminal", "command prompt", "windows powershell", "registry editor",
    "task scheduler", "services", "group policy editor", "gpedit", "mmc", "run",
}

# What an allowed app may be pointed at.
PROGRAM_SUFFIXES = {".exe", ".lnk"}

# Files that run code when opened. Never opened or printed through these tools.
RUNNABLE_SUFFIXES = {
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi",
    ".msp", ".scr", ".reg", ".lnk", ".jar", ".hta", ".cpl", ".dll", ".sys", ".inf", ".appx", ".msix",
    ".sh", ".py", ".pyw", ".app", ".command", ".url", ".gadget", ".application", ".docm", ".xlsm", ".pptm",
}

# Files that make sense to print.
PRINTABLE_SUFFIXES = {
    ".pdf", ".txt", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf", ".odt", ".ods",
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".csv", ".md",
}

# Everything else that is safe to open: media and common data files.
OPENABLE_EXTRA = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma", ".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv",
    ".webp", ".svg", ".ico", ".heic", ".json", ".xml", ".log", ".epub", ".odp", ".rtf",
}

MAX_COPIES = 10
MAX_APP_NAME = 60


def program_key(name_or_path: str) -> str:
    """'C:/x/PowerShell.exe' and 'Windows PowerShell.lnk' both become a comparable lowercase stem."""
    return Path(str(name_or_path)).stem.strip().casefold()


def check_program(name: str, target: str) -> None:
    """Raise ToolError if this must not go on the allowed apps list."""
    name = (name or "").strip()
    if not name:
        raise ToolError("An app needs a name.")
    if len(name) > MAX_APP_NAME:
        raise ToolError(f"Keep the name under {MAX_APP_NAME} characters.")
    suffix = Path(target).suffix.lower()
    if suffix not in PROGRAM_SUFFIXES:
        raise ToolError("Pick the app's program (.exe) or its Start Menu shortcut (.lnk).")
    if program_key(target) in BLOCKED_PROGRAMS:
        raise ToolError(f"'{Path(target).stem}' can run commands or change the system, so it can't be allowed.")
    # A name must not disguise (or imitate) a blocked program either.
    if name.casefold() in BLOCKED_PROGRAMS:
        raise ToolError(f"'{name}' can run commands or change the system, so it can't be allowed.")


def _system_roots() -> list[Path]:
    roots: list[Path] = []
    for var in ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(var)
        if value:
            roots.append(Path(value))
    if os.name != "nt":
        roots += [Path(p) for p in ("/etc", "/usr", "/bin", "/sbin", "/boot", "/sys", "/proc", "/dev")]
    return roots


def _inside(path: Path, root: Path) -> bool:
    try:
        real_root = root.resolve()
    except OSError:
        return False
    key = os.path.normcase(str(path))
    base = os.path.normcase(str(real_root))
    return key == base or key.startswith(base.rstrip("\\/") + os.sep)


def check_not_system(path: Path) -> None:
    for root in _system_roots():
        if _inside(path, root):
            raise ToolError("Files in system folders are off limits.")


def check_openable(path: Path) -> None:
    check_not_system(path)
    if not path.is_file():
        raise ToolError(f"'{path.name}' is not a file.")
    suffix = path.suffix.lower()
    if suffix in RUNNABLE_SUFFIXES:
        raise ToolError(
            f"'{path.name}' is a program or script, and those are never opened from here. "
            "Documents, images, PDFs, music and video are fine."
        )
    if suffix not in PRINTABLE_SUFFIXES and suffix not in OPENABLE_EXTRA:
        raise ToolError(f"'{path.name}' is a kind of file that isn't opened from here. Documents, images, PDFs, music and video are fine.")


def check_printable(path: Path) -> None:
    check_openable(path)
    if path.suffix.lower() not in PRINTABLE_SUFFIXES:
        raise ToolError(f"'{path.suffix}' files can't be printed from here (PDF, Office documents, text and images can).")


def check_copies(copies: int) -> int:
    if copies < 1 or copies > MAX_COPIES:
        raise ToolError(f"Copies must be between 1 and {MAX_COPIES}.")
    return copies
