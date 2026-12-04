"""Builds the prompt for one chat: what the model actually sees.

Order: system prompt, pinned facts, memory (seed/summary/chapters), recent
messages after the marker, the new message. The new message and the latest
exchange always go in; older messages are dropped oldest-first when the
prompt would pass the hard limit.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field

from app.attachments.store import AttachmentStore
from app.conversation import tokens
from app.conversation.budget import Budget

PINS_HEADER = (
    "Pinned memory for this chat.\n"
    "Treat these as important unless the user corrects them.\n\n"
)
MEMORY_HEADER = (
    "Persistent memory from earlier in this chat follows. It is a compact derived summary, "
    "not a direct user message. Use it only when relevant. The user's newest messages override it.\n\n"
)


@dataclass
class Turn:
    id: int
    role: str
    content: str
    image_names: list[str] = field(default_factory=list)
    image_paths: list[str] = field(default_factory=list)


@dataclass
class Prompt:
    messages: list[dict]
    estimated_tokens: int
    fixed_tokens: int          # system + pins + memory (memory counted at its reserve)
    memory_tokens: int
    pins_tokens: int
    included_ids: list[int]
    dropped: int               # unsummarised messages left out to fit
    sent_chars: int
    image_count: int


def pins_text(pins: list[str]) -> str:
    return PINS_HEADER + "\n".join(f"- {p}" for p in pins) if pins else ""


def memory_text(parts: list[str]) -> str:
    body = "\n\n".join(p.strip() for p in parts if p and p.strip())
    return MEMORY_HEADER + body if body else ""


class Assembler:
    def __init__(self, store: AttachmentStore) -> None:
        self._store = store

    def build(
        self,
        *,
        budget: Budget,
        cpt: float,
        system_prompt: str,
        pins: list[str],
        memory_parts: list[str],
        memory_reserve: int,
        turns: list[Turn],
        new_text: str,
        new_image_paths: list[str] | None = None,
        load_images: bool = True,
    ) -> Prompt:
        new_images = list(new_image_paths or [])
        system_t = tokens.estimate_message(system_prompt, cpt) if system_prompt else 0
        pins_body = pins_text(pins)
        pins_t = tokens.estimate_message(pins_body, cpt) if pins_body else 0
        mem_body = memory_text(memory_parts)
        mem_actual = tokens.estimate_message(mem_body, cpt) if mem_body else 0
        mem_t = max(mem_actual, memory_reserve)
        fixed = system_t + pins_t + mem_t

        new_t = tokens.estimate_message(new_text, cpt, len(new_images))
        room = budget.hard_limit - fixed - new_t

        def cost(turn: Turn) -> int:
            return tokens.estimate_message(turn.content, cpt, len(turn.image_paths))

        # Newest first while it fits; the latest exchange is always kept.
        kept: list[Turn] = []
        used = 0
        for index, turn in enumerate(reversed(turns)):
            c = cost(turn)
            if index >= 2 and used + c > room:
                break
            kept.append(turn)
            used += c
        kept.reverse()
        dropped = len(turns) - len(kept)

        out: list[dict] = []
        chars = 0
        images_total = len(new_images)
        if system_prompt:
            out.append({"role": "system", "content": system_prompt})
            chars += len(system_prompt)
        if pins_body:
            out.append({"role": "system", "content": pins_body})
            chars += len(pins_body)
        if mem_body:
            out.append({"role": "system", "content": mem_body})
            chars += len(mem_body)

        for turn in kept:
            item: dict = {"role": turn.role, "content": turn.content}
            if turn.image_paths:
                images_total += len(turn.image_paths)
                if load_images:
                    item["images"] = [self._encode(p) for p in turn.image_paths]
            out.append(item)
            chars += len(turn.content)

        new_item: dict = {"role": "user", "content": new_text}
        if new_images and load_images:
            new_item["images"] = [self._encode(p) for p in new_images]
        out.append(new_item)
        chars += len(new_text)

        total = fixed + used + new_t
        return Prompt(
            messages=out,
            estimated_tokens=total,
            fixed_tokens=fixed,
            memory_tokens=mem_t,
            pins_tokens=pins_t,
            included_ids=[t.id for t in kept],
            dropped=dropped,
            sent_chars=chars,
            image_count=images_total,
        )

    def _encode(self, relative_path: str) -> str:
        return base64.b64encode(self._store.read_bytes(relative_path)).decode("ascii")
