"""The conversation engine: the one place that sends a message.

Qt-free. The desktop's ``ChatSession`` and, later, the mobile bridge both
call this. Per send:

    gate -> stamp window -> size check -> assemble -> guard -> (compact if
    over the hard limit) -> save message -> ask the model -> save reply ->
    record real usage -> caller schedules compaction if over the soft limit
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from app.attachments import policy
from app.attachments.store import AttachmentStore
from app.conversation import tokens
from app.conversation.assembler import Assembler, Prompt
from app.conversation.budget import Budget, GuardState
from app.conversation.gate import ChatBusy, ChatGate
from app.conversation.memory import (
    ROLLING_NUDGE_PASSES,
    ChatState,
    CompactionResult,
    MemoryManager,
)
from app.core.constants import ASSISTANT_ROLE, USER_ROLE
from app.agent.service import AgentOutcome, AgentStopped, summarise_jobs
from app.core.errors import AttachmentError, ContextError, ContextOverflowError, NotFoundError, OllamaResponseError

log = logging.getLogger("chui.conversation")


@dataclass(frozen=True)
class Preflight:
    state: GuardState
    estimated_tokens: int
    message_tokens: int
    budget: Budget
    slots_full: bool = False


@dataclass(frozen=True)
class ContextInfo:
    window: int
    used_tokens: int
    soft_limit: int
    hard_limit: int
    band: str                 # ok / warn / danger
    state: GuardState
    memory_tokens: int
    pins_tokens: int
    mode: str
    slots: int
    slots_used: int
    passes: int
    nudge: str                # "" or "rolling_old" / "slots_full"
    summarised: bool

    @property
    def percent(self) -> int:
        return min(100, int(self.used_tokens * 100 / max(1, self.window)))


@dataclass(frozen=True)
class SendResult:
    user_message_id: int
    reply_message_id: int
    content: str
    prompt_tokens: int
    cut_off: bool
    compaction_due: bool
    tool_calls: int = 0        # how many tools the agent used for this reply


NO_TOOLS_NOTE = (
    "In this reply you have no tools. You cannot open apps, files, folders or drives, print, or do anything on the "
    "person's computer, and you must never say or imply that you did. If they ask for such a thing, say plainly that "
    "you can't do it in this chat and that the agent must be switched on in Chui-Mui on the computer (Apps page)."
)


class ConversationEngine:
    def __init__(
        self,
        *,
        config,
        chat_repo,
        message_repo,
        attachment_repo,
        memory_repo,
        ollama,
        capabilities=None,
        attachment_store: AttachmentStore | None = None,
        job_repo=None,
    ) -> None:
        self._config = config
        self._chats = chat_repo
        self._messages = message_repo
        self._attachment_repo = attachment_repo
        self._memory_repo = memory_repo
        self._ollama = ollama
        self._capabilities = capabilities
        self.store = attachment_store or AttachmentStore(config.attachments_dir)
        self.gate = ChatGate()
        # One model call at a time across every chat and every client (desktop,
        # phone): a single local model cannot serve two requests well.
        self.model_lock = threading.Lock()
        # The agent (tools). Set by the core context; None means plain chat only.
        self.agent = None
        self._assembler = Assembler(self.store)
        self.memory = MemoryManager(
            config=config,
            chat_repo=chat_repo,
            message_repo=message_repo,
            attachment_repo=attachment_repo,
            memory_repo=memory_repo,
            ollama=ollama,
            model_lock=self.model_lock,
            job_repo=job_repo,
        )
        self.jobs = job_repo

    # ------------------------------------------------------------ inspection

    def _require(self, chat_id: int) -> None:
        if self._chats.get_chat(chat_id) is None:
            raise NotFoundError(f"Chat {chat_id} does not exist.")

    def _prompt(self, st: ChatState, text: str, images: list[str], *, load_images: bool) -> Prompt:
        return self._assembler.build(
            budget=st.budget,
            cpt=st.cpt,
            system_prompt=self._config.system_prompt.strip(),
            pins=st.pins,
            memory_parts=st.memory_parts,
            memory_reserve=st.budget.summary_cap,
            turns=st.turns,
            new_text=text,
            new_image_paths=images,
            load_images=load_images,
        )

    def preflight(self, chat_id: int, text: str, image_count: int = 0) -> Preflight:
        """What would happen if this message were sent now? No model call."""
        self._require(chat_id)
        st = self.memory.load(chat_id)
        fake = ["x"] * image_count
        prompt = self._prompt(st, text, fake, load_images=False)
        message_tokens = tokens.estimate_message(text, st.cpt, image_count)
        slots_full = st.mode == "slots" and len(st.chapters) >= st.slots

        if not st.budget.message_fits(prompt.fixed_tokens, message_tokens):
            return Preflight(GuardState.MESSAGE_TOO_LARGE, prompt.estimated_tokens, message_tokens, st.budget, slots_full)

        # What is sent is capped at the hard limit; what the chat *holds* decides compaction.
        held = self.memory.projected_tokens(st, self._system_tokens(st)) + message_tokens
        return Preflight(st.budget.state(held), held, message_tokens, st.budget, slots_full)

    def _system_tokens(self, st: ChatState) -> int:
        prompt = self._config.system_prompt.strip()
        return tokens.estimate_message(prompt, st.cpt) if prompt else 0

    def info(self, chat_id: int) -> ContextInfo:
        self._require(chat_id)
        st = self.memory.load(chat_id)
        used = self.memory.projected_tokens(st, self._system_tokens(st))
        # The reserved summary space is held but not "used": show real content.
        used = used - max(0, st.budget.summary_cap - st.memory_tokens())
        state = st.budget.state(used)
        slots_used = len(st.chapters)
        nudge = ""
        if st.mode == "slots" and slots_used >= st.slots and used >= st.budget.soft_limit:
            nudge = "slots_full"
        elif st.mode == "rolling" and st.passes >= ROLLING_NUDGE_PASSES:
            nudge = "rolling_old"
        pins_t = tokens.estimate("\n".join(st.pins), st.cpt) if st.pins else 0
        return ContextInfo(
            window=st.window,
            used_tokens=used,
            soft_limit=st.budget.soft_limit,
            hard_limit=st.budget.hard_limit,
            band=st.budget.band(used),
            state=state,
            memory_tokens=st.memory_tokens(),
            pins_tokens=pins_t,
            mode=st.mode,
            slots=st.slots,
            slots_used=slots_used,
            passes=st.passes,
            nudge=nudge,
            summarised=bool(st.memory_parts),
        )

    def context_events(self, chat_id: int) -> list[int]:
        """Message ids after which the context was reset (for the divider)."""
        return [int(e["after_message_id"]) for e in self._memory_repo.get_events(chat_id)]

    def marker(self, chat_id: int) -> int:
        return self._memory_repo.get_marker(chat_id)

    # ------------------------------------------------------------ sending

    def send(self, chat_id: int, text: str, image_path: Path | None = None, *, on_saved=None, agent=None) -> SendResult:
        """``agent`` (AgentHooks) lets this one request use tools. Only the desktop passes it."""
        text = text.strip()
        if not text:
            raise ContextError("Nothing to send.")
        self._require(chat_id)

        with self.gate.hold(chat_id, "replying"):
            attachment = self._check_attachment(image_path) if image_path else None
            check = self.preflight(chat_id, text, 1 if attachment else 0)

            if check.state is GuardState.MESSAGE_TOO_LARGE:
                raise ContextOverflowError("That message is too large for this chat's context window.", check)

            if check.state in (GuardState.NEEDS_COMPACTION, GuardState.BLOCKED):
                outcome = self.memory.compact(chat_id, system_tokens=self._system_tokens(self.memory.load(chat_id)))
                check = self.preflight(chat_id, text, 1 if attachment else 0)
                if check.state in (GuardState.NEEDS_COMPACTION, GuardState.BLOCKED):
                    blocked = Preflight(GuardState.BLOCKED, check.estimated_tokens, check.message_tokens, check.budget, outcome.slots_full)
                    raise ContextOverflowError("This chat's context is full.", blocked)

            st = self.memory.load(chat_id)
            stored = None
            if attachment is not None:
                stored = self.store.save(image_path)
            prompt = self._prompt(st, text, [stored[0]] if stored else [], load_images=True)

            user_id = self._save_user(chat_id, text, image_path, stored)
            if on_saved:
                on_saved(user_id)

            tool_calls = 0
            if agent is not None and self.agent is not None and self.agent.readiness()[0]:
                jobs: list = []
                try:
                    outcome = self.agent.run(
                        chat_id, prompt.messages, window=st.window, hard_limit=st.budget.hard_limit,
                        cpt=st.cpt, hooks=agent, model_lock=self.model_lock, jobs=jobs,
                    )
                except AgentStopped:
                    outcome = AgentOutcome(("Stopped, as you asked.\n\n" + summarise_jobs(jobs)).strip(), 0, "stopped", 0, 0)
                except Exception as error:
                    # The model failed part-way: keep what was done, and answer from it.
                    self._save_jobs(chat_id, user_id, jobs)
                    if not jobs:
                        raise
                    log.warning("Agent run failed after %d action(s): %s", len(jobs), error)
                    content = f"{summarise_jobs(jobs)}\n\nThen I couldn't continue: {error}"
                    reply_id = self._messages.add_message(chat_id, ASSISTANT_ROLE, content)
                    return SendResult(user_message_id=user_id, reply_message_id=reply_id, content=content,
                                      prompt_tokens=0, cut_off=False, compaction_due=False, tool_calls=len(jobs))
                self._save_jobs(chat_id, user_id, jobs)
                if not outcome.content.strip():
                    if not jobs:
                        raise OllamaResponseError("Ollama returned an empty response.")
                    outcome = AgentOutcome(summarise_jobs(jobs), outcome.first_prompt_tokens, outcome.done_reason,
                                           outcome.steps, outcome.tool_calls, jobs)
                content, prompt_tokens, done_reason, tool_calls = (
                    outcome.content, outcome.first_prompt_tokens, outcome.done_reason, outcome.tool_calls,
                )
            else:
                # No tools in this reply: make sure the model doesn't pretend it acted on the computer.
                messages = [*prompt.messages[:-1], {"role": "system", "content": NO_TOOLS_NOTE}, prompt.messages[-1]]
                with self.model_lock:
                    result = self._ollama.chat_with_usage(messages, num_ctx=st.window)
                content, prompt_tokens, done_reason = result.content, result.prompt_tokens, result.done_reason
            reply_id = self._messages.add_message(chat_id, ASSISTANT_ROLE, content)

            if prompt_tokens:
                self._record_usage(chat_id, st, prompt, prompt_tokens)

            after = self.memory.load(chat_id)
            due = self.memory.projected_tokens(after, self._system_tokens(after)) >= after.budget.soft_limit
            return SendResult(
                user_message_id=user_id,
                reply_message_id=reply_id,
                content=content,
                prompt_tokens=prompt_tokens,
                cut_off=done_reason == "length",
                compaction_due=due,
                tool_calls=tool_calls,
            )

    def _save_jobs(self, chat_id: int, message_id: int, jobs: list) -> None:
        if not jobs or self.jobs is None:
            return
        try:
            self.jobs.add_jobs(chat_id, message_id, jobs)
        except Exception:  # noqa: BLE001 - the reply matters more than the record
            log.exception("Couldn't save the chat's jobs")

    def check_attachment(self, path: Path) -> policy.AttachmentDecision:
        """Would this file be accepted right now? (Never raises.)"""
        vision = False
        model = getattr(self._ollama, "model", "")
        if self._capabilities is not None:
            try:
                vision = bool(self._capabilities.get_active_model_snapshot().supports_vision)
            except Exception:  # noqa: BLE001 - unknown capability means "no"
                log.warning("Could not read model capabilities", exc_info=True)
        return policy.evaluate(path, supports_vision=vision, model=model)

    def _check_attachment(self, path: Path) -> policy.AttachmentDecision:
        decision = self.check_attachment(path)
        if not decision.allowed:
            raise AttachmentError(decision.reason)
        return decision

    def _save_user(self, chat_id: int, text: str, image_path, stored) -> int:
        message_id = self._messages.add_message(chat_id, USER_ROLE, text)
        if stored is not None:
            try:
                self._attachment_repo.add_image(message_id, Path(image_path).name, stored[0], stored[1])
            except Exception:
                self._messages.delete_message(message_id)
                self.store.delete(stored[0])
                raise
        return message_id

    def _record_usage(self, chat_id: int, st: ChatState, prompt: Prompt, real_tokens: int) -> None:
        cpt = tokens.calibrate(
            st.cpt if st.cpt != tokens.DEFAULT_CHARS_PER_TOKEN else None,
            prompt.sent_chars,
            real_tokens,
            prompt.image_count,
            len(prompt.messages),
        )
        self._chats.set_context_usage(chat_id, real_tokens, cpt)

    # ------------------------------------------------------------ compaction

    def compact_if_needed(self, chat_id: int, *, is_cancelled=lambda: False) -> CompactionResult:
        """Run after a reply. Skips quietly if the chat is busy or under the soft limit."""
        self._require(chat_id)
        if not self.gate.acquire(chat_id, "compacting"):
            return CompactionResult()
        try:
            st = self.memory.load(chat_id)
            sys_t = self._system_tokens(st)
            if self.memory.projected_tokens(st, sys_t) < st.budget.soft_limit:
                return CompactionResult()
            return self.memory.compact(chat_id, system_tokens=sys_t, is_cancelled=is_cancelled)
        finally:
            self.gate.release(chat_id)

    # ------------------------------------------------------------ reset / new chat

    def reset_context(self, chat_id: int) -> None:
        self._require(chat_id)
        with self.gate.hold(chat_id, "resetting"):
            latest = self._messages.get_latest_message(chat_id)
            if latest is None:
                return
            self._memory_repo.reset_context(chat_id, int(latest["id"]))

    def preview_seed(self, chat_id: int, new_window: int | None = None) -> str:
        self._require(chat_id)
        window = int(new_window or self._config.ollama_context_window)
        with self.gate.hold(chat_id, "summarising"):
            return self.memory.build_seed(chat_id, window)

    def start_new_chat(self, chat_id: int, seed_text: str | None = None, *, new_window: int | None = None) -> int:
        """Continue this chat in a new one: same pins, a seed summary, and a link back."""
        self._require(chat_id)
        old = self._chats.get_chat(chat_id)
        window = int(new_window or self._config.ollama_context_window)
        seed = seed_text if seed_text is not None else self.preview_seed(chat_id, window)
        title = f"{str(old['title']).strip()} (continued)"[:60]

        new_id = self._chats.create_chat(
            title,
            context_window=window,
            memory_mode=self._config.memory_mode,
            memory_slots=self._config.memory_slots,
            continued_from=chat_id,
        )
        for pin in self._memory_repo.get_active_pins(chat_id):
            self._memory_repo.add_pin(new_id, str(pin["content"]))
        if seed.strip():
            self._memory_repo.add_seed(new_id, seed.strip(), tokens.estimate(seed))
        return new_id

    # ------------------------------------------------------------ pins

    def list_pins(self, chat_id: int) -> list[tuple[int, str]]:
        return [(int(p["id"]), str(p["content"])) for p in self._memory_repo.get_active_pins(chat_id)]

    def _check_pin_room(self, chat_id: int, texts: list[str]) -> None:
        st = self.memory.load(chat_id)
        pins_t = tokens.estimate("\n".join(texts), st.cpt) + tokens.MESSAGE_OVERHEAD
        fixed = pins_t + max(st.memory_tokens(), st.budget.summary_cap) + self._system_tokens(st)
        if pins_t > st.budget.pins_cap or fixed > st.budget.fixed_cap:
            raise ContextError("This chat has no room for that pinned fact. Remove or shorten one first.")

    def add_pin(self, chat_id: int, text: str) -> int:
        text = text.strip()
        if not text:
            raise ContextError("A pin can't be empty.")
        self._require(chat_id)
        self._check_pin_room(chat_id, [*(t for _i, t in self.list_pins(chat_id)), text])
        return self._memory_repo.add_pin(chat_id, text)

    def edit_pin(self, chat_id: int, pin_id: int, text: str) -> None:
        text = text.strip()
        if not text:
            raise ContextError("A pin can't be empty.")
        self._require(chat_id)
        others = [t for i, t in self.list_pins(chat_id) if i != pin_id]
        self._check_pin_room(chat_id, [*others, text])
        self._memory_repo.update_pin(pin_id, text)

    def remove_pin(self, pin_id: int) -> bool:
        return self._memory_repo.deactivate_pin(pin_id)


__all__ = ["ConversationEngine", "ChatBusy", "Preflight", "ContextInfo", "SendResult"]
