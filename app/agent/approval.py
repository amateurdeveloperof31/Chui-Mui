"""Asking the person before a tool runs.

The agent loop runs on a worker thread. When a tool needs a yes, it posts an
``ApprovalRequest`` and waits; the UI shows the question and answers it.
Stopping, or waiting too long, counts as No.
"""

from __future__ import annotations

import enum
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

APPROVAL_TIMEOUT_SECONDS = 300


class Decision(str, enum.Enum):
    DENY = "deny"
    ALLOW_ONCE = "once"
    ALLOW_CHAT = "chat"     # for the rest of this chat (never offered for dangerous tools)


@dataclass(frozen=True)
class ApprovalRequest:
    tool: str
    risk: str
    summary: str
    args: dict
    chat_id: int
    can_remember: bool


class PendingApproval:
    """One question waiting for an answer."""

    def __init__(self, request: ApprovalRequest) -> None:
        self.request = request
        self._event = threading.Event()
        self._decision = Decision.DENY

    def answer(self, decision: Decision) -> None:
        if not self._event.is_set():
            self._decision = decision
            self._event.set()

    def wait(self, cancelled: Callable[[], bool], timeout: float = APPROVAL_TIMEOUT_SECONDS) -> Decision:
        deadline = time.monotonic() + timeout
        while not self._event.wait(0.1):
            if cancelled() or time.monotonic() > deadline:
                self._event.set()
                return Decision.DENY
        return self._decision


@dataclass
class AgentHooks:
    """What the caller (the desktop chat) provides to a run."""

    ask: Callable[[PendingApproval], None]          # show the question; answer it later
    cancelled: Callable[[], bool]
    status: Callable[[str], None] = lambda _text: None
    # Progress of one action, for the job cards in the chat: a dict with
    # id, state, summary, tool, detail.
    job: Callable[[dict], None] = lambda _event: None
