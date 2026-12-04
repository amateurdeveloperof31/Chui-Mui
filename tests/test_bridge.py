"""Batch 10 checks: pairing, the phone API, the model lock, the on/off server,
and the Connections card.

    python tests/test_bridge.py .          (from the project root)
"""
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["CHUI_ANIMATIONS"] = "0"
DATA = Path(tempfile.mkdtemp())
os.environ["CHUI_DATA_DIR"] = str(DATA)
os.environ["OLLAMA_MODEL"] = "stub"
os.environ["OLLAMA_CONTEXT_WINDOW"] = "2048"
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.services.ollama_client as svc  # noqa: E402

state = {"active": 0, "peak": 0, "delay": 0.0}


def fake_chat(self, messages, **kw):
    state["active"] += 1
    state["peak"] = max(state["peak"], state["active"])
    time.sleep(state["delay"])
    state["active"] -= 1
    return svc.ChatResult(content="Reply from the model.", prompt_tokens=40)


svc.OllamaClient.chat_with_usage = fake_chat
svc.OllamaClient.summarize = lambda self, *a, **k: "- summary"
svc.OllamaClient.is_online = lambda self: True
qapp = QApplication(sys.argv)

from app.bridge.api import create_app, iso_utc  # noqa: E402
from app.bridge.identity import HostIdentity  # noqa: E402
from app.bridge.pairing import PairingError, PairingService  # noqa: E402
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


core = build_core_context()
clock = [1000.0]
identity = HostIdentity(DATA)
pairing = PairingService(core.devices, identity, clock=lambda: clock[0])

# ---- identity
check("identity persists across restarts", HostIdentity(DATA).server_id == identity.server_id and HostIdentity(DATA).fingerprint == identity.fingerprint)
pub = identity.public()
check("public identity hides the secret, keeps the phone-compatible app name", "secret" not in pub and pub["app"] == "vaartaa" and pub["product"] == "chui-mui")
check("iso_utc marks UTC", iso_utc("2026-03-01 04:30:00") == "2026-03-01T04:30:00Z" and iso_utc(None) is None)

# ---- pairing
check("not active before start", not pairing.status()["active"] and raises(PairingError, lambda: pairing.register("000000", "d", "n")) is not None)
code = pairing.start()["pairing_code"]
check("code is 6 digits", len(code) == 6 and code.isdigit())
wrong = "000000" if code != "000000" else "111111"
check("a wrong code is refused but the code survives", raises(PairingError, lambda: pairing.register(wrong, "p1", "Pixel")) is not None and pairing.status()["active"])
reg = pairing.register(code, "p1", "Pixel")
check("right code pairs and returns a token", reg["success"] and len(reg["auth_token"]) > 30)
check("code is single use", raises(PairingError, lambda: pairing.register(code, "p2", "Other")) is not None)
row = core.devices.get_by_device_id("p1")
check("only a hash is stored", reg["auth_token"] not in str(dict(row)) and pairing.is_trusted("p1", reg["auth_token"]) and not pairing.is_trusted("p1", "nope"))
code = pairing.start()["pairing_code"]
clock[0] += 301
check("code expires after 5 minutes", raises(PairingError, lambda: pairing.register(code, "p3", "Late")) is not None)
code = pairing.start()["pairing_code"]
bad = "000000" if code != "000000" else "111111"
for _ in range(5):
    raises(PairingError, lambda: pairing.register(bad, "x", "x"))
check("five wrong guesses cancel the code, even the right one then fails", raises(PairingError, lambda: pairing.register(code, "p4", "Brute")) is not None)

# ---- API
app = create_app(core, pairing, identity, notify=lambda: state.__setitem__("notified", state.get("notified", 0) + 1))
remote = TestClient(app)
local = TestClient(app, client=("127.0.0.1", 50000))
creds = {"X-Vaartaa-Device-Id": "p1", "X-Vaartaa-Auth-Token": reg["auth_token"]}
creds2 = {"X-Chui-Device-Id": "p1", "X-Chui-Auth-Token": reg["auth_token"]}

check("identity is open", remote.get("/identity").json()["server_id"] == identity.server_id)
check("unpaired phone gets 401 on chats", remote.get("/chats").status_code == 401 and remote.get("/chats", headers={"X-Chui-Device-Id": "p1", "X-Chui-Auth-Token": "bad"}).status_code == 401)
check("paired phone passes with either header family", remote.get("/chats", headers=creds).status_code == 200 and remote.get("/chats", headers=creds2).status_code == 200)
check("this-computer endpoints refuse a phone", all(remote.request(m, u, headers=creds).status_code == 403 for m, u in (("POST", "/pairing/start"), ("GET", "/trusted-devices"), ("GET", "/pairing/status"))))
check("this computer needs no token", local.post("/pairing/start").status_code == 200 and local.get("/trusted-devices").status_code == 200)
code = local.post("/pairing/start").json()["pairing_code"]
phone = remote.post("/pairing/register", json={"pairing_code": code, "device_id": "p9", "device_name": "Galaxy"})
check("phone registers over HTTP", phone.status_code == 200 and phone.json()["auth_token"])
check("bad code over HTTP is a 400 with a reason", remote.post("/pairing/register", json={"pairing_code": "x", "device_id": "p8", "device_name": "N"}).status_code == 400)
check("verify endpoint", remote.post("/pairing/verify", json={"device_id": "p9", "auth_token": phone.json()["auth_token"]}).json() == {"trusted": True})

new = remote.post("/chat/new", json={"title": "From my phone"}, headers=creds).json()["chat"]
cid = new["id"]
check("phone creates a chat that uses the engine defaults", new["context_window"] == 2048 and new["created_at"].endswith("Z"))
sent = remote.post(f"/chat/{cid}/send", json={"message": "Hello"}, headers=creds)
check("send goes through the engine and replies", sent.status_code == 200 and sent.json()["response"] == "Reply from the model.")
msgs = remote.get(f"/chat/{cid}/messages", headers=creds).json()
check("messages stored with UTC timestamps", [m["role"] for m in msgs] == ["user", "assistant"] and msgs[0]["created_at"].endswith("Z"))
check("context numbers come from the engine", remote.get(f"/chat/{cid}", headers=creds).json()["context_used_tokens"] > 0)
stream = remote.post(f"/chat/{cid}/stream", json={"message": "Again"}, headers=creds)
check("stream endpoint returns the reply as text", stream.status_code == 200 and stream.text == "Reply from the model.")
check("rename works", remote.put(f"/chat/{cid}/title", json={"title": "Renamed"}, headers=creds).json()["chat"]["title"] == "Renamed")
check("empty message and unknown chat are rejected", remote.post(f"/chat/{cid}/send", json={"message": "  "}, headers=creds).status_code == 400
      and remote.post("/chat/9999/send", json={"message": "x"}, headers=creds).status_code == 404)
big = remote.post(f"/chat/{cid}/send", json={"message": "x" * 40000}, headers=creds)
check("a message too large for the window is a 409 with its kind", big.status_code == 409 and big.json()["kind"] == "message_too_large", big.text[:120])
chat_json = remote.get(f"/chat/{cid}", headers=creds).json()
status_json = remote.get("/status", headers=creds).json()
check("chat and message fields match what the phone app reads",
      isinstance(chat_json["id"], int) and chat_json["title"] and chat_json["updated_at"].endswith("Z") and chat_json["context_prompt_tokens"] > 0 and chat_json["context_window"] == 2048
      and all(isinstance(msgs[0][k], (int if k == "id" else str)) and msgs[0][k] for k in ("id", "role", "content", "created_at")), chat_json)
check("/status carries the fields the phone app reads (ollama, status, busy, chat_count)",
      status_json["ollama"] is True and status_json["status"] == "ready" and status_json["busy"] is False and isinstance(status_json["chat_count"], int), status_json)
check("pairing returns the identity the phone checks (app, protocol 1, server id, fingerprint)",
      phone.json()["identity"]["app"] == "vaartaa" and phone.json()["identity"]["protocol_version"] == 1 and phone.json()["identity"]["fingerprint"] == identity.fingerprint)
check("desktop is told when a phone changes chats", state.get("notified", 0) >= 3)

blocker = core.conversation.gate
blocker.acquire(cid, "replying")
busy = remote.post(f"/chat/{cid}/send", json={"message": "x"}, headers=creds)
check("a busy chat is a 409 busy, and cannot be deleted", busy.status_code == 409 and busy.json()["kind"] == "busy" and remote.delete(f"/chat/{cid}", headers=creds).status_code == 409)
blocker.release(cid)
check("delete works when free", remote.delete(f"/chat/{cid}", headers=creds).status_code == 200 and remote.get(f"/chat/{cid}", headers=creds).status_code == 404)

check("revoking a phone cuts it off", local.delete("/trusted-devices/p1").status_code == 200 and remote.get("/chats", headers=creds).status_code == 401)

# ---- one model call at a time
a = core.chats.create_chat("A")
b = core.chats.create_chat("B")
state["delay"], state["peak"] = 0.25, 0
threads = [threading.Thread(target=core.conversation.send, args=(c, "hi")) for c in (a, b)]
[t.start() for t in threads]
[t.join() for t in threads]
check("two chats never call the model at the same time", state["peak"] == 1, state["peak"])
state["delay"] = 0.0

# ---- the real on/off server
free = socket.socket()
free.bind(("127.0.0.1", 0))
port = free.getsockname()[1]
free.close()
bridge = BridgeService(core)
check("nothing listens before start", not bridge.is_running())
st = bridge.start(port=port)
check("start listens on the port", st.running and st.port == port)
r = httpx.get(f"http://127.0.0.1:{port}/identity", timeout=5)
check("a real HTTP request is answered", r.status_code == 200 and r.json()["server_id"] == bridge.identity.server_id)
check("a second server on the same port fails with a clear error", raises(BridgeError, lambda: BridgeService(core).start(port=port)) is not None)
bridge.stop()
try:
    httpx.get(f"http://127.0.0.1:{port}/identity", timeout=2)
    still = True
except httpx.HTTPError:
    still = False
check("stop closes the port", not still and not bridge.is_running())

# ---- Connections card
from ui.main_window import MainWindow  # noqa: E402

core.close()
w = MainWindow()
w.show()
w.resize(1250, 800)
w.navigator.go("settings")
for _ in range(10):
    qapp.processEvents()
page = w.pages_by_id["settings"]
w.core.config.bridge_port = port
check("card starts Off with no phones", page.bridge_status.text() == "Off" and not page.pair_button.isEnabled())
page.toggle_bridge()
end = time.time() + 8
while time.time() < end and not w.core.bridge.is_running():
    qapp.processEvents()
    time.sleep(0.02)
for _ in range(20):
    qapp.processEvents()
    time.sleep(0.01)
check("Turn on starts the bridge, shows addresses, enables pairing and remembers the choice",
      w.core.bridge.is_running() and page.bridge_status.text().startswith("On") and page.pair_button.isEnabled() and w.core.config.bridge_enabled and page.bridge_button.text() == "Turn off", page.bridge_status.text())
shown = []
import ui.components.dialogs as dialogs  # noqa: E402
dialogs.notice = lambda parent, title, message: shown.append((title, message))
page.pair_phone()
check("Pair a phone shows a code", shown and shown[0][0] == "Pair a phone" and "Code:" in shown[0][1])
w.core.bridge.pairing.cancel()
page.toggle_bridge()
end = time.time() + 8
while time.time() < end and w.core.bridge.is_running():
    qapp.processEvents()
    time.sleep(0.02)
for _ in range(20):
    qapp.processEvents()
    time.sleep(0.01)
check("Turn off stops it", not w.core.bridge.is_running() and page.bridge_status.text() == "Off" and not w.core.config.bridge_enabled)
w.grab().save("/tmp/shots/b10_connections.png")
w.close()

bad = [r for r in results if not r[1]]
for n, ok, d in results:
    print(("PASS " if ok else "FAIL ") + n + (f"   [{d}]" if d and not ok else ""))
print(f"\nBATCH 10: {len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
