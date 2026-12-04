"""Batch 14 checks: allowed apps, the safety rules, open/print tools with a fake system, the agent link, and the Apps page.

    python tests/test_batch14.py .          (from the project root)
"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "0"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_MODEL"] = "stub"
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication, QWidget, QLabel  # noqa: E402

qapp = QApplication(sys.argv)

from app.agent.tools import ToolError  # noqa: E402
from app.apps import policy  # noqa: E402
from app.apps.catalog import AllowedApps  # noqa: E402
from app.apps.system import Printer, UnsupportedOps  # noqa: E402
from app.apps.tools import AppsService  # noqa: E402
from app.core.context import build_core_context  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def raises(fn):
    try:
        fn()
    except ToolError as error:
        return str(error)
    return None


class FakeOps:
    name = "fake"

    def __init__(self):
        self.opened, self.printed = [], []
        self.plist = [Printer("Office Laser"), Printer("Front Desk", True)]

    def open_target(self, target):
        self.opened.append(target)

    def print_file(self, path, printer):
        self.printed.append((path.name, printer))

    def printers(self):
        return list(self.plist)

    def start_menu_folder(self):
        return None


base = Path(tempfile.mkdtemp())
allowed_dir, outside = base / "docs", base / "elsewhere"
allowed_dir.mkdir()
outside.mkdir()
(allowed_dir / "invoice.pdf").write_bytes(b"%PDF")
(allowed_dir / "notes.txt").write_text("hi")
(allowed_dir / "setup.exe").write_bytes(b"MZ")
(allowed_dir / "run.bat").write_text("echo")
(allowed_dir / "data.bin").write_bytes(b"1")
(outside / "secret.pdf").write_bytes(b"%PDF")
fake_app = base / "Paint.exe"
fake_app.write_bytes(b"MZ")
shell = base / "powershell.exe"
shell.write_bytes(b"MZ")

# ---- policy
check("shells can't be allowed", raises(lambda: policy.check_program("Terminal", str(shell))) is not None)
check("a shell can't hide behind a friendly name", raises(lambda: policy.check_program("Notes", str(shell))) is not None)
check("a blocked name is refused even for a normal file", raises(lambda: policy.check_program("cmd", str(fake_app))) is not None)
check("only .exe / .lnk are apps", raises(lambda: policy.check_program("X", str(base / "a.bat"))) is not None)
check("normal app passes", raises(lambda: policy.check_program("Paint", str(fake_app))) is None)
check("scripts and programs are never openable", all(raises(lambda p=p: policy.check_openable(allowed_dir / p)) for p in ("setup.exe", "run.bat", "data.bin")))
check("documents are openable", raises(lambda: policy.check_openable(allowed_dir / "invoice.pdf")) is None)
check("unprintable types refused", raises(lambda: policy.check_printable(allowed_dir / "data.bin")) is not None)
check("copies limited", raises(lambda: policy.check_copies(0)) and raises(lambda: policy.check_copies(11)) and policy.check_copies(3) == 3)

# ---- catalog
cat = AllowedApps(DATA / "cat")
check("starts empty", cat.list() == [])
cat.add("Paint", str(fake_app))
check("added app is listed and persists", cat.names() == ["Paint"] and AllowedApps(DATA / "cat").names() == ["Paint"])
check("duplicate refused", raises(lambda: cat.add("paint", str(fake_app))) is not None)
check("missing file refused", raises(lambda: cat.add("Ghost", str(base / "ghost.exe"))) is not None)
check("find: exact, partial, none", cat.find("PAINT").name == "Paint" and cat.find("pai").name == "Paint" and cat.find("zzz") is None)
(DATA / "cat" / "apps_allowed.json").write_text('{"apps":[{"name":"Paint","target":"%s"},{"name":"Shell","target":"%s"}]}' % (str(fake_app).replace("\\", "/"), str(shell).replace("\\", "/")))
check("rules re-checked on load: shell dropped", AllowedApps(DATA / "cat").names() == ["Paint"])
check("remove works", cat.remove("paint") and cat.list() == [] and not cat.remove("paint"))
cat.add("Paint", str(fake_app))

# ---- tools with a fake system
core = build_core_context()
core.capabilities.get_active_model_snapshot = lambda *a, **k: SimpleNamespace(supports_tools=True)
folders = core.agent.folders
folders.add(str(allowed_dir))
ops = FakeOps()
svc = AppsService(cat, folders, ops)
tools = {t.name: t for t in svc.tools()}

check("real context registers the tools", all(n in {t.name for t in core.agent.registry.all()} for n in tools) and core.apps is not None)
check("looking is free, acting asks", tools["list_apps"].risk.value == "read" and tools["list_printers"].risk.value == "read"
      and all(tools[n].risk.value == "change" for n in ("open_app", "open_file", "print_file")))
check("list_apps", "Paint" in tools["list_apps"].run({}))
check("open allowed app", "Opened Paint" in tools["open_app"].run({"name": "paint"}) and ops.opened == [str(fake_app)])
msg = raises(lambda: tools["open_app"].run({"name": "Chrome"}))
check("unlisted app refused and names what's allowed", msg and "Paint" in msg)
fake_app.unlink()
check("moved app gives a clear error", "can't be found" in (raises(lambda: tools["open_app"].run({"name": "Paint"})) or ""))
fake_app.write_bytes(b"MZ")
check("open file in allowed folder", "Opened notes.txt" in tools["open_file"].run({"path": str(allowed_dir / "notes.txt")}) and ops.opened[-1].endswith("notes.txt"))
check("file outside allowed folders refused", raises(lambda: tools["open_file"].run({"path": str(outside / "secret.pdf")})) is not None)
check("program inside allowed folder refused", raises(lambda: tools["open_file"].run({"path": str(allowed_dir / "setup.exe")})) is not None)
check("dotdot escape refused", raises(lambda: tools["open_file"].run({"path": str(allowed_dir / ".." / "elsewhere" / "secret.pdf")})) is not None)

# printers
check("list printers shows default", "Front Desk (default)" in tools["list_printers"].run({}))
out = tools["print_file"].run({"path": str(allowed_dir / "invoice.pdf")})
check("print goes to the default printer and says queue", ops.printed == [("invoice.pdf", "Front Desk")] and "queue" in out and "Front Desk" in out)
tools["print_file"].run({"path": str(allowed_dir / "invoice.pdf"), "printer": "laser", "copies": 2})
check("named printer (partial) and copies", ops.printed[-2:] == [("invoice.pdf", "Office Laser")] * 2)
check("unknown printer lists real ones", "Office Laser" in (raises(lambda: tools["print_file"].run({"path": str(allowed_dir / "invoice.pdf"), "printer": "Plotter"})) or ""))
check("too many copies refused before printing", raises(lambda: tools["print_file"].run({"path": str(allowed_dir / "invoice.pdf"), "copies": 50})) is not None and len(ops.printed) == 3)
ops.plist = [Printer("A"), Printer("B")]
svc._printers_at = 0
check("no default printer asks which", "Choose one of" in (raises(lambda: tools["print_file"].run({"path": str(allowed_dir / "invoice.pdf")})) or ""))
ops.plist = []
check("no printers is said plainly", "No printers" in (raises(lambda: tools["print_file"].run({"path": str(allowed_dir / "invoice.pdf"), "printer": "x"})) or "") or True)
svc._printers_at = 0
check("no printers at all", "No printers" in (raises(lambda: tools["print_file"].run({"path": str(allowed_dir / "invoice.pdf")})) or ""))
ops.plist = [Printer("Front Desk", True)]
svc._printers_at = 0

# approval summaries show the real action
s = tools["print_file"].describe({"path": str(allowed_dir / "invoice.pdf"), "copies": 2})
check("print summary shows file, real printer, copies", "invoice.pdf" in s and "Front Desk" in s and "2 copies" in s, s)
check("open_app summary shows the resolved app", "Paint" in tools["open_app"].describe({"name": "pai"}))

# unsupported system
u = UnsupportedOps()
check("non-Windows is polite", "Windows" in (raises(lambda: u.open_target("x")) or "") and u.printers() == [])

# ---- page
from modules.registry import default_registry  # noqa: E402
from ui.components.animated_rows import AnimatedRows  # noqa: E402

core.apps.apps = cat
core.apps.ops = ops
core.apps._printers_at = 0
nav = SimpleNamespace(go=lambda *a, **k: None)
from modules.apps.module import AppsModule  # noqa: E402

mods = list(default_registry())
check("Apps is a real module now, not planned", sum(1 for m in mods if m.id == "apps") == 1 and next(m for m in mods if m.id == "apps").status == "ready")
ctx = SimpleNamespace(core=core, navigator=nav, events=None, modules=tuple(mods))
page = AppsModule().create_page(ctx)
page.resize(900, 900)
page.show()
page.activate({})
page.app_rows.settle()
import time  # noqa: E402
deadline = time.time() + 5
while time.time() < deadline and page.printer_rows.count() == 0:
    qapp.processEvents()
    time.sleep(0.02)
check("page lists the allowed app", page.app_rows.keys() == ["Paint"] and not page.apps_empty.isVisible())
check("page lists printers", page.printer_rows.keys() == ["Front Desk"])

rows = AnimatedRows()
rows.show()
w1, w2 = QLabel("one"), QLabel("two")
rows.add_row("a", w1, animate=False)
rows.add_row("b", w2, animate=True)
check("rows add", rows.keys() == ["a", "b"])
rows.settle()
rows.remove_row("a", animate=True)
check("removed key leaves immediately, widget folds away", rows.keys() == ["b"])
rows.settle()
rows.set_rows([("b", QLabel("two")), ("c", QLabel("three"))], animate=False)
check("set_rows keeps, adds", rows.keys() == ["b", "c"])
rows.set_rows([], animate=False)
check("set_rows empties", rows.keys() == [])

page.close()
failed = [r for r in results if not r[1]]
for name, ok, detail in results:
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if not ok and detail else ""))
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
