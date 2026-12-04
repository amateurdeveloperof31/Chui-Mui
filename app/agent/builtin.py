"""The few tools that ship with the foundation. All of them only look."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from app.agent import finder
from app.agent.folders import AllowedFolders
from app.agent.tools import Param, Risk, Tool, ToolError

PAGE_SIZE = 60
MAX_LISTED = 5000
MAX_READ_BYTES = 200_000
MAX_READ_CHARS = 20_000
TEXT_SUFFIXES = {
    ".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".html", ".css", ".xml",
    ".yaml", ".yml", ".ini", ".cfg", ".toml", ".bat", ".ps1", ".sh", ".sql", ".rst",
}


def builtin_tools(folders: AllowedFolders) -> list[Tool]:
    def current_time(_args: dict) -> str:
        now = datetime.now().astimezone()
        return now.strftime("%A, %d %B %Y, %H:%M:%S ") + (now.tzname() or "")

    def list_folder(args: dict) -> str:
        path = folders.resolve(args["path"], kind="folder")
        if not path.is_dir():
            raise ToolError(f"'{path}' is not a folder.")
        start = max(1, int(args.get("start", 1)))
        try:
            children = []
            for child in path.iterdir():
                children.append(child)
                if len(children) >= MAX_LISTED:
                    break
        except OSError as error:
            raise ToolError(f"Can't read that folder: {error}") from error

        def is_dir(p: Path) -> bool:
            try:
                return p.is_dir()
            except OSError:
                return False

        children.sort(key=lambda p: (not is_dir(p), p.name.casefold()))
        total = len(children)
        page = children[start - 1:start - 1 + PAGE_SIZE]
        lines = [f"[folder] {c.name}" if is_dir(c) else c.name for c in page]
        end = start - 1 + len(page)
        head = f"{path}  (items {start}-{end} of {total}{'+' if total >= MAX_LISTED else ''})" if total else f"{path}  (empty)"
        tail = ""
        if end < total:
            tail = (f"\n[{total - end} more not shown. To see them call list_folder with start={end + 1}, "
                    "or use find_files with part of the name instead of guessing.]")
        return head + ("\n" + "\n".join(lines) if lines else "") + tail

    def find_files(args: dict) -> str:
        roots = folders.list()
        if not roots:
            raise ToolError("No folders are allowed yet. The person can add one on the Apps page.")
        where = [folders.resolve(args["folder"], kind="folder")] if args.get("folder") else [Path(r) for r in roots]
        found = finder.find(where, args["name"], args.get("kind"))
        note = "" if found.complete else "\n[The search stopped early in a very large folder; name a smaller folder to search fully.]"
        if not found.matches:
            return (f"Nothing matching '{args['name']}' was found (searched {found.searched} items in "
                    f"{'; '.join(str(w) for w in where)}). Don't pick something else: tell the person and ask." + note)
        head = f"{len(found.matches)} match(es) for '{args['name']}' ({found.level}):"
        advice = ("" if len(found.matches) == 1 else
                  "\nMore than one: if it isn't clear which the person means, ask them, naming the choices.")
        return head + "\n" + "\n".join(m.line() for m in found.matches) + advice + note

    def read_text_file(args: dict) -> str:
        path = folders.resolve(args["path"])
        if not path.is_file():
            raise ToolError(f"'{path}' is not a file.")
        if path.suffix.lower() not in TEXT_SUFFIXES:
            raise ToolError("Only plain text files can be read (for example .txt, .md, .csv, .json, .py).")
        try:
            with path.open("rb") as handle:
                raw = handle.read(MAX_READ_BYTES + 1)
        except OSError as error:
            raise ToolError(f"Can't read that file: {error}") from error
        text = raw[:MAX_READ_BYTES].decode("utf-8", errors="replace")
        note = ""
        if len(raw) > MAX_READ_BYTES or len(text) > MAX_READ_CHARS:
            text = text[:MAX_READ_CHARS]
            note = "\n[shortened: only the start of the file is shown]"
        return text + note

    path_param = Param("string", "Full path, or just the name of something inside an allowed folder.")
    return [
        Tool("current_time", "Get the current local date and time.", Risk.READ, current_time,
             summarise=lambda a: "Check the time"),
        Tool("list_folder", f"List what is inside an allowed folder, {PAGE_SIZE} items at a time (folders first). "
             "To find a particular file, use find_files instead of reading long lists.", Risk.READ, list_folder,
             {"path": path_param,
              "start": Param("integer", "Which item to start from (1 = the beginning). Use the number the previous page gave.", required=False)},
             summarise=lambda a: f"List the folder {a.get('path', '')}"),
        Tool("find_files", "Find files or folders by name inside the allowed folders, subfolders included. Give the words "
             "the person used for its name (start of the title, a few words from it). Returns only real matches, "
             "best first; if several come back and it isn't clear, ask the person which.", Risk.READ, find_files,
             {"name": Param("string", "What the person called it, e.g. 'I want to stay' or 'Book1'."),
              "kind": Param("string", "Optional type: song/audio, video, excel/spreadsheet, word/document, pdf, image, "
                            "presentation or folder.", required=False),
              "folder": Param("string", "Optional: only search inside this folder.", required=False)},
             summarise=lambda a: f"Look for '{a.get('name', '')}'"),
        Tool("read_text_file", "Read a plain text file inside an allowed folder.", Risk.READ, read_text_file,
             {"path": path_param}, summarise=lambda a: f"Read the file {a.get('path', '')}"),
    ]
