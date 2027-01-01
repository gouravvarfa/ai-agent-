"""The chat system's web addresses: /api/chat/... and the live connection /ws/chat/{conversation_id}."""
# No "from __future__ import annotations" here: FastAPI could then not find the type `Me` made inside install().
import asyncio
import contextlib
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Body, Depends, FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, sessionmaker

from .. import registry
from ..auth import Auth, Identity
from ..llm.gateway import Gateway
from ..models import AppSetting, User
from .schemas import DirectIn, GroupIn, MemberIn, MessageIn, PreferIn, ReadIn, RenameIn
from .service import PAGE, ChatError, ChatService
from .ws import CLOSED_LOGIN, CLOSED_NOT_MEMBER, Connection, Hub, Tickets

PREFERRED = "llm_preferred"
SILENCE_SECONDS = 70   # the page says "ping" every 25 s; after this long without a word it is gone


def install(app: FastAPI, db: sessionmaker[Session], office: Any, auth: Auth, hub: Hub, service: ChatService,
            gateway: Gateway, require: Callable[..., Identity], ws_base: str = "") -> None:
    tickets = Tickets()
    router = APIRouter(prefix="/api/chat")

    def user(request: Request) -> Identity:
        return require(request, "chat")

    Me = Annotated[Identity, Depends(user)]

    @app.exception_handler(ChatError)
    async def chat_error(_request: Request, exc: ChatError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, exc.status)

    @router.get("/me")
    def me(who: Me) -> dict:
        with db() as s:
            return {"id": who.user_id, "name": s.get(User, who.user_id).display_name,
                    "avatar": registry.avatar("ceo"), "can_log_out": auth.password_required}

    @router.get("/agents")
    def agents(who: Me) -> list:
        with db() as s:
            return registry.agent_list(s, office)

    @router.get("/conversations")
    def conversations(who: Me) -> list:
        return service.conversations(who.user_id)

    @router.post("/conversations")
    def create(who: Me, body: Annotated[DirectIn | GroupIn, Body(discriminator="type")]) -> dict:
        if isinstance(body, DirectIn):
            return service.open_direct(who.user_id, body.agent_id)
        return service.create_group(who.user_id, body.title, body.agent_ids)

    @router.patch("/conversations/{conversation_id}")
    def rename(who: Me, conversation_id: int, body: RenameIn) -> dict:
        return service.rename_group(who.user_id, conversation_id, body.title)

    @router.post("/conversations/{conversation_id}/members")
    def add_member(who: Me, conversation_id: int, body: MemberIn) -> dict:
        return service.add_member(who.user_id, conversation_id, body.agent_id)

    @router.delete("/conversations/{conversation_id}/members/{agent_id}")
    def remove_member(who: Me, conversation_id: int, agent_id: str) -> dict:
        return service.remove_member(who.user_id, conversation_id, agent_id)

    @router.get("/conversations/{conversation_id}/messages")
    def messages(who: Me, conversation_id: int, before: int | None = None, after: int | None = None,
                 limit: int = PAGE) -> dict:
        return service.messages(who.user_id, conversation_id, before, after, limit)

    @router.post("/conversations/{conversation_id}/messages")
    def send(who: Me, conversation_id: int, body: MessageIn) -> dict:
        return service.send(who.user_id, conversation_id, body.body, body.client_id)

    @router.post("/conversations/{conversation_id}/read")
    def read(who: Me, conversation_id: int, body: ReadIn) -> dict:
        return service.mark_read(who.user_id, conversation_id, body.message_id)

    @router.post("/conversations/{conversation_id}/retry")
    def retry(who: Me, conversation_id: int) -> dict:
        service.ask_again(who.user_id, conversation_id)
        return {"ok": True}

    @router.post("/conversations/{conversation_id}/stop")
    def stop(who: Me, conversation_id: int) -> dict:
        service.stop(who.user_id, conversation_id)
        return {"ok": True}

    # ---- the agents' AI: what is set up and how it is doing (never a key) ----
    @router.get("/ai")
    def ai(who: Me) -> dict:
        return gateway.status()

    @router.post("/ai/check")
    def ai_check(who: Me) -> dict:
        return gateway.check()

    @router.put("/ai")
    def ai_prefer(who: Me, body: PreferIn) -> dict:
        if body.provider and body.provider not in {r.provider.name for r in gateway.routes}:
            raise ChatError(400, "This provider isn't set up.")
        with db.begin() as s:
            s.merge(AppSetting(key=PREFERRED, value=body.provider))
        gateway.preferred = body.provider
        return gateway.status()

    @router.get("/search")
    def search(who: Me, q: Annotated[str, Query(max_length=100)], conversation_id: int | None = None) -> list:
        return service.search(who.user_id, q, conversation_id)

    @router.post("/ws-ticket")
    def ws_ticket(who: Me) -> dict:
        return {"ticket": tickets.issue(who), "base": ws_base}   # no base: the same address as the page

    app.include_router(router)

    @app.websocket("/ws/chat/{conversation_id}")
    async def live(socket: WebSocket, conversation_id: int, ticket: str = "") -> None:
        await socket.accept()   # first, so that the page can see the reason when it is turned away
        who = tickets.redeem(ticket)
        if who is None:
            await socket.close(CLOSED_LOGIN)
            return
        if not await asyncio.to_thread(service.is_member, who.user_id, conversation_id):
            await socket.close(CLOSED_NOT_MEMBER)
            return
        connection = Connection(socket, who)
        hub.join(conversation_id, connection)
        try:
            await connection.send({"type": "ready"})
            while True:
                event = await asyncio.wait_for(socket.receive_json(), SILENCE_SECONDS)
                kind = event.get("type") if isinstance(event, dict) else None
                if kind == "ping":
                    if not await asyncio.to_thread(auth.still_valid, who):
                        await socket.close(CLOSED_LOGIN)
                        return
                    await connection.send({"type": "pong"})
                elif kind == "typing":
                    await hub.broadcast(conversation_id, {
                        "type": "typing", "conversation_id": conversation_id, "user_id": who.user_id,
                        "typing": bool(event.get("typing", True))}, skip=connection)
        except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError, ValueError, KeyError):
            with contextlib.suppress(Exception):
                await socket.close()
        finally:
            hub.leave(conversation_id, connection)
