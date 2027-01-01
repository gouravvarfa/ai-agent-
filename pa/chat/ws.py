"""Live connections: who has which conversation open, and one-time tickets to open one.

The page is on Vercel but the live connection goes straight to this server, where the login cookie isn't
sent. So the page first asks the normal API for a ticket (that request does carry the cookie) and shows it
when connecting. A ticket works once, for a few seconds.

One server process holds all connections. With several, publish() is the place to add a shared channel.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field

from fastapi import WebSocket

from ..auth import Identity

log = logging.getLogger(__name__)
TICKET_SECONDS = 30
SEND_TIMEOUT = 10
CLOSED_LOGIN = 4401     # the page goes back to the login
CLOSED_NOT_MEMBER = 4404


class Tickets:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._open: dict[str, tuple[Identity, float]] = {}
        self._lock = threading.Lock()

    def issue(self, who: Identity) -> str:
        now, ticket = self._clock(), secrets.token_urlsafe(24)
        with self._lock:
            self._open = {t: v for t, v in self._open.items() if v[1] > now}
            self._open[ticket] = (who, now + TICKET_SECONDS)
        return ticket

    def redeem(self, ticket: str) -> Identity | None:
        with self._lock:
            found = self._open.pop(ticket, None)
        return found[0] if found and found[1] > self._clock() else None


@dataclass(eq=False)
class Connection:
    socket: WebSocket
    who: Identity
    sending: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, event: dict) -> None:
        async with self.sending:
            await asyncio.wait_for(self.socket.send_json(event), SEND_TIMEOUT)


class Hub:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self._rooms: dict[int, set[Connection]] = {}   # only touched on the event loop
        self._closing: set[asyncio.Future] = set()

    def join(self, conversation_id: int, connection: Connection) -> None:
        self.loop = asyncio.get_running_loop()
        self._rooms.setdefault(conversation_id, set()).add(connection)

    def leave(self, conversation_id: int, connection: Connection) -> None:
        room = self._rooms.get(conversation_id)
        if room:
            room.discard(connection)
            if not room:
                del self._rooms[conversation_id]

    async def broadcast(self, conversation_id: int, event: dict, skip: Connection | None = None) -> None:
        targets = [c for c in self._rooms.get(conversation_id, ()) if c is not skip]
        results = await asyncio.gather(*(c.send(event) for c in targets), return_exceptions=True)
        for connection, result in zip(targets, results):
            if isinstance(result, Exception):  # it went away; its page reconnects and catches up by itself
                self.leave(conversation_id, connection)
                self._closing.add(task := asyncio.ensure_future(self._close(connection, 1011)))
                task.add_done_callback(self._closing.discard)

    @staticmethod
    async def _close(connection: Connection, code: int) -> None:
        with contextlib.suppress(Exception):   # already gone
            await asyncio.wait_for(connection.socket.close(code), SEND_TIMEOUT)

    async def _close_session(self, session_id: int) -> None:
        for room in list(self._rooms.values()):
            for connection in [c for c in room if c.who.session_id == session_id]:
                await self._close(connection, CLOSED_LOGIN)

    # ---- from ordinary (threaded) request handlers ------------------------------------------
    def _run(self, make_coroutine) -> None:
        if self.loop and self.loop.is_running():   # no loop yet: nobody has ever connected
            asyncio.run_coroutine_threadsafe(make_coroutine(), self.loop)

    def publish(self, conversation_id: int, event: dict) -> None:
        self._run(lambda: self.broadcast(conversation_id, event))

    def close_session(self, session_id: int | None) -> None:
        if session_id is not None:
            self._run(lambda: self._close_session(session_id))
