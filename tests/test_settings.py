"""Batch 9 checks: the settings store and the Settings page.

    python tests/test_settings.py .          (from the project root)
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "0"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_MODEL"] = "env-model"
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

import app.services.ollama_client as svc  # noqa: E402

svc.OllamaClient.list_model_names = lambda self: ["env-model", "llama3", "vision-one"]
def _version(self):
    if self.base_url.endswith(":1"):
        raise svc.OllamaUnavailableError(f"Cannot reach Ollama at {self.base_url}. Is it running?")
    return "0.9.9"


svc.OllamaClient.get_version = _version
app = QApplication(sys.argv)
from app.conversation.budget import Budget, Ratios  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.capabilities.model_capabilities import ModelCapabilitiesService  # noqa: E402
from app.core.settings_store import SettingsError, SettingsStore  # noqa: E402

ModelCapabilitiesService.get_model_snapshot = lambda self, name, force_refresh=False: type('S', (), {'supports_vision': True, 'supports_thinking': False, 'supports_tools': True})()

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def raises(fn):
    try:
        fn()
    except SettingsError as error:
        return error
    return None


def pump(seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


# ---- store (no Qt)
cfg = Settings()
store = SettingsStore(cfg, DATA / "s.json")
store.load()
check("starts from .env", cfg.ollama_model == "env-model" and store.values()["memory_mode"] == "rolling")
store.update({"ollama_temperature": "0.3", "user_name": "  Kaz ", "memory_slots": "4", "ollama_base_url": "http://host:1234/"})
check("update validates, trims and applies live", (cfg.ollama_temperature, cfg.user_name, cfg.memory_slots, cfg.ollama_base_url) == (0.3, "Kaz", 4, "http://host:1234"))
check("saved to disk", json.loads((DATA / "s.json").read_text())["user_name"] == "Kaz")
cfg2 = Settings()
SettingsStore(cfg2, DATA / "s.json").load()
check("a new session loads the saved values over .env", cfg2.user_name == "Kaz" and cfg2.ollama_model == "env-model")

for bad, why in (({"ollama_temperature": 5}, "range"), ({"ollama_base_url": "ftp://x"}, "url"), ({"ollama_context_window": 100}, "window"),
                 ({"memory_mode": "weird"}, "mode"), ({"ollama_timeout": "abc"}, "number"), ({"budget_soft": 0.55, "budget_target": 0.54}, "relation"), ({"nope": 1}, "unknown")):
    before = dict(store.values())
    error = raises(lambda: store.update(bad))
    check(f"rejects {why} and changes nothing", error is not None and store.values() == before and json.loads((DATA / "s.json").read_text())["user_name"] == "Kaz", error)

store.reset(["user_name"])
check("reset one setting returns it to the .env default only", cfg.user_name == "Raga" and cfg.ollama_temperature == 0.3)
store.reset()
check("reset all", cfg.ollama_temperature == 0.7 and json.loads((DATA / "s.json").read_text()) == {})

(DATA / "broken.json").write_text("{not json")
cfg3 = Settings()
SettingsStore(cfg3, DATA / "broken.json").load()
check("a damaged file is set aside, app starts on defaults", cfg3.user_name == "Raga" and (DATA / "broken.broken.json").exists())
(DATA / "bad.json").write_text(json.dumps({"ollama_temperature": 99, "user_name": "Ok", "budget_soft": 0.55, "budget_target": 0.54}))
cfg4 = Settings()
SettingsStore(cfg4, DATA / "bad.json").load()
check("bad saved values are ignored one by one", cfg4.user_name == "Ok" and cfg4.ollama_temperature == 0.7 and cfg4.budget_soft == 0.70)

b_default = Budget.for_window(4096)
b_custom = Budget.for_window(4096, Ratios(soft=0.6, target=0.4))
check("budget ratios change the limits", b_custom.soft_limit < b_default.soft_limit and b_custom.target < b_default.target and Budget.for_window(4096, Ratios()) == b_default)

# ---- page
from ui.main_window import MainWindow  # noqa: E402

w = MainWindow()
w.show()
w.resize(1250, 800)
core = w.core
w.navigator.go("settings")
pump(0.5)
page = w.pages_by_id["settings"]
check("page shows the current values", page.f_user_name.text() == core.config.user_name and page.f_ollama_model.value() == "env-model")
check("model list loads in the background", [k for k, _ in page.f_ollama_model.options()] == ["env-model", "llama3", "vision-one"], page.f_ollama_model.options())
check("no unsaved changes at first", not page.is_dirty() and not page.save_bar.is_expanded())

page.f_user_name.edit.setText("Kaz K")
pump(0.1)
check("editing shows the save bar", page.is_dirty() and page.save_bar.is_expanded())
page.f_ollama_temperature.edit.setText("9")
page.save()
check("an invalid value shows its error and saves nothing", "between" in page.error_label.text() and core.config.user_name != "Kaz K")
page.f_ollama_temperature.edit.setText("0.4")
page.f_ollama_model.exec_menu = lambda menu: "llama3"
page.f_ollama_model.open_menu()
page.f_ollama_context_window.edit.setText("4096")
pump(0.1)
check("window hint shows derived numbers", "2,867" in page.window_hint.text(), page.window_hint.text())
page.advanced.set_expanded(True, animate=False)
page.f_budget["budget_soft"].edit.setText("60")
page.f_budget["budget_target"].edit.setText("40")
greeted = []
core_events = w.events
core_events.settings_changed.connect(lambda: greeted.append(1))
page.save()
pump(0.3)
check("save applies everything live", (core.config.user_name, core.config.ollama_temperature, core.config.ollama_model, core.config.ollama_context_window, core.config.budget_soft) == ("Kaz K", 0.4, "llama3", 4096, 0.6))
check("save is persisted, bar closes, event fires, Home greeting updates",
      json.loads((core.config.data_dir / "settings.json").read_text())["ollama_model"] == "llama3" and not page.save_bar.is_expanded() and greeted
      and "Kaz K" in w.pages_by_id["home"].greeting.text())
check("the engine uses the new ratios", core.conversation.memory.load(core.chats.create_chat("x")).budget.soft_limit == int(core.config.ollama_context_window * 0.6))

page.f_user_name.edit.setText("Zed")
page._load_values()
check("discard restores saved values", page.f_user_name.text() == "Kaz K" and not page.is_dirty())

page.f_ollama_base_url.edit.setText("http://127.0.0.1:1")
page.test_connection()
pump(1.0)
check("connection test reports a failure plainly, button re-enabled", page.test_button.isEnabled() and "Cannot reach" in page.status_label.text(), page.status_label.text())
page.f_ollama_base_url.set_text(core.config.ollama_base_url)
page.test_connection()
pump(1.0)
check("connection test reports version, models and capabilities", "0.9.9" in page.status_label.text() and "3 models" in page.status_label.text(), page.status_label.text())

w.grab().save("/tmp/shots/b9_settings.png")
page.scroll.verticalScrollBar().setValue(0)
w.close()
bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 9: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
