"""Batch 10.1 checks: discovery beacon, hotspot service, connection mode, and the Connections card.

    python tests/test_bridge_network.py .          (from the project root)
"""
import json
import os
import socket
import sys
import tempfile
import time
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

from fastapi.testclient import TestClient  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.services.ollama_client as svc  # noqa: E402

svc.OllamaClient.is_online = lambda self: True
qapp = QApplication(sys.argv)

from app.bridge.api import create_app  # noqa: E402
from app.bridge.discovery import DiscoveryBeacon, broadcast_targets  # noqa: E402
from app.bridge.hotspot import HotspotError, HotspotService, HotspotUnavailable, WinrtBackend  # noqa: E402
from app.bridge.identity import HostIdentity  # noqa: E402
from app.bridge.service import BridgeError, BridgeService  # noqa: E402
from app.core.context import build_core_context  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), str(detail)))


def raises(kind, fn):
    try:
        fn()
    except kind as error:
        return error
    return None


class FakeBackend:
    """Stands in for Windows Mobile Hotspot."""

    def __init__(self):
        self.on, self.ssid, self.clients, self.unavailable = False, "SomeoneElse", 0, False

    def _guard(self):
        if self.unavailable:
            raise HotspotUnavailable("no hotspot here")

    def _state(self):
        return {"is_on": self.on, "ssid": self.ssid, "passphrase": "x", "client_count": self.clients}

    def status(self):
        self._guard()
        return self._state()

    def start(self, ssid, passphrase):
        self._guard()
        if self.on and self.ssid != ssid and self.clients:
            raise HotspotError("devices connected")
        self.on, self.ssid = True, ssid
        return self._state()

    def stop(self):
        self._guard()
        self.on = False
        return self._state()


core = build_core_context()
identity = HostIdentity(DATA)

# ---- beacon
check("broadcast targets include the global address and skip loopback/public/link-local",
      broadcast_targets({"eth": [
          SimpleNamespace(family=socket.AF_INET, address="192.168.1.20", netmask="255.255.255.0"),
          SimpleNamespace(family=socket.AF_INET, address="127.0.0.1", netmask="255.0.0.0"),
          SimpleNamespace(family=socket.AF_INET, address="169.254.3.4", netmask="255.255.0.0"),
          SimpleNamespace(family=socket.AF_INET, address="8.8.8.8", netmask="255.255.255.0"),
      ]}) == ["192.168.1.255", "255.255.255.255"])

receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
receiver.bind(("127.0.0.1", 0))
receiver.settimeout(5)
beacon = DiscoveryBeacon(identity, lambda: 8123, targets=lambda: ["127.0.0.1"], interval=0.1, discovery_port=receiver.getsockname()[1])
beacon.start()
packet = json.loads(receiver.recvfrom(2048)[0])
check("beacon packet keeps the phone's format and carries the real port",
      packet["marker"] == "VRT1" and packet["service"] == "vaartaa-desktop" and packet["api_port"] == 8123
      and packet["server_id"] == identity.server_id and packet["fingerprint"] == identity.fingerprint and "secret" not in json.dumps(packet), packet)
check("beacon reports running, then stops", beacon.status()["running"] and (beacon.stop() or True) and not beacon.is_running())
check("beacon can start again", (beacon.start() or True) and beacon.is_running() and (beacon.stop() or True))
receiver.close()

# ---- hotspot service
backend = FakeBackend()
hs = HotspotService(DATA, identity, backend=backend)
creds = hs.credentials()
check("credentials are made once and kept", creds["ssid"].startswith("Vaartaa-") and len(creds["passphrase"]) >= 8 and HotspotService(DATA, identity, backend=backend).credentials() == creds)
(DATA / "hotspot_settings.json").write_text(json.dumps({"ssid": "ChuiMui-OLD123", "passphrase": creds["passphrase"]}))
migrated = hs.credentials()
check("an older hotspot name is renamed to the Vaartaa- form the phone looks for, keeping the password", migrated["ssid"].startswith("Vaartaa-") and migrated["passphrase"] == creds["passphrase"])
check("a damaged settings file is replaced", (DATA / "hotspot_settings.json").write_text("{nope") and len(hs.credentials()["passphrase"]) >= 8)
creds = hs.credentials()
state = hs.start()
check("start turns on our hotspot", state["is_on"] and state["is_ours"] and backend.ssid == creds["ssid"] and state["passphrase"] == creds["passphrase"])
check("status says it is ours", hs.status()["is_ours"])
check("stop turns it off", not hs.stop()["is_on"] and not backend.on)
backend.on, backend.ssid = True, "MyOwnHotspot"
hs.stop_for_mode_switch()
check("someone else's hotspot is never switched off", backend.on)
backend.on, backend.clients = True, 2
check("start refuses to replace a hotspot that has devices", raises(HotspotError, hs.start) is not None and backend.ssid == "MyOwnHotspot")
backend.unavailable = True
check("unavailable hotspot is reported, not crashed", hs.available()[0] is False and raises(HotspotUnavailable, hs.start) is not None)
hs.stop_for_mode_switch()
check("leaving hotspot mode on a machine without hotspots is fine", True)
check("this machine reports the real backend as unavailable without Windows",
      raises(HotspotUnavailable, WinrtBackend().status) is not None or sys.platform == "win32")

# ---- mode + service
bridge = BridgeService(core)
bridge.hotspot = HotspotService(DATA, bridge.identity, backend=(fb := FakeBackend()))
check("default mode is mobile_hub", bridge.mode == "mobile_hub")
check("unknown mode is refused", raises(BridgeError, lambda: bridge.set_mode("tin_can")) is not None)
bridge.set_mode("desktop_hotspot")
check("mode is remembered across restarts", BridgeService(core).mode == "desktop_hotspot")
(DATA / "connection_settings.json").write_text("garbage")
check("a damaged mode file falls back to the default", BridgeService(core).mode == "mobile_hub")
bridge.set_mode("mobile_hub")

free = socket.socket()
free.bind(("127.0.0.1", 0))
port = free.getsockname()[1]
free.close()
check("no beacon while the bridge is off", not bridge.discovery.is_running())
bridge.start(port=port)
check("beacon runs while the bridge is on in mobile_hub mode, announcing the bridge port", bridge.discovery.is_running() and bridge.discovery.beacon() and json.loads(bridge.discovery.beacon())["api_port"] == port)
bridge.set_mode("desktop_hotspot")
check("no beacon in desktop_hotspot mode", not bridge.discovery.is_running())
fb.on, fb.ssid = True, bridge.hotspot.credentials()["ssid"]
bridge.set_mode("mobile_hub")
check("switching back stops our hotspot and starts the beacon", not fb.on and bridge.discovery.is_running())
fb.unavailable = True
check("switching works when hotspots are unavailable", bridge.set_mode("mobile_hub") == "mobile_hub")
fb.unavailable = False

# ---- API
app = create_app(core, bridge.pairing, bridge.identity, network=bridge)
local = TestClient(app, client=("127.0.0.1", 50000))
remote = TestClient(app)
check("mode endpoints are this-computer only", all(remote.request(m, u).status_code == 403 for m, u in (("GET", "/connection-mode"), ("POST", "/connection-mode/mobile_hub"), ("GET", "/mobile-hub/status"))))
check("GET /connection-mode", local.get("/connection-mode").json()["mode"] == "mobile_hub" and local.get("/mobile-hub/status").json()["running"] is True)
check("POST switches mode and reports the beacon", local.post("/connection-mode/desktop_hotspot").json()["mobile_hub_discovery"]["running"] is False and bridge.mode == "desktop_hotspot")
check("bad mode is a 422", local.post("/connection-mode/banana").status_code == 422)
bridge.stop()
check("stopping the bridge stops the beacon", not bridge.discovery.is_running())

# ---- Connections card
from ui.main_window import MainWindow  # noqa: E402

core.close()
(DATA / "connection_settings.json").write_text(json.dumps({"connection_mode": "mobile_hub"}))
w = MainWindow()
w.show()
w.resize(1250, 800)
w.navigator.go("settings")
for _ in range(10):
    qapp.processEvents()
page = w.pages_by_id["settings"]
b = w.core.bridge
b.hotspot = HotspotService(DATA, b.identity, backend=(ui_fb := FakeBackend()))


def pump(until, seconds=6):
    end = time.time() + seconds
    while time.time() < end and not until():
        qapp.processEvents()
        time.sleep(0.02)
    for _ in range(10):
        qapp.processEvents()


check("card starts in phone-hotspot mode with the hotspot controls hidden", b.mode == "mobile_hub" and page.hotspot_box.isHidden())
page.set_connection_mode("desktop_hotspot")
pump(lambda: b.mode == "desktop_hotspot")
check("choosing This PC's hotspot shows the hotspot controls", b.mode == "desktop_hotspot" and not page.hotspot_box.isHidden())
page.toggle_hotspot()
pump(lambda: page.hotspot_button.text() == "Stop hotspot")
creds = b.hotspot.credentials()
check("Start hotspot shows the name and password", ui_fb.on and creds["ssid"] in page.hotspot_status.text() and creds["passphrase"] in page.hotspot_status.text())
page.toggle_hotspot()
pump(lambda: page.hotspot_button.text() == "Start hotspot")
check("Stop hotspot turns it off", not ui_fb.on and page.hotspot_status.text() == "Off")
ui_fb.unavailable = True
page.toggle_hotspot()
pump(lambda: "no hotspot" in page.hotspot_status.text())
check("an unavailable hotspot shows its reason", "no hotspot here" in page.hotspot_status.text() and page.hotspot_button.isEnabled())
page.set_connection_mode("mobile_hub")
pump(lambda: b.mode == "mobile_hub")
check("switching back hides the hotspot controls", b.mode == "mobile_hub" and page.hotspot_box.isHidden())
w.close()

bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 10.1: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
