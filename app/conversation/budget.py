"""All context arithmetic, derived from one number: the chat's window ``W``.

Pure functions, no I/O. Everything else in the engine asks this module
what fits and what state a chat is in.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

MIN_WINDOW = 1024


class GuardState(str, Enum):
    OK = "ok"
    COMPACTING = "compacting"            # over soft limit: reply goes ahead, compact after
    TIGHT = "tight"                      # close to the hard limit
    NEEDS_COMPACTION = "needs_compaction"  # over hard limit: compact first
    BLOCKED = "blocked"                  # still over after compaction
    MESSAGE_TOO_LARGE = "message_too_large"


@dataclass(frozen=True)
class Ratios:
    """Shares of the window. Defaults are the tested ones; Settings can change them."""

    reserve: float = 0.15
    soft: float = 0.70
    target: float = 0.50
    summary: float = 0.15
    seed: float = 0.10
    pins: float = 0.10

    @classmethod
    def from_config(cls, config) -> "Ratios":
        return cls(
            reserve=config.budget_reserve,
            soft=config.budget_soft,
            target=config.budget_target,
            summary=config.budget_summary,
            seed=config.budget_seed,
            pins=config.budget_pins,
        )


@dataclass(frozen=True)
class Budget:
    window: int
    reply_reserve: int
    hard_limit: int
    soft_limit: int
    target: int
    summary_cap: int
    seed_size: int
    pins_cap: int
    fixed_cap: int          # system + pins + summary may use at most this
    tight_from: int

    @classmethod
    def for_window(cls, window: int, ratios: Ratios | None = None) -> "Budget":
        r = ratios or Ratios()
        w = max(MIN_WINDOW, int(window))
        reserve = min(max(int(w * r.reserve), 512), 4096)
        hard = w - reserve
        return cls(
            window=w,
            reply_reserve=reserve,
            hard_limit=hard,
            soft_limit=int(w * r.soft),
            target=int(w * r.target),
            summary_cap=min(max(int(w * r.summary), 256), 3000),
            seed_size=min(max(int(w * r.seed), 200), 2000),
            pins_cap=int(w * r.pins),
            fixed_cap=int(w * 0.40),
            tight_from=int(hard * 0.90),
        )

    def slot_cap(self, slots: int) -> int:
        """Hard size of one chapter when the summary budget is split evenly."""
        return max(64, self.summary_cap // max(1, int(slots)))

    def state(self, prompt_tokens: int, *, compaction_failed: bool = False) -> GuardState:
        if prompt_tokens > self.hard_limit:
            return GuardState.BLOCKED if compaction_failed else GuardState.NEEDS_COMPACTION
        if prompt_tokens >= self.soft_limit:
            return GuardState.COMPACTING
        if prompt_tokens >= self.tight_from:
            return GuardState.TIGHT
        return GuardState.OK

    def message_fits(self, fixed_tokens: int, message_tokens: int) -> bool:
        """Can the new message ever fit next to the fixed parts?"""
        return fixed_tokens + message_tokens <= self.hard_limit

    def band(self, prompt_tokens: int) -> str:
        """Colour band for the meter: ok / warn / danger."""
        if prompt_tokens > self.hard_limit * 0.9:
            return "danger"
        if prompt_tokens >= self.soft_limit:
            return "warn"
        return "ok"
