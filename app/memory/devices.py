"""Trusted mobile devices (pairing arrives in Batch 10).

Tokens are handed to the device once and stored only as hashes, so a copy
of the database cannot be used to impersonate a paired phone.
"""

from __future__ import annotations

from app.memory.database import Database
from app.security.tokens import hash_token


class TrustedDeviceRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def add_device(self, device_id: str, device_name: str, token: str) -> int:
        return self.db.execute_write(
            """INSERT INTO trusted_devices (device_id, device_name, token_hash, last_seen_at)
               VALUES (?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(device_id) DO UPDATE SET
                   device_name = excluded.device_name,
                   token_hash = excluded.token_hash,
                   last_seen_at = CURRENT_TIMESTAMP""",
            (device_id, device_name, hash_token(token)),
            return_lastrowid=True,
        )

    def get_by_device_id(self, device_id: str):
        return self.db.fetch_one("SELECT * FROM trusted_devices WHERE device_id = ?", (device_id,))

    def get_by_token(self, token: str):
        return self.db.fetch_one("SELECT * FROM trusted_devices WHERE token_hash = ?", (hash_token(token),))

    def get_all_devices(self):
        return self.db.fetch_all("SELECT * FROM trusted_devices ORDER BY created_at DESC, id DESC")

    def update_last_seen(self, device_id: str) -> bool:
        return self.db.execute_write(
            "UPDATE trusted_devices SET last_seen_at = CURRENT_TIMESTAMP WHERE device_id = ?", (device_id,)
        ) > 0

    def delete_device(self, device_id: str) -> bool:
        return self.db.execute_write("DELETE FROM trusted_devices WHERE device_id = ?", (device_id,)) > 0
