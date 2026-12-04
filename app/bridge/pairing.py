"""Pairing a phone: a short-lived one-time code, then a token kept as a hash.

* The code is 6 digits, valid for 5 minutes, works once, and is thrown away
  after 5 wrong guesses, so it can't be brute-forced.
* The token handed to the phone is stored only as a hash (Batch 5).
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections.abc import Callable

from app.bridge.identity import HostIdentity
from app.core.errors import ChuiError
from app.memory.devices import TrustedDeviceRepository
from app.security.tokens import new_token, tokens_match

log = logging.getLogger("chui.bridge")

CODE_LIFETIME_SECONDS = 300
MAX_WRONG_GUESSES = 5


class PairingError(ChuiError):
    """The code was wrong, expired, or not active."""


class PairingService:
    def __init__(
        self,
        devices: TrustedDeviceRepository,
        identity: HostIdentity,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._devices = devices
        self._identity = identity
        self._clock = clock
        self._lock = threading.Lock()
        self._code: str | None = None
        self._expires = 0.0
        self._wrong = 0

    # ------------------------------------------------------------ code

    def start(self) -> dict:
        with self._lock:
            self._code = f"{secrets.randbelow(1_000_000):06d}"
            self._expires = self._clock() + CODE_LIFETIME_SECONDS
            self._wrong = 0
            return {"pairing_code": self._code, "expires_in": CODE_LIFETIME_SECONDS, "identity": self._identity.public()}

    def cancel(self) -> None:
        with self._lock:
            self._code = None

    def status(self) -> dict:
        with self._lock:
            active = self._active()
            return {"active": active, "expires_in": max(0, int(self._expires - self._clock())) if active else 0}

    def _active(self) -> bool:
        return self._code is not None and self._clock() < self._expires

    # ------------------------------------------------------------ register / verify

    def register(self, code: str, device_id: str, device_name: str) -> dict:
        device_id, device_name = device_id.strip(), device_name.strip()
        if not device_id or not device_name:
            raise PairingError("The phone must send its id and name.")

        with self._lock:
            if not self._active():
                self._code = None
                raise PairingError("Pairing is not active. Start it on the computer first.")
            if not secrets.compare_digest(str(code).strip(), self._code or ""):
                self._wrong += 1
                if self._wrong >= MAX_WRONG_GUESSES:
                    self._code = None
                    log.warning("Pairing code cancelled after %s wrong guesses", self._wrong)
                    raise PairingError("Too many wrong codes. Start pairing again.")
                raise PairingError("That code isn't right.")
            self._code = None                      # single use

        token = new_token()
        self._devices.add_device(device_id, device_name, token)
        log.info("Paired device %s (%s)", device_name, device_id)
        return {"success": True, "device_id": device_id, "device_name": device_name, "auth_token": token, "identity": self._identity.public()}

    def is_trusted(self, device_id: str, token: str) -> bool:
        if not device_id or not token:
            return False
        row = self._devices.get_by_device_id(device_id)
        return row is not None and tokens_match(token, str(row["token_hash"]))

    def verify(self, device_id: str, token: str) -> bool:
        if not self.is_trusted(device_id, token):
            return False
        self._devices.update_last_seen(device_id)
        return True

    # ------------------------------------------------------------ devices

    def devices(self) -> list[dict]:
        return [
            {"device_id": r["device_id"], "device_name": r["device_name"], "created_at": r["created_at"], "last_seen_at": r["last_seen_at"]}
            for r in self._devices.get_all_devices()
        ]

    def revoke(self, device_id: str) -> bool:
        return self._devices.delete_device(device_id)
