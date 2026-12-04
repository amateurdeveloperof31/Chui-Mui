"""What actually touches the computer. Windows first.

Everything above this file works with the small ``SystemOps`` interface, so
the rules and the tools are tested with a fake and other systems can be added
later without changing them.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.agent.tools import ToolError

log = logging.getLogger("chui.apps")


@dataclass(frozen=True)
class Printer:
    name: str
    is_default: bool = False


class SystemOps(Protocol):
    name: str

    def open_target(self, target: str) -> None: ...
    def print_file(self, path: Path, printer: str | None) -> None: ...
    def printers(self) -> list[Printer]: ...
    def start_menu_folder(self) -> str | None: ...
    def media_key(self, key: str) -> None: ...
    def open_with(self, program: str, target: str) -> None: ...


class UnsupportedOps:
    """Used where Apps control isn't built yet."""

    name = "unsupported"

    def _no(self) -> ToolError:
        return ToolError("Opening and printing from Chui-Mui works on Windows for now.")

    def open_target(self, target: str) -> None:
        raise self._no()

    def print_file(self, path: Path, printer: str | None) -> None:
        raise self._no()

    def printers(self) -> list[Printer]:
        return []

    def start_menu_folder(self) -> str | None:
        return None

    def media_key(self, key: str) -> None:
        raise self._no()

    def open_with(self, program: str, target: str) -> None:
        raise self._no()


MEDIA_KEYS = {
    "play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2,
    "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD,
}


class WindowsOps:
    name = "windows"

    def open_target(self, target: str) -> None:
        try:
            os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606 - target was checked by the policy
        except OSError as error:
            raise ToolError(f"Windows couldn't open it: {error}") from error

    def open_with(self, program: str, target: str) -> None:
        """Start ``program`` with the file, as if the file were dropped on it."""
        exe = program
        if program.lower().endswith(".lnk"):
            exe = shortcut_target(program)
            if not exe:
                raise ToolError(
                    "That app's shortcut doesn't point at a program (Microsoft Store apps are like this), so it "
                    "can't be handed a file. Open the file with its usual app instead, or add the app's .exe."
                )
        from app.apps import policy

        policy.check_program(Path(exe).stem, exe)
        try:
            subprocess.Popen(  # noqa: S603 - a checked program and a checked file, no shell
                [exe, target], close_fds=True,
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        except OSError as error:
            raise ToolError(f"Windows couldn't start {Path(exe).name}: {error}") from error

    def print_file(self, path: Path, printer: str | None) -> None:
        import ctypes

        if printer is None:
            verb, params = "print", None
        else:
            verb, params = "printto", f'"{printer}"'
        result = ctypes.windll.shell32.ShellExecuteW(None, verb, str(path), params, str(path.parent), 0)  # type: ignore[attr-defined]
        if int(result) <= 32:
            raise ToolError(
                f"Windows couldn't send '{path.name}' to the printer (code {int(result)}). "
                "The app that opens this kind of file may not support printing."
            )

    def printers(self) -> list[Printer]:
        command = (
            "Get-CimInstance Win32_Printer | Select-Object Name,Default | ConvertTo-Json -Compress"
        )
        try:
            done = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True, text=True, timeout=12,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise ToolError(f"Couldn't ask Windows for the printers: {error}") from error
        text = (done.stdout or "").strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except ValueError:
            return []
        if isinstance(data, dict):
            data = [data]
        out = [Printer(str(p.get("Name", "")), bool(p.get("Default"))) for p in data if isinstance(p, dict) and p.get("Name")]
        return sorted(out, key=lambda p: (not p.is_default, p.name.casefold()))

    def media_key(self, key: str) -> None:
        import ctypes

        code = MEDIA_KEYS.get(key)
        if code is None:
            raise ToolError(f"Unknown media key '{key}'.")
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.keybd_event(code, 0, 0, 0)
        user32.keybd_event(code, 0, 2, 0)  # KEYEVENTF_KEYUP

    def start_menu_folder(self) -> str | None:
        base = os.environ.get("APPDATA")
        if not base:
            return None
        folder = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        return str(folder) if folder.is_dir() else None


def shortcut_target(link: str) -> str:
    """The program a Start Menu shortcut (.lnk) points at ('' if none, e.g. Store apps)."""
    try:
        import win32com.client

        return str(win32com.client.Dispatch("WScript.Shell").CreateShortcut(link).TargetPath or "")
    except Exception:  # noqa: BLE001 - fall back to PowerShell
        pass
    safe = link.replace("'", "''")
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"(New-Object -ComObject WScript.Shell).CreateShortcut('{safe}').TargetPath"],
            capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        target = (done.stdout or "").strip()
        return target if target.lower().endswith(".exe") and Path(target).is_file() else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def default_ops() -> SystemOps:
    return WindowsOps() if sys.platform == "win32" else UnsupportedOps()
