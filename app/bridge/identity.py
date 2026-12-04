"""Who this computer is, to a phone. Created once, kept in the data folder."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import secrets
import uuid
from pathlib import Path

log = logging.getLogger("chui.bridge")

PROTOCOL_VERSION = 1


class HostIdentity:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "host_identity.json"
        self.data = self._load_or_create()

    def _load_or_create(self) -> dict:
        try:
            if self.path.is_file():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if all(k in data for k in ("server_id", "server_name", "secret")):
                    return data
                log.warning("host_identity.json is incomplete; creating a new identity")
        except (OSError, ValueError):
            log.warning("host_identity.json is unreadable; creating a new identity")

        data = {
            "protocol_version": PROTOCOL_VERSION,
            "server_id": str(uuid.uuid4()),
            "server_name": platform.node() or "Chui-Mui",
            "secret": secrets.token_hex(32),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
        return data

    @property
    def server_id(self) -> str:
        return str(self.data["server_id"])

    @property
    def server_name(self) -> str:
        return str(self.data["server_name"])

    @property
    def fingerprint(self) -> str:
        raw = f"{self.data['server_id']}:{self.data['secret']}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def public(self) -> dict:
        # "app" stays "vaartaa" while the existing phone app still checks for it.
        return {
            "app": "vaartaa",
            "product": "chui-mui",
            "protocol_version": int(self.data.get("protocol_version", PROTOCOL_VERSION)),
            "server_id": self.server_id,
            "server_name": self.server_name,
            "fingerprint": self.fingerprint,
        }
