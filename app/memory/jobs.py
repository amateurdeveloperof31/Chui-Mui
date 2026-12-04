"""Jobs: what Chui-Mui did on the computer for a message (the cards in a chat).

Each row belongs to the message that asked for it, so a chat can show the
cards in place when it is opened again, and the model can be told on later
turns what was already done.
"""

from __future__ import annotations

from app.memory.database import Database

MAX_DETAIL = 400


class JobRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def add_jobs(self, chat_id: int, message_id: int, jobs) -> None:
        for job in jobs:
            self.db.execute_write(
                "INSERT INTO chat_jobs (chat_id, message_id, tool, summary, state, detail) VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, message_id, str(job.tool), str(job.summary)[:300], str(job.state), str(job.detail)[:MAX_DETAIL]),
            )

    def for_chat(self, chat_id: int) -> dict[int, list]:
        """message id -> its job rows, oldest first."""
        out: dict[int, list] = {}
        for row in self.db.fetch_all("SELECT * FROM chat_jobs WHERE chat_id = ? ORDER BY id ASC", (chat_id,)):
            out.setdefault(int(row["message_id"]), []).append(row)
        return out
