"""Mobile Hub discovery: tell phones on the same network that this computer is here.

A small UDP beacon is broadcast every couple of seconds. The wire format is
the one the Vaartaa phone app already listens for (marker ``VRT1``, port
42151), except that ``api_port`` now carries the real bridge port.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
import threading
from collections.abc import Callable

log = logging.getLogger("chui.bridge")

DISCOVERY_PORT = 42151
BEACON_INTERVAL_SECONDS = 2.0


def broadcast_targets(interfaces: dict | None = None) -> list[str]:
    """Broadcast addresses of this computer's private networks, plus the global one."""
    if interfaces is None:
        import psutil

        interfaces = psutil.net_if_addrs()
    targets = {"255.255.255.255"}
    for addresses in interfaces.values():
        for address in addresses:
            if address.family != socket.AF_INET or not address.address or not address.netmask:
                continue
            try:
                interface = ipaddress.ip_interface(f"{address.address}/{address.netmask}")
            except ValueError:
                continue
            ip = interface.ip
            if ip.is_loopback or ip.is_link_local or not ip.is_private or interface.network.num_addresses <= 2:
                continue
            targets.add(str(interface.network.broadcast_address))
    return sorted(targets)


class DiscoveryBeacon:
    def __init__(
        self,
        identity,
        port_provider: Callable[[], int],
        targets: Callable[[], list[str]] = broadcast_targets,
        interval: float = BEACON_INTERVAL_SECONDS,
        discovery_port: int = DISCOVERY_PORT,
    ) -> None:
        self._identity = identity
        self._port_provider = port_provider
        self._targets = targets
        self._interval = interval
        self._discovery_port = discovery_port
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._socket: socket.socket | None = None
        self._last_targets: list[str] = []

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self.is_running():
                return
            self._stop.clear()
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self._socket = udp
            self._thread = threading.Thread(target=self._loop, name="ChuiMuiDiscovery", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            udp, thread = self._socket, self._thread
            self._socket, self._thread = None, None
        if udp is not None:
            try:
                udp.close()
            except OSError:
                pass
        if thread is not None:
            thread.join(timeout=2.0)

    def status(self) -> dict:
        return {"running": self.is_running(), "port": self._discovery_port, "targets": list(self._last_targets)}

    def beacon(self) -> bytes:
        info = self._identity.public()
        data = {
            "marker": "VRT1",
            "type": "beacon",
            "protocol": 1,
            "service": "vaartaa-desktop",
            "api_port": int(self._port_provider()),
            "server_id": info["server_id"],
            "server_name": info["server_name"],
            "fingerprint": info["fingerprint"],
        }
        return json.dumps(data, separators=(",", ":")).encode("utf-8")

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                payload = self.beacon()
                targets = self._targets()
                self._last_targets = targets
                udp = self._socket
                if udp is not None:
                    for target in targets:
                        try:
                            udp.sendto(payload, (target, self._discovery_port))
                        except OSError:
                            continue
            except Exception:  # noqa: BLE001 - a beacon must never take the app down
                log.exception("Discovery beacon failed")
            self._stop.wait(self._interval)
