"""Owns the bridge: identity, pairing, and the on/off HTTP server.

Nothing listens on the network until ``start`` is called, and ``stop`` shuts
the server down cleanly. Listeners (the desktop UI) are told when a phone
changed chats; they are called from the server's threads, so they must hand
over to their own thread (Qt signals do).
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import uvicorn

from app.bridge.api import create_app
from app.bridge.discovery import DiscoveryBeacon
from app.bridge.hotspot import HotspotService
from app.bridge.identity import HostIdentity
from app.bridge.pairing import PairingService
from app.core.errors import ChuiError

log = logging.getLogger("chui.bridge")

START_TIMEOUT = 5.0
MODES = ("mobile_hub", "desktop_hotspot")
DEFAULT_MODE = "mobile_hub"


class BridgeError(ChuiError):
    """The bridge could not start (for example the port is taken)."""


@dataclass(frozen=True)
class BridgeStatus:
    running: bool
    port: int | None
    addresses: list[str]
    error: str = ""


def lan_addresses() -> list[str]:
    """This computer's IPv4 addresses on the local network (no traffic is sent)."""
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("10.255.255.255", 1))
            found.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    result: list[str] = []
    for address in found:
        if not address.startswith("127.") and address != "0.0.0.0" and address not in result:
            result.append(address)
    return result


class BridgeService:
    def __init__(self, core) -> None:
        self._core = core
        self.identity = HostIdentity(core.config.data_dir)
        self.pairing = PairingService(core.devices, self.identity)
        self.hotspot = HotspotService(core.config.data_dir, self.identity)
        self.discovery = DiscoveryBeacon(self.identity, lambda: self._port or core.config.bridge_port)
        self._mode_path = Path(core.config.data_dir) / "connection_settings.json"
        self._mode = self._load_mode()
        self._listeners: list[Callable[[], None]] = []
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._port: int | None = None
        self._error = ""
        self._lock = threading.Lock()

    # ------------------------------------------------------------ events

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # noqa: BLE001 - a UI listener must never break a phone request
                log.exception("Bridge listener failed")

    # ------------------------------------------------------------ connection mode
    # mobile_hub: the computer and phone share a network (the phone's hotspot or any Wi-Fi);
    #             the computer announces itself so the phone finds it.
    # desktop_hotspot: the computer hosts the Wi-Fi; the phone joins it and types the address.

    @property
    def mode(self) -> str:
        return self._mode

    def _load_mode(self) -> str:
        try:
            mode = json.loads(self._mode_path.read_text(encoding="utf-8")).get("connection_mode")
            return mode if mode in MODES else DEFAULT_MODE
        except (OSError, ValueError, AttributeError):
            return DEFAULT_MODE

    def set_mode(self, mode: str) -> str:
        if mode not in MODES:
            raise BridgeError(f"Unknown connection mode '{mode}'. Use mobile_hub or desktop_hotspot.")
        if mode == "mobile_hub":
            try:
                self.hotspot.stop_for_mode_switch()
            except ChuiError as error:
                raise BridgeError(f"Could not leave Desktop Hotspot mode because the hotspot could not be stopped: {error}") from error
        self._mode = mode
        self._mode_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._mode_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"connection_mode": mode}, indent=2), encoding="utf-8")
        os.replace(tmp, self._mode_path)
        self._sync_discovery()
        return mode

    def _sync_discovery(self) -> None:
        """The beacon runs only while the bridge is on and the mode is mobile_hub."""
        if self.is_running() and self._mode == "mobile_hub":
            self.discovery.start()
        else:
            self.discovery.stop()

    # ------------------------------------------------------------ lifecycle

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._server is not None and self._server.started

    def status(self) -> BridgeStatus:
        running = self.is_running()
        return BridgeStatus(running, self._port if running else None, lan_addresses() if running else [], self._error)

    def start(self, port: int | None = None, host: str = "0.0.0.0") -> BridgeStatus:
        with self._lock:
            if self.is_running():
                return self.status()

            port = int(port or self._core.config.bridge_port)
            app = create_app(self._core, self.pairing, self.identity, self._notify, network=self)
            config = uvicorn.Config(app, host=host, port=port, log_level="warning", log_config=None, lifespan="off")
            server = uvicorn.Server(config)
            failure: list[str] = []

            def run() -> None:
                try:
                    server.run()
                except SystemExit:
                    failure.append(f"Port {port} is already in use or can't be opened.")
                except Exception as error:  # noqa: BLE001
                    log.exception("Bridge server crashed")
                    failure.append(str(error))

            thread = threading.Thread(target=run, name="ChuiMuiBridge", daemon=True)
            thread.start()

            deadline = time.monotonic() + START_TIMEOUT
            while time.monotonic() < deadline and not server.started and thread.is_alive():
                time.sleep(0.05)

            if not server.started:
                server.should_exit = True
                self._error = failure[0] if failure else f"The bridge did not start on port {port}."
                log.warning("Bridge failed to start: %s", self._error)
                raise BridgeError(self._error)

            self._server, self._thread, self._port, self._error = server, thread, port, ""
            log.info("Bridge listening on %s:%s", host, port)
            self._sync_discovery()
            return self.status()

    def stop(self) -> None:
        with self._lock:
            server, thread = self._server, self._thread
            self._server, self._thread, self._port = None, None, None
            self.pairing.cancel()
        self.discovery.stop()
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=5.0)
        log.info("Bridge stopped")
