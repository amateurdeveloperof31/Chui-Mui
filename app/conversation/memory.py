"""Context memory: loading a chat's state, compaction, and new-chat seeds.

Two modes, chosen per chat when it is created:

* ``rolling`` - one summary; each compaction rewrites it (old summary +
  newly aged-out messages). The oldest detail slowly degrades.
* ``slots``   - up to N immutable chapters; each compaction summarises
  only the new batch. When all slots are full the chat should continue
  in a new one.

In both modes ``chat_memories.covered_through_message_id`` is the marker:
the summary/chapters stand for everything up to it. A summary and its
marker are always committed in one transaction.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from app.conversation import tokens
from app.conversation.assembler import Turn
from app.conversation.budget import Budget, Ratios
from app.core.errors import MemorySummaryError

log = logging.getLogger("chui.memory")

MAX_PASSES = 4
MIN_TAIL_MESSAGES = 2
TAIL_SHARE_OF_TARGET = 0.30
ROLLING_NUDGE_PASSES = 5

ROLLING_SYSTEM = (
    "You maintain the long-term memory of a private chat between a user and an assistant. "
    "Write ONLY the updated memory, as compact Markdown with these headings: "
    "## Facts and decisions, ## Preferences, ## Open items, ## Story so far. "
    "Keep earlier details unless the new conversation contradicts them. Never invent anything. "
    "Drop greetings and filler. Do not address the user."
)
CHAPTER_SYSTEM = (
    "You summarise one stretch of a private chat between a user and an assistant into a compact, "
    "self-contained chapter of Markdown bullets: durable facts, decisions, preferences, open tasks. "
    "Never invent anything. Drop greetings and filler. Write ONLY the chapter."
)
SEED_SYSTEM = (
    "You write the opening memory for a NEW chat that continues an earlier one. "
    "Condense everything below into compact Markdown bullets: who the user is, durable facts, "
    "decisions, preferences, open tasks, and where the conversation stood. Never invent anything. "
    "Write ONLY the memory."
)


@dataclass
class ChatState:
    chat_id: int
    window: int
    budget: Budget
    cpt: float
    mode: str
    slots: int
    marker: int
    seeds: list[str]
    summary: str
    chapters: list[str]
    passes: int
    pins: list[str]
    turns: list[Turn] = field(default_factory=list)

    @property
    def memory_parts(self) -> list[str]:
        body = [self.summary] if self.mode == "rolling" else self.chapters
        return [*self.seeds, *[b for b in body if b.strip()]]

    def memory_tokens(self) -> int:
        text = "\n\n".join(self.memory_parts)
        return tokens.estimate(text, self.cpt) if text else 0

    def seed_tokens(self) -> int:
        return sum(tokens.estimate(s, self.cpt) for s in self.seeds)

    def summary_room(self) -> int:
        """Tokens one rolling summary may use, after any seed."""
        return max(64, self.budget.summary_cap - self.seed_tokens())

    def chapter_cap(self) -> int:
        return max(64, (self.budget.summary_cap - self.seed_tokens()) // max(1, self.slots))

    def turn_tokens(self, turn: Turn) -> int:
        return tokens.estimate_message(turn.content, self.cpt, len(turn.image_paths))


@dataclass
class CompactionResult:
    passes: int = 0
    compacted: bool = False
    slots_full: bool = False
    error: str | None = None


def transcript(turns: list[Turn]) -> str:
    lines = []
    for turn in turns:
        who = "User" if turn.role == "user" else "Assistant"
        extra = "".join(f" [image: {n}]" for n in turn.image_names)
        lines.append(f"{who}:{extra} {turn.content.strip()}")
    return "\n".join(lines)


def _tidy(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("markdown"):
            text = text[8:].strip()
    return text


def _fit(text: str, cap: int, cpt: float) -> str:
    """Trim to ``cap`` tokens on a line, then word, boundary."""
    if tokens.estimate(text, cpt) <= cap:
        return text
    kept: list[str] = []
    for line in text.splitlines():
        trial = "\n".join([*kept, line])
        if tokens.estimate(trial, cpt) > cap:
            break
        kept.append(line)
    if kept:
        return "\n".join(kept).strip()
    return text[: int(cap * cpt)].rsplit(" ", 1)[0].strip()


class MemoryManager:
    def __init__(self, *, config, chat_repo, message_repo, attachment_repo, memory_repo, ollama, model_lock=None,
                 job_repo=None) -> None:
        self._model_lock = model_lock or threading.Lock()
        self.jobs = job_repo
        self._config = config
        self._chats = chat_repo
        self._messages = message_repo
        self._attachments = attachment_repo
        self._memory = memory_repo
        self._ollama = ollama

    # ------------------------------------------------------------ state

    def load(self, chat_id: int) -> ChatState:
        chat = self._chats.get_chat(chat_id)
        window = self._chats.stamp_window(chat_id, self._config.ollama_context_window)
        memory = self._memory.get_memory(chat_id)
        marker = int(memory["covered_through_message_id"]) if memory else 0
        chapters = self._memory.get_chapters(chat_id)

        rows = self._messages.get_messages_after(chat_id, marker)
        attached = self._attachments.get_for_messages([int(r["id"]) for r in rows])
        turns = [
            Turn(
                id=int(r["id"]),
                role=str(r["role"]),
                content=str(r["content"]),
                image_names=[str(a["original_filename"]) for a in attached.get(int(r["id"]), [])],
                image_paths=[str(a["storage_path"]) for a in attached.get(int(r["id"]), [])],
            )
            for r in rows
        ]
        self._add_job_notes(chat_id, turns)

        return ChatState(
            chat_id=chat_id,
            window=window,
            budget=Budget.for_window(window, Ratios.from_config(self._config)),
            cpt=self._chats.get_chars_per_token(chat_id) or tokens.DEFAULT_CHARS_PER_TOKEN,
            mode=str(chat["memory_mode"]),
            slots=int(chat["memory_slots"]),
            marker=marker,
            seeds=[str(c["summary_text"]) for c in chapters if c["kind"] == "seed"],
            summary=str(memory["summary_text"]) if memory else "",
            chapters=[str(c["summary_text"]) for c in chapters if c["kind"] == "chapter"],
            passes=int(memory["passes"]) if memory else 0,
            pins=[str(p["content"]) for p in self._memory.get_active_pins(chat_id)],
            turns=turns,
        )

    def _add_job_notes(self, chat_id: int, turns: list[Turn]) -> None:
        """The model sees, on later turns, what was already done on the computer:
        one line per action, put at the start of the reply that followed it."""
        if self.jobs is None or not turns:
            return
        try:
            by_message = self.jobs.for_chat(chat_id)
        except Exception:  # noqa: BLE001 - notes are a help, never a blocker
            log.warning("Couldn't read the chat's jobs", exc_info=True)
            return
        if not by_message:
            return
        for index, turn in enumerate(turns):
            rows = by_message.get(turn.id)
            if not rows or turn.role != "user":
                continue
            lines = []
            for row in rows:
                line = f"- {row['summary']} ({row['state']}"
                if row["detail"] and row["state"] != "done":
                    line += f": {str(row['detail'])[:160]}"
                lines.append(line + ")")
            note = "[Actions I took on the computer for this:\n" + "\n".join(lines) + "]\n\n"
            reply = turns[index + 1] if index + 1 < len(turns) and turns[index + 1].role == "assistant" else None
            if reply is not None:
                turns[index + 1] = Turn(reply.id, reply.role, note + reply.content, reply.image_names, reply.image_paths)

    # ------------------------------------------------------------ compaction

    def projected_tokens(self, st: ChatState, system_tokens: int = 0) -> int:
        pins = tokens.estimate("\n".join(st.pins), st.cpt) + (tokens.MESSAGE_OVERHEAD if st.pins else 0)
        memory = max(st.memory_tokens(), st.budget.summary_cap)
        return system_tokens + pins + memory + sum(st.turn_tokens(t) for t in st.turns)

    def compact(self, chat_id: int, *, system_tokens: int = 0, is_cancelled=lambda: False) -> CompactionResult:
        result = CompactionResult()

        for _ in range(MAX_PASSES):
            if is_cancelled():
                break
            st = self.load(chat_id)
            if self.projected_tokens(st, system_tokens) <= st.budget.target:
                break

            if st.mode == "slots" and len(st.chapters) >= st.slots:
                result.slots_full = True
                break

            segment = self._select_segment(st)
            if not segment:
                break

            try:
                if st.mode == "rolling":
                    self._rolling_pass(st, segment)
                else:
                    self._chapter_pass(st, segment)
            except Exception as exc:  # noqa: BLE001 - the old memory stays; try again later
                log.warning("Compaction failed for chat %s: %s", chat_id, exc)
                result.error = str(exc)
                break

            result.passes += 1
            result.compacted = True

        return result

    def _select_segment(self, st: ChatState) -> list[Turn]:
        keep_tokens = int(st.budget.target * TAIL_SHARE_OF_TARGET)
        tail: list[Turn] = []
        used = 0
        for turn in reversed(st.turns):
            if len(tail) >= MIN_TAIL_MESSAGES and used + st.turn_tokens(turn) > keep_tokens:
                break
            tail.append(turn)
            used += st.turn_tokens(turn)

        segment = st.turns[: len(st.turns) - len(tail)]
        while segment and segment[-1].role == "user":      # never split a question from its answer
            segment.pop()
        if len(segment) < 2:
            return []

        # The model must be able to read the input inside the chat's window.
        cap = st.summary_room() if st.mode == "rolling" else st.chapter_cap()
        limit_chars = int(max(200, st.window - cap - 600) * st.cpt * 0.8)
        limit_chars -= len(st.summary) if st.mode == "rolling" else 0
        while len(segment) > 2 and len(transcript(segment)) > limit_chars:
            segment.pop()
        while segment and segment[-1].role == "user":
            segment.pop()
        return segment if len(segment) >= 2 else []

    def _summarise(self, system: str, prompt: str, cap: int, st: ChatState, input_tokens: int) -> str:
        words = max(30, int(cap * 0.75))
        last = ""
        for attempt, share in enumerate((1.0, 0.6)):
            ask = f"{prompt}\n\nTarget length: about {int(words * share)} words. Never exceed {int(words * 1.1 * share)} words."
            with self._model_lock:
                reply = self._ollama.summarize(system, ask, num_ctx=st.window, max_tokens=int(cap * 1.25))
            text = _tidy(reply)
            if not text:
                raise MemorySummaryError("The model returned an empty summary.")
            last = text
            if tokens.estimate(text, st.cpt) <= cap:
                break
        text = _fit(last, cap, st.cpt)
        if tokens.estimate(text, st.cpt) >= max(input_tokens, 1):
            raise MemorySummaryError("The summary was not shorter than what it replaces.")
        return text

    def _rolling_pass(self, st: ChatState, segment: list[Turn]) -> None:
        cap = st.summary_room()
        body = transcript(segment)
        prompt = (
            f"Existing memory:\n{st.summary.strip() or '(none yet)'}\n\n"
            f"New conversation to merge in:\n{body}\n\nWrite the updated memory."
        )
        text = self._summarise(
            ROLLING_SYSTEM, prompt, cap, st,
            tokens.estimate(st.summary, st.cpt) + tokens.estimate(body, st.cpt),
        )
        self._memory.upsert_summary(st.chat_id, text, segment[-1].id, bump_pass=True)

    def _chapter_pass(self, st: ChatState, segment: list[Turn]) -> None:
        cap = st.chapter_cap()
        body = transcript(segment)
        text = self._summarise(
            CHAPTER_SYSTEM, f"Conversation:\n{body}\n\nWrite the chapter.", cap, st,
            tokens.estimate(body, st.cpt),
        )
        self._memory.add_chapter_and_move_marker(
            st.chat_id, text, segment[0].id, segment[-1].id, tokens.estimate(text, st.cpt)
        )

    # ------------------------------------------------------------ seed for a new chat

    def build_seed(self, chat_id: int, new_window: int) -> str:
        """Condense the whole chat (memory + unsummarised tail) into a seed."""
        st = self.load(chat_id)
        cap = Budget.for_window(new_window, Ratios.from_config(self._config)).seed_size

        pieces = [*st.memory_parts]
        tail = list(st.turns)
        limit_chars = int(max(200, st.window - cap - 600) * st.cpt * 0.8)
        mem_chars = sum(len(p) for p in pieces)
        while len(tail) > 1 and mem_chars + len(transcript(tail)) > limit_chars:
            tail.pop(0)   # the oldest tail messages are the least relevant to what comes next

        material = "\n\n".join(pieces)
        if tail:
            material += ("\n\n" if material else "") + "Recent conversation:\n" + transcript(tail)
        if not material.strip():
            return ""

        if tokens.estimate(material, st.cpt) <= cap:
            return material.strip()

        return self._summarise(
            SEED_SYSTEM, f"{material}\n\nWrite the opening memory.", cap, st, tokens.estimate(material, st.cpt)
        )
