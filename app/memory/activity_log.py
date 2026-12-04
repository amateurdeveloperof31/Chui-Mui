"""A small, local log of what Chui-Mui did, shown in Home > Recent Activity.

Lives in the shared database (``activity_log`` table). The log is capped so
it never grows without bound. The agent layer (Batch 11) writes tool
actions here too, which makes it the audit trail.
"""

from __future__ import annotations

from app.memory.database import Database

MAX_ENTRIES = 500


class ActivityLog:
    def __init__(self, database: Database) -> None:
        self.db = database

    def record(self, kind: str, title: str, detail: str = "") -> int:
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO activity_log (kind, title, detail) VALUES (?, ?, ?)",
                (kind, title, detail),
            )
            conn.execute(
                "DELETE FROM activity_log WHERE id <= (SELECT MAX(id) FROM activity_log) - ?",
                (MAX_ENTRIES,),
            )
            return int(cursor.lastrowid)

    def recent(self, limit: int = 5):
        return self.db.fetch_all(
            "SELECT id, kind, title, detail, created_at FROM activity_log ORDER BY id DESC LIMIT ?",
            (int(limit),),
        )
