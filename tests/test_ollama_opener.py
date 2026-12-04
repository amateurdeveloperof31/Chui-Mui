"""Batch 12 checks: opening Ollama, the no-models messages, the autostart
setting, the bridge status and the Settings card.

    python tests/test_ollama_opener.py .          (from the project root)

No real Ollama and nothing is really started: a recording stand-in takes the
place of the process launcher, and a stub HTTP server answers the client.
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "0"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_MODEL"] = "stub"
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

import app.services.ollama_client as svc  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.errors import ModelNotConfiguredError, ModelNotFoundError, NoModelsError, OllamaUnavailableError  # noqa: E402
from app.services import ollama_messages as msg  # noqa: E402
from app.services.ollama_launcher import (  # noqa: E402
    CREATE_NO_WINDOW,
    DETACHED_PROCESS,
    OllamaLauncher,
)

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def pump(seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


# ------------------------------------------------------------------ fakes


class World:
    """Stands in for the computer: is Ollama answering, and which models it has."""

    def __init__(self) -> None:
        self.up = False
        self.models: list[str] = []
        self.spawned: list[tuple[list, dict]] = []
        self.exe_present = True
        self.starts_on_spawn = True
        self.fail_spawn = False
        self.exit_code = None


class FakeClient:
    def __init__(self, world: World) -> None:
        self.w = world

    def get_version(self):
        if not self.w.up:
            raise OllamaUnavailableError("Cannot reach Ollama.")
        return "0.9.9"

    def list_model_names(self):
        if not self.w.up:
            raise OllamaUnavailableError("Cannot reach Ollama.")
        return list(self.w.models)


class FakeProcess:
    def __init__(self, code) -> None:
        self.code = code

    def poll(self):
        return self.code


def make_launcher(world, *, url="http://127.0.0.1:11434", model="stub", platform="linux", tray=False, environ=None, tmp=None):
    config = Settings(ollama_base_url=url, ollama_model=model)

    def popen(command, **kwargs):
        if world.fail_spawn:
            raise OSError("access denied")
        world.spawned.append((command, kwargs))
        if world.starts_on_spawn:
            world.up = True
        return FakeProcess(world.exit_code)

    exe = Path(tmp or DATA) / ("ollama.exe" if platform == "win32" else "ollama")
    if world.exe_present:
        exe.write_text("x")
        if tray:
            (exe.parent / "ollama app.exe").write_text("x")
    clock = {"t": 0.0}

    def sleep(seconds):
        clock["t"] += seconds

    launcher = OllamaLauncher(
        config,
        FakeClient(world),
        popen=popen,
        which=lambda name: str(exe) if world.exe_present else None,
        platform=platform,
        environ=environ if environ is not None else {},
        sleep=sleep,
        clock=lambda: clock["t"],
    )
    return launcher, config


# ------------------------------------------------------------------ check() (looks only)

w = World()
launcher, _ = make_launcher(w)
state = launcher.check()
check("check: not answering + installed = stopped, nothing started", state.kind == "stopped" and not w.spawned, state)

w.exe_present = False
state = make_launcher(w)[0].check()
check("check: not installed says where to get it", state.kind == "not_installed" and "ollama.com/download" in state.message, state)

w = World()
w.up, w.models = True, ["stub", "llama3"]
state = make_launcher(w)[0].check()
check("check: running with models", state.kind == "running" and state.healthy and state.version == "0.9.9" and state.models == ("stub", "llama3"), state)

w.models = []
state = make_launcher(w)[0].check()
check("check: running with no models is an error that says how to fix it",
      state.kind == "no_models" and state.running and not state.healthy and "no models are installed" in state.message
      and "ollama pull" in state.message and "Settings" in state.message, state.message)

w.models = ["llama3"]
state = make_launcher(w)[0].check()
check("check: the chosen model is missing, and it is named", state.kind == "model_missing" and "“stub”" in state.message, state.message)

w.models = ["stub:latest"]
check("check: a ':latest' tag counts as installed", make_launcher(w)[0].check().healthy)

w.models = ["llama3"]
state = make_launcher(w, model="")[0].check()
check("check: no model chosen is reported", state.kind == "model_missing" and "No model is selected" in state.message, state.message)

w2 = World()
state = make_launcher(w2, url="http://192.168.1.50:11434")[0].check()
check("check: a remote Ollama is never started from here", state.kind == "remote_down" and "another computer" in state.message and not w2.spawned, state)

# ------------------------------------------------------------------ open()

w = World()
launcher, _ = make_launcher(w)
state = launcher.open()
check("open: starts Ollama when it is down and reports it running (no models yet)",
      len(w.spawned) == 1 and state.running, state)
command, kwargs = w.spawned[0]
check("open (Linux): 'ollama serve', detached, no output captured",
      command[-1] == "serve" and kwargs.get("start_new_session") is True and "creationflags" not in kwargs
      and kwargs["stdout"] is not None and kwargs["stdin"] is not None, (command, list(kwargs)))

w = World()
w.up, w.models = True, ["stub"]
launcher, _ = make_launcher(w)
state = launcher.open()
check("open: already running = nothing started", not w.spawned and state.healthy, w.spawned)

w = World()
w.exe_present = False
state = make_launcher(w)[0].open()
check("open: not installed = nothing started, clear message", not w.spawned and state.kind == "not_installed" and "ollama.com/download" in state.message, state)

w = World()
state = make_launcher(w, url="http://10.0.0.7:11434")[0].open()
check("open: remote address = nothing started", not w.spawned and state.kind == "remote_down", state)

w = World()
w.fail_spawn = True
state = make_launcher(w)[0].open()
check("open: a launch that is refused says so", state.kind == "failed" and "access denied" in state.message, state)

w = World()
w.starts_on_spawn = False
state = make_launcher(w)[0].open(wait=3)
check("open: never answering gives up with a clear message", state.kind == "failed" and "didn't answer within 3 seconds" in state.message, state)

w = World()
w.starts_on_spawn, w.exit_code = False, 1
state = make_launcher(w)[0].open(wait=3)
check("open: a launcher that dies straight away reports its exit code", state.kind == "failed" and "exit code 1" in state.message, state)

w = World()
w.starts_on_spawn, w.exit_code = False, 0
state = make_launcher(w)[0].open(wait=2)
check("open: a launcher that exits cleanly (like 'open -a') is still waited on, not called a failure",
      state.kind == "failed" and "didn't answer" in state.message, state)

# Windows: tray app and flags
tmp = Path(tempfile.mkdtemp())
w = World()
launcher, _ = make_launcher(w, platform="win32", tray=True, tmp=tmp)
launcher.open()
command, kwargs = w.spawned[0]
check("open (Windows): prefers the Ollama tray app", command[0].endswith("ollama app.exe") and len(command) == 1, command)
check("open (Windows): no console window, detached from Chui-Mui",
      kwargs["creationflags"] & CREATE_NO_WINDOW and kwargs["creationflags"] & DETACHED_PROCESS and "start_new_session" not in kwargs, kwargs.get("creationflags"))

tmp = Path(tempfile.mkdtemp())
w = World()
make_launcher(w, platform="win32", tray=False, tmp=tmp)[0].open()
check("open (Windows, no tray app): falls back to 'ollama.exe serve'", w.spawned[0][0][-1] == "serve", w.spawned[0][0])

tmp = Path(tempfile.mkdtemp())
w = World()
make_launcher(w, platform="win32", tray=True, tmp=tmp, url="http://127.0.0.1:11500")[0].open()
command, kwargs = w.spawned[0]
check("open: a custom port skips the tray app and sets OLLAMA_HOST", command[-1] == "serve" and kwargs["env"].get("OLLAMA_HOST") == "127.0.0.1:11500", (command, kwargs["env"].get("OLLAMA_HOST")))

w = World()
w.up = False
# macOS app route (only when the app really exists on this machine)
launcher, _ = make_launcher(w, platform="darwin")
mac_cmd = launcher.command(Path("/usr/local/bin/ollama"))
check("macOS: opens the Ollama app when installed, else 'ollama serve'",
      mac_cmd == (["open", "-a", "Ollama"] if Path("/Applications/Ollama.app").is_dir() else ["/usr/local/bin/ollama", "serve"]), mac_cmd)

# two opens at once start Ollama once
w = World()
launcher, _ = make_launcher(w)
threads = [threading.Thread(target=launcher.open) for _ in range(4)]
for t in threads:
    t.start()
for t in threads:
    t.join()
check("open: four at once start Ollama only once", len(w.spawned) == 1, len(w.spawned))

check("the launcher only opens: it has no stop", not hasattr(launcher, "stop") and not hasattr(launcher, "close"))

# ------------------------------------------------------------------ the client's messages (stub server)

STUB = {"models": [], "chat_status": 404, "chat_error": "model 'stub' not found"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # noqa: D401
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": n} for n in STUB["models"]]})
        elif self.path == "/api/version":
            self._send(200, {"version": "0.9.9"})
        else:
            self._send(404, {"error": "nope"})

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        self._send(STUB["chat_status"], {"error": STUB["chat_error"]})


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_address[1]}"


def client(model="stub"):
    return svc.OllamaClient(Settings(ollama_base_url=url, ollama_model=model))


def error_of(fn):
    try:
        fn()
    except Exception as error:  # noqa: BLE001
        return error
    return None


chat = [{"role": "user", "content": "hi"}]

STUB["models"] = []
error = error_of(lambda: client().chat_with_usage(chat))
check("chat with zero models installed: NoModelsError with the install instructions",
      isinstance(error, NoModelsError) and "no models are installed" in str(error) and "ollama pull" in str(error), error)
check("  ...and it is still a ModelNotFoundError, so older handling keeps working", isinstance(error, ModelNotFoundError))

error = error_of(lambda: client(model="").chat_with_usage(chat))
check("no model chosen + zero models installed: says no models are installed",
      isinstance(error, ModelNotConfiguredError) and "no models are installed" in str(error), error)

STUB["models"] = ["llama3"]
error = error_of(lambda: client().chat_with_usage(chat))
check("chosen model missing (others exist): names it and points to Settings",
      isinstance(error, ModelNotFoundError) and not isinstance(error, NoModelsError) and "“stub”" in str(error) and "Settings" in str(error), error)

error = error_of(lambda: client(model="").chat_with_usage(chat))
check("no model chosen (models exist): asks to choose one in Settings",
      isinstance(error, ModelNotConfiguredError) and "Choose one in Settings" in str(error), error)

error = error_of(lambda: client(model="").chat_with_tools(chat, None))
check("the tool-chat path says the same", isinstance(error, ModelNotConfiguredError) and "Choose one" in str(error), error)

dead = svc.OllamaClient(Settings(ollama_base_url="http://127.0.0.1:1", ollama_model="stub"))
error = error_of(lambda: dead.chat_with_usage(chat))
check("Ollama not running: still 'Cannot reach Ollama', now pointing to where it can be opened",
      isinstance(error, OllamaUnavailableError) and str(error).startswith("Cannot reach Ollama") and "Settings → Model & Runtime" in str(error), error)
check("installed_names is None (not an empty list) when Ollama can't be asked", dead.installed_names() is None)

check("model_problem: all fine = None", msg.model_problem(["a"], "a") is None and msg.model_problem(None, "") is None)

# ------------------------------------------------------------------ settings

fresh = Settings()
check("autostart is off by default", fresh.ollama_autostart is False)
from app.core.settings_store import SettingsStore  # noqa: E402

store = SettingsStore(fresh, DATA / "x.json")
store.load()
store.update({"ollama_autostart": "on"})
check("autostart saves and applies live", fresh.ollama_autostart is True and json.loads((DATA / "x.json").read_text())["ollama_autostart"] is True)
again = Settings()
SettingsStore(again, DATA / "x.json").load()
check("autostart survives a restart", again.ollama_autostart is True)

# ------------------------------------------------------------------ bridge /status

from fastapi.testclient import TestClient  # noqa: E402

from app.bridge.api import create_app  # noqa: E402
from app.bridge.identity import HostIdentity  # noqa: E402
from app.bridge.pairing import PairingService  # noqa: E402
from app.core.context import build_core_context  # noqa: E402

core = build_core_context()
core.config.ollama_base_url = url
core.config.ollama_model = "stub"
identity = HostIdentity(DATA)
pairing = PairingService(core.devices, identity)
reg = pairing.register(pairing.start()["pairing_code"], "p1", "Pixel")
creds = {"X-Chui-Device-Id": "p1", "X-Chui-Auth-Token": reg["auth_token"]}
phone = TestClient(create_app(core, pairing, identity), client=("192.168.1.9", 5000))

STUB["models"] = []
body = phone.get("/status", headers=creds).json()
check("/status with no models: still 'ollama' true (phone shows it's home), but says no_models and why",
      body["ollama"] is True and body["status"] == "no_models" and body["models_installed"] == 0 and "no models are installed" in body["model_problem"], body)

STUB["models"] = ["stub"]
body = phone.get("/status", headers=creds).json()
check("/status healthy: ready, count, no problem", body["status"] == "ready" and body["models_installed"] == 1 and body["model_problem"] is None, body)

core.config.ollama_base_url = "http://127.0.0.1:1"
body = phone.get("/status", headers=creds).json()
check("/status with Ollama down: offline, unknown model count, same fields the phone reads",
      body["status"] == "ollama_offline" and body["ollama"] is False and body["models_installed"] is None and {"busy", "chat_count", "server", "model"} <= set(body), body)
core.config.ollama_base_url = url

# the phone gets the real sentence when a send fails for lack of models
STUB["models"] = []
cid = phone.post("/chat/new", json={"title": "t"}, headers=creds).json()["chat"]["id"]
sent = phone.post(f"/chat/{cid}/send", json={"message": "hello"}, headers=creds)
check("a phone send with no models fails with the install message (not a vague error)",
      sent.status_code in (502, 503) and "no models are installed" in sent.json()["detail"], sent.text[:200])

# ------------------------------------------------------------------ the Settings card and startup

from ui.main_window import MainWindow  # noqa: E402

STUB["models"] = ["stub"]
world = World()
world.up = False
tmp = Path(tempfile.mkdtemp())
launcher, _ = make_launcher(world, tmp=tmp)
launcher._config = core.config          # use the live settings object
launcher._client = FakeClient(world)
world.models = ["stub", "llama3"]
object.__setattr__(core, "launcher", launcher)

class Recorder:
    def __init__(self):
        self.opened = 0

    def open(self, wait=25.0):
        self.opened += 1
        return OllamaLauncherState("running")


from app.services.ollama_launcher import OllamaState as OllamaLauncherState  # noqa: E402

core.config.ollama_autostart = False
w = MainWindow(core=core)
w.show()
w.resize(1250, 800)
pump(0.2)
check("autostart off: opening the app starts nothing", not world.spawned)
w.navigator.go("settings")
pump(0.6)
page = w.pages_by_id["settings"]
check("card: Ollama not running -> says so, Open Ollama is available",
      "Not running" in page.ollama_state_label.text() and page.open_ollama_button.isEnabled(), page.ollama_state_label.text())
check("card: the Open button asks for no model (model choice stays in its own field above)",
      page.open_ollama_button.text() == "Open Ollama" and hasattr(page, "f_ollama_model"))
page.open_ollama()
check("card: while opening, the button is disabled and says so", not page.open_ollama_button.isEnabled() and "Opening" in page.ollama_state_label.text())
pump(1.2)
check("card: after opening it shows running + model count and the button is disabled",
      "Running" in page.ollama_state_label.text() and "2 models" in page.ollama_state_label.text() and not page.open_ollama_button.isEnabled(), page.ollama_state_label.text())
check("card: opening started Ollama exactly once", len(world.spawned) == 1, world.spawned)

world.models = []
page._refresh_ollama()
pump(0.5)
check("card: no models installed shows the error in red with the fix",
      "no models are installed" in page.ollama_state_label.text() and "ollama pull" in page.ollama_state_label.text()
      and "color" in page.ollama_state_label.styleSheet(), page.ollama_state_label.text())

world.up, world.exe_present = False, False
launcher.find_executable = lambda: None
page._refresh_ollama()
pump(0.5)
check("card: Ollama not installed shows the download link; button stays available",
      "ollama.com/download" in page.ollama_state_label.text() and page.open_ollama_button.isEnabled(), page.ollama_state_label.text())
page.open_ollama()
pump(0.6)
check("card: pressing Open when not installed starts nothing and keeps the message", len(world.spawned) == 1 and "ollama.com/download" in page.ollama_state_label.text())

page.f_ollama_autostart.set_value("on")
pump(0.1)
check("card: the autostart toggle marks the page as changed", page.is_dirty() and "ollama_autostart" in page.changes())
page.save()
pump(0.3)
check("card: saving turns autostart on, live and on disk",
      core.config.ollama_autostart is True and json.loads((core.config.data_dir / "settings.json").read_text())["ollama_autostart"] is True and not page.is_dirty())
w.close()

# with the setting on, starting the app opens Ollama in the background
recorder = Recorder()
object.__setattr__(core, "launcher", recorder)
core.config.ollama_autostart = True
w2 = MainWindow(core=core)
pump(0.5)
check("autostart on: opening the app opens Ollama once, in the background", recorder.opened == 1, recorder.opened)
w2.close()

class Boom:
    def open(self, wait=25.0):
        raise RuntimeError("boom")

object.__setattr__(core, "launcher", Boom())
w3 = MainWindow(core=core)
pump(0.4)
check("autostart that crashes never breaks the window", bool(w3.pages_by_id) and "settings" in w3.pages_by_id)
w3.close()

server.shutdown()
bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 12: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
