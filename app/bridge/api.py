"""The phone-facing HTTP API.

Same paths and headers as Vaartaa's, so the existing phone app keeps
working, but every route goes through one authentication rule:

* from this computer (loopback): allowed (the desktop's own pairing screen);
* from anywhere else: needs a paired device's id and token.

Chats are sent through the same conversation engine as the desktop, so
budgets, summaries and pins behave identically.
"""

from __future__ import annotations

import logging
from typing import Callable

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from app.bridge.identity import HostIdentity
from app.bridge.pairing import PairingError, PairingService
from app.conversation.gate import ChatBusy
from app.services.ollama_messages import model_problem
from app.core.errors import (
    AttachmentError,
    ChuiError,
    ContextError,
    ContextOverflowError,
    NotFoundError,
    OllamaError,
    OllamaUnavailableError,
)

log = logging.getLogger("chui.bridge")

DEVICE_HEADERS = ("X-Chui-Device-Id", "X-Vaartaa-Device-Id")
TOKEN_HEADERS = ("X-Chui-Auth-Token", "X-Vaartaa-Auth-Token")
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class SendMessage(BaseModel):
    message: str


class CreateChat(BaseModel):
    title: str = "New Chat"


class RenameChat(BaseModel):
    title: str


class Register(BaseModel):
    pairing_code: str
    device_id: str
    device_name: str


class Verify(BaseModel):
    device_id: str
    auth_token: str


def iso_utc(value) -> str | None:
    """'2026-03-01 04:30:00' (UTC, from SQLite) -> '2026-03-01T04:30:00Z'."""
    if not value:
        return None
    text = str(value).strip().replace(" ", "T")
    if text.endswith("Z") or "+" in text[10:]:
        return text
    return text + "Z"


def _first(request: Request, names: tuple[str, ...]) -> str:
    for name in names:
        value = request.headers.get(name, "").strip()
        if value:
            return value
    return ""


def create_app(core, pairing: PairingService, identity: HostIdentity, notify: Callable[[], None] | None = None, network=None) -> FastAPI:
    app = FastAPI(title="Chui-Mui bridge", version="1.0.0")
    engine = core.conversation
    chats = core.chats
    changed = notify or (lambda: None)

    # ------------------------------------------------------------ auth

    def is_local(request: Request) -> bool:
        return request.client is not None and request.client.host in LOOPBACK

    def local_only(request: Request) -> None:
        if not is_local(request):
            raise HTTPException(403, "This endpoint is only available on the computer running Chui-Mui.")

    def trusted(request: Request) -> None:
        if is_local(request):
            return
        device_id, token = _first(request, DEVICE_HEADERS), _first(request, TOKEN_HEADERS)
        if not device_id or not token:
            raise HTTPException(401, "Trusted device credentials are required.")
        if not pairing.verify(device_id, token):
            raise HTTPException(401, "This device is not trusted.")

    # ------------------------------------------------------------ errors

    @app.exception_handler(ChuiError)
    async def chui_error(_request: Request, error: ChuiError):
        kind, status = "error", 400
        if isinstance(error, NotFoundError):
            kind, status = "not_found", 404
        elif isinstance(error, ContextOverflowError):
            kind, status = (error.check.state.value if error.check is not None else "blocked"), 409
        elif isinstance(error, OllamaUnavailableError):
            kind, status = "model_unavailable", 503
        elif isinstance(error, OllamaError):
            kind, status = "model_error", 502
        elif isinstance(error, (AttachmentError, ContextError, PairingError)):
            kind, status = "rejected", 400
        return JSONResponse({"detail": str(error), "kind": kind}, status_code=status)

    @app.exception_handler(ChatBusy)
    async def busy(_request: Request, error: ChatBusy):
        return JSONResponse({"detail": str(error), "kind": "busy"}, status_code=409)

    # ------------------------------------------------------------ helpers

    def chat_payload(row) -> dict:
        info = engine.info(int(row["id"]))
        return {
            "id": row["id"],
            "title": row["title"],
            "created_at": iso_utc(row["created_at"]),
            "updated_at": iso_utc(row["updated_at"]),
            "pinned": bool(row["pinned"]),
            "archived": bool(row["archived"]),
            "context_window": info.window,
            "context_used_tokens": info.used_tokens,
            # The phone app reads this name for its context meter.
            "context_prompt_tokens": info.used_tokens,
            "context_percent": info.percent,
            # True while a reply for this chat is being worked on, wherever it
            # was sent from. The phone uses it to show "thinking" on re-entry.
            "busy": engine.gate.what(int(row["id"])) is not None,
        }

    def require_chat(chat_id: int):
        row = chats.get_chat(chat_id)
        if row is None:
            raise HTTPException(404, "Chat not found")
        return row

    def clean_message(payload: SendMessage) -> str:
        text = payload.message.strip()
        if not text:
            raise HTTPException(400, "Message cannot be empty")
        return text

    def send(chat_id: int, text: str, background: BackgroundTasks):
        require_chat(chat_id)
        result = engine.send(chat_id, text)
        changed()
        if result.compaction_due:
            background.add_task(engine.compact_if_needed, chat_id)
        return result

    # ------------------------------------------------------------ open routes

    @app.get("/")
    def root():
        return {"status": "Chui-Mui bridge running"}

    @app.get("/identity")
    def get_identity():
        return identity.public()

    @app.post("/pairing/register")
    def register(payload: Register):
        return pairing.register(payload.pairing_code, payload.device_id, payload.device_name)

    @app.post("/pairing/verify")
    def verify(payload: Verify):
        return {"trusted": pairing.verify(payload.device_id.strip(), payload.auth_token.strip())}

    # ------------------------------------------------------------ this computer only

    @app.post("/pairing/start", dependencies=[Depends(local_only)])
    def pairing_start():
        return pairing.start()

    @app.get("/pairing/status", dependencies=[Depends(local_only)])
    def pairing_status():
        return pairing.status()

    @app.get("/trusted-devices", dependencies=[Depends(local_only)])
    def trusted_devices():
        return pairing.devices()

    @app.delete("/trusted-devices/{device_id}", dependencies=[Depends(local_only)])
    def revoke(device_id: str):
        if not pairing.revoke(device_id):
            raise HTTPException(404, "Device not found")
        return {"success": True}

    @app.get("/ollama/model-capabilities", dependencies=[Depends(local_only)])
    def capabilities(refresh: bool = False):
        return core.capabilities.get_active_model_snapshot(force_refresh=refresh).to_dict()

    if network is not None:
        # Connection mode and discovery (this computer only).
        def mode_payload() -> dict:
            return {"mode": network.mode, "mobile_hub_discovery": network.discovery.status()}

        @app.get("/mobile-hub/status", dependencies=[Depends(local_only)])
        def hub_status():
            return network.discovery.status()

        @app.get("/connection-mode", dependencies=[Depends(local_only)])
        def get_mode():
            return mode_payload()

        @app.post("/connection-mode/{mode}", dependencies=[Depends(local_only)])
        def set_mode(mode: str):
            if mode not in ("mobile_hub", "desktop_hotspot"):
                raise HTTPException(422, "Expected 'mobile_hub' or 'desktop_hotspot'.")
            try:
                network.set_mode(mode)
            except ChuiError as error:
                raise HTTPException(409, str(error)) from error
            return mode_payload()

    # ------------------------------------------------------------ paired phones

    @app.get("/status", dependencies=[Depends(trusted)])
    def status():
        online = core.ollama.is_online()
        # Installed models, so the phone can say why replies would fail.
        names = core.ollama.installed_names() if online else None
        problem = model_problem(names, core.ollama.model)
        # "ollama", "status", "busy" and "chat_count" are what the phone app reads.
        return {
            "status": "ollama_offline" if not online else ("no_models" if names == [] else "ready"),
            "ollama": online,
            "online": online,
            "model": core.ollama.model,
            "models_installed": len(names) if names is not None else None,
            "model_problem": problem,
            "busy": engine.gate.any_busy(),
            "chat_count": len(chats.list_chats()),
            "server": identity.server_name,
        }

    @app.get("/chats", dependencies=[Depends(trusted)])
    def list_chats():
        return [chat_payload(r) for r in chats.list_chats()]

    @app.get("/chat/{chat_id}", dependencies=[Depends(trusted)])
    def get_chat(chat_id: int):
        return chat_payload(require_chat(chat_id))

    @app.get("/chat/{chat_id}/messages", dependencies=[Depends(trusted)])
    def get_messages(chat_id: int):
        require_chat(chat_id)
        return [
            {"id": m["id"], "chat_id": m["chat_id"], "role": m["role"], "content": m["content"], "created_at": iso_utc(m["created_at"])}
            for m in chats.messages(chat_id)
        ]

    @app.post("/chat/new", dependencies=[Depends(trusted)])
    def new_chat(payload: CreateChat):
        title = payload.title.strip()
        if not title:
            raise HTTPException(400, "Chat title cannot be empty")
        chat_id = chats.create_chat(title)
        changed()
        return {"success": True, "chat": chat_payload(chats.get_chat(chat_id))}

    @app.put("/chat/{chat_id}/title", dependencies=[Depends(trusted)])
    def rename(chat_id: int, payload: RenameChat):
        require_chat(chat_id)
        if not payload.title.strip():
            raise HTTPException(400, "Chat title cannot be empty")
        chats.rename_chat(chat_id, payload.title)
        changed()
        return {"success": True, "chat": chat_payload(chats.get_chat(chat_id))}

    @app.delete("/chat/{chat_id}", dependencies=[Depends(trusted)])
    def delete(chat_id: int):
        require_chat(chat_id)
        if engine.gate.what(chat_id):
            raise ChatBusy(f"This chat is busy ({engine.gate.what(chat_id)}).")
        chats.delete_chat(chat_id)
        changed()
        return {"success": True}

    @app.post("/chat/{chat_id}/send", dependencies=[Depends(trusted)])
    def send_message(chat_id: int, payload: SendMessage, background: BackgroundTasks):
        result = send(chat_id, clean_message(payload), background)
        return {"chat_id": chat_id, "response": result.content, "cut_off": result.cut_off}

    @app.post("/chat/{chat_id}/stream", dependencies=[Depends(trusted)])
    def stream_message(chat_id: int, payload: SendMessage, background: BackgroundTasks):
        # The reply is produced whole (the engine is not token-streaming yet) and
        # delivered as a text stream, which is what the phone app expects.
        result = send(chat_id, clean_message(payload), background)
        return StreamingResponse(iter([result.content]), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-cache"})

    return app

