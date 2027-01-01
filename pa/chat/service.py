"""Conversations, messages, receipts and search. Everything is saved first and shown live afterwards.

Receipts say only what is true. One tick: saved. Two ticks: it is in the inbox of every agent in the chat; an
agent who hasn't joined yet gets hers when she does. "Read" is set only by agent_read(), when an agent really
takes up the conversation to answer it.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from sqlalchemy import and_, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ..models import (Agent, Conversation, ConversationMember, ConversationMemory, ConversationUserState, Message,
                      MessageStatus)
from .context import Line, Member, Room
from .responder import AgentResponder, Incoming, NoResponder

PAGE = 50
MAX_PAGE = 200


class ChatError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def now_ms() -> int:
    return int(time.time() * 1000)


def find_mentions(body: str, names: dict[str, str]) -> list[str]:
    """Agent ids named with @ in the text; names maps id -> name."""
    return [agent_id for agent_id, name in names.items()
            if re.search(rf"(?<!\w)@{re.escape(name)}(?!\w)", body, re.IGNORECASE)]


def deliver_waiting(db: Session) -> None:
    """Agents who have joined since get the messages that were waiting for them."""
    active = select(ConversationMember.id).join(Agent).where(Agent.is_active, ConversationMember.left_at.is_(None))
    db.execute(update(MessageStatus).where(MessageStatus.delivered_at.is_(None), MessageStatus.member_id.in_(active))
               .values(delivered_at=now_ms()).execution_options(synchronize_session=False))


class ChatService:
    def __init__(self, sessions: sessionmaker[Session], publish: Callable[[int, dict], None],
                 responder: AgentResponder | None = None):
        self.db = sessions
        self.publish = publish
        self.responder: AgentResponder = responder or NoResponder()
        self.problems: dict[int, str] = {}   # why the last answer didn't come, by conversation; gone after a restart

    # ---- helpers ---------------------------------------------------------------------------
    @staticmethod
    def _mine(user_id: int):
        return select(ConversationMember.conversation_id).where(
            ConversationMember.user_id == user_id, ConversationMember.left_at.is_(None))

    def _conversation(self, db: Session, user_id: int, conversation_id: int) -> Conversation:
        found = db.scalar(select(Conversation).where(
            Conversation.id == conversation_id, Conversation.id.in_(self._mine(user_id))))
        if found is None:
            raise ChatError(404, "This conversation doesn't exist.")
        return found

    def _group(self, db: Session, user_id: int, conversation_id: int) -> Conversation:
        found = self._conversation(db, user_id, conversation_id)
        if found.type != "group":
            raise ChatError(400, "Only a group can be changed.")
        return found

    @staticmethod
    def _agents(db: Session, ids: list[str]) -> list[Agent]:
        found = {a.id: a for a in db.scalars(select(Agent).where(Agent.id.in_(ids)))}
        if set(ids) - set(found):
            raise ChatError(404, "There's no such agent.")
        return [found[i] for i in dict.fromkeys(ids)]

    def is_member(self, user_id: int, conversation_id: int) -> bool:
        with self.db() as db:
            return db.scalar(self._mine(user_id).where(
                ConversationMember.conversation_id == conversation_id)) is not None

    def _message_views(self, db: Session, messages: list[Message]) -> list[dict]:
        ticks: dict[int, str] = {}
        own = [m.id for m in messages if m.sender_user_id is not None]
        if own:
            for message_id, total, delivered, read in db.execute(
                    select(MessageStatus.message_id, func.count(), func.count(MessageStatus.delivered_at),
                           func.count(MessageStatus.read_at))
                    .where(MessageStatus.message_id.in_(own)).group_by(MessageStatus.message_id)):
                ticks[message_id] = "read" if read == total else "delivered" if delivered == total else "sent"
        return [{"id": m.id, "conversation_id": m.conversation_id, "user_id": m.sender_user_id,
                 "agent_id": m.sender_agent_id, "body": m.body, "mentions": m.mentions, "client_id": m.client_id,
                 "created_at": m.created_at,
                 "status": ticks.get(m.id, "sent") if m.sender_user_id is not None else None} for m in messages]

    def _views(self, db: Session, user_id: int, conversations: list[Conversation]) -> list[dict]:
        ids = [c.id for c in conversations]
        if not ids:
            return []
        members: dict[int, list[str]] = {i: [] for i in ids}
        for conversation_id, agent_id in db.execute(
                select(ConversationMember.conversation_id, ConversationMember.agent_id)
                .where(ConversationMember.conversation_id.in_(ids), ConversationMember.agent_id.is_not(None),
                       ConversationMember.left_at.is_(None)).order_by(ConversationMember.id)):
            members[conversation_id].append(agent_id)
        newest = select(func.max(Message.id)).where(Message.conversation_id.in_(ids)).group_by(Message.conversation_id)
        last = {m["conversation_id"]: m for m in self._message_views(
            db, list(db.scalars(select(Message).where(Message.id.in_(newest)))))}
        state = and_(ConversationUserState.conversation_id == Message.conversation_id,
                     ConversationUserState.user_id == user_id)
        unread = dict(db.execute(
            select(Message.conversation_id, func.count()).outerjoin(ConversationUserState, state)
            .where(Message.conversation_id.in_(ids), Message.sender_agent_id.is_not(None),
                   Message.id > func.coalesce(ConversationUserState.last_read_message_id, 0))
            .group_by(Message.conversation_id)).all())
        return [{"id": c.id, "type": c.type, "title": c.title, "agent_ids": members[c.id], "created_at": c.created_at,
                 "last_message_at": c.last_message_at, "last_message": last.get(c.id), "unread": unread.get(c.id, 0),
                 "problem": self.problems.get(c.id)}
                for c in conversations]

    # ---- conversations -----------------------------------------------------------------------
    def conversations(self, user_id: int) -> list[dict]:
        with self.db() as db:
            rows = db.scalars(select(Conversation).where(Conversation.id.in_(self._mine(user_id))).order_by(
                func.coalesce(Conversation.last_message_at, Conversation.created_at).desc(), Conversation.id.desc()))
            return self._views(db, user_id, list(rows))

    def conversation(self, user_id: int, conversation_id: int) -> dict:
        with self.db() as db:
            return self._views(db, user_id, [self._conversation(db, user_id, conversation_id)])[0]

    def _create(self, db: Session, user_id: int, agents: list[Agent], **values: Any) -> int:
        now = now_ms()
        conversation = Conversation(created_by=user_id, created_at=now, **values)
        conversation.members = [ConversationMember(user_id=user_id, joined_at=now)]
        conversation.members += [ConversationMember(agent_id=a.id, joined_at=now) for a in agents]
        db.add(conversation)
        db.flush()
        return conversation.id

    def open_direct(self, user_id: int, agent_id: str) -> dict:
        """The one chat with this agent, made the first time it is opened."""
        key = f"{user_id}:{agent_id}"
        existing = select(Conversation.id).where(Conversation.direct_key == key)
        with self.db() as db:
            conversation_id = db.scalar(existing)
        if conversation_id is None:
            try:
                with self.db.begin() as db:
                    conversation_id = self._create(db, user_id, self._agents(db, [agent_id]), type="direct",
                                                   direct_key=key)
            except IntegrityError:  # opened in two windows at the same moment
                with self.db() as db:
                    conversation_id = db.scalar(existing)
        return self.conversation(user_id, conversation_id)

    def create_group(self, user_id: int, title: str, agent_ids: list[str]) -> dict:
        with self.db.begin() as db:
            conversation_id = self._create(db, user_id, self._agents(db, agent_ids), type="group", title=title)
        return self.conversation(user_id, conversation_id)

    def _changed(self, user_id: int, conversation_id: int) -> dict:
        view = self.conversation(user_id, conversation_id)
        self.publish(conversation_id, {"type": "conversation", "conversation": view})
        return view

    def rename_group(self, user_id: int, conversation_id: int, title: str) -> dict:
        with self.db.begin() as db:
            self._group(db, user_id, conversation_id).title = title
        return self._changed(user_id, conversation_id)

    def add_member(self, user_id: int, conversation_id: int, agent_id: str) -> dict:
        with self.db.begin() as db:
            self._group(db, user_id, conversation_id)
            self._agents(db, [agent_id])
            row = self._member(db, conversation_id, agent_id)
            if row is None:
                db.add(ConversationMember(conversation_id=conversation_id, agent_id=agent_id, joined_at=now_ms()))
            elif row.left_at is not None:
                row.joined_at, row.left_at = now_ms(), None
        return self._changed(user_id, conversation_id)

    def remove_member(self, user_id: int, conversation_id: int, agent_id: str) -> dict:
        with self.db.begin() as db:
            self._group(db, user_id, conversation_id)
            row = self._member(db, conversation_id, agent_id)
            if row is None or row.left_at is not None:
                raise ChatError(404, "This agent isn't in the group.")
            others = db.scalar(select(func.count()).where(
                ConversationMember.conversation_id == conversation_id, ConversationMember.agent_id.is_not(None),
                ConversationMember.left_at.is_(None), ConversationMember.id != row.id))
            if not others:
                raise ChatError(400, "A group needs at least one agent.")
            row.left_at = now_ms()
        return self._changed(user_id, conversation_id)

    @staticmethod
    def _member(db: Session, conversation_id: int, agent_id: str) -> ConversationMember | None:
        return db.scalar(select(ConversationMember).where(
            ConversationMember.conversation_id == conversation_id, ConversationMember.agent_id == agent_id))

    # ---- messages ------------------------------------------------------------------------------
    def messages(self, user_id: int, conversation_id: int, before: int | None = None, after: int | None = None,
                 limit: int = PAGE) -> dict:
        """Oldest first. The newest page, or the page before / after a message id."""
        limit = max(1, min(limit, MAX_PAGE))
        with self.db() as db:
            self._conversation(db, user_id, conversation_id)
            query = select(Message).where(Message.conversation_id == conversation_id)
            if after is not None:
                query = query.where(Message.id > after).order_by(Message.id)
            else:
                query = (query.where(Message.id < before) if before is not None else query).order_by(Message.id.desc())
            rows = list(db.scalars(query.limit(limit + 1)))
            more, rows = len(rows) > limit, rows[:limit]
            if after is None:
                rows.reverse()
            return {"messages": self._message_views(db, rows), "more": more}

    def _save(self, db: Session, conversation: Conversation, body: str, client_id: str | None = None,
              user_id: int | None = None, agent_id: str | None = None) -> tuple[Message, list[tuple]]:
        agents = db.execute(
            select(ConversationMember.id, Agent.id, Agent.name, Agent.is_active).join(Agent)
            .where(ConversationMember.conversation_id == conversation.id, ConversationMember.left_at.is_(None))
        ).all()
        now = now_ms()
        message = Message(conversation_id=conversation.id, sender_user_id=user_id, sender_agent_id=agent_id, body=body,
                          client_id=client_id, created_at=now,
                          mentions=find_mentions(body, {a[1]: a[2] for a in agents}))
        db.add(message)
        db.flush()
        db.add_all(MessageStatus(message_id=message.id, member_id=member_id, delivered_at=now if active else None)
                   for member_id, other, _, active in agents if other != agent_id)
        conversation.last_message_at = now
        db.flush()
        return message, agents

    def send(self, user_id: int, conversation_id: int, body: str, client_id: str) -> dict:
        same = select(Message).where(Message.conversation_id == conversation_id, Message.client_id == client_id)
        try:
            with self.db.begin() as db:
                conversation = self._conversation(db, user_id, conversation_id)
                again = db.scalar(same)
                if again is not None:   # the answer to the first try got lost on the way
                    return self._message_views(db, [again])[0]
                message, agents = self._save(db, conversation, body, client_id, user_id=user_id)
                view = self._message_views(db, [message])[0]
        except IntegrityError:
            with self.db() as db:
                again = db.scalar(same)
                if again is None:
                    raise
                return self._message_views(db, [again])[0]
        self.publish(conversation_id, {"type": "message", "message": view})
        on_duty = tuple(agent_id for _, agent_id, _, active in agents if active)
        self.set_problem(conversation_id, None)
        self.responder.on_message(Incoming(conversation_id, view["id"], body, on_duty, tuple(view["mentions"])))
        return view

    def ask_again(self, user_id: int, conversation_id: int) -> None:
        """After a problem: the agents take up the user's last message once more."""
        with self.db() as db:
            self._conversation(db, user_id, conversation_id)
            last = db.scalar(select(Message).where(Message.conversation_id == conversation_id,
                                                   Message.sender_user_id.is_not(None)).order_by(Message.id.desc()).limit(1))
        if last is None:
            raise ChatError(400, "There's no message to answer yet.")
        self.set_problem(conversation_id, None)
        on_duty = tuple(m.id for m in self.room(conversation_id).members if m.active)
        self.responder.on_message(Incoming(conversation_id, last.id, last.body, on_duty, tuple(last.mentions)))

    def stop(self, user_id: int, conversation_id: int) -> None:
        with self.db() as db:
            self._conversation(db, user_id, conversation_id)
        self.responder.stop(conversation_id)

    def mark_read(self, user_id: int, conversation_id: int, message_id: int) -> dict:
        with self.db.begin() as db:
            self._conversation(db, user_id, conversation_id)
            # never past the newest message that is really here
            message_id = db.scalar(select(func.max(Message.id)).where(
                Message.conversation_id == conversation_id, Message.id <= message_id))
            state = db.get(ConversationUserState, (conversation_id, user_id))
            if state is None:
                state = ConversationUserState(conversation_id=conversation_id, user_id=user_id)
                db.add(state)
            if message_id and message_id > (state.last_read_message_id or 0):
                state.last_read_message_id = message_id
            read_up_to = state.last_read_message_id
        self.publish(conversation_id, {"type": "read", "conversation_id": conversation_id, "user_id": user_id,
                                       "message_id": read_up_to})
        return {"message_id": read_up_to}

    def search(self, user_id: int, text: str, conversation_id: int | None = None, limit: int = 40) -> list[dict]:
        text = text.strip()
        if not text:
            return []
        with self.db() as db:
            query = select(Message).where(Message.conversation_id.in_(self._mine(user_id)),
                                          Message.body.icontains(text, autoescape=True))
            if conversation_id is not None:
                query = query.where(Message.conversation_id == conversation_id)
            return self._message_views(db, list(db.scalars(query.order_by(Message.id.desc()).limit(limit))))

    # ---- for the agents (see responder.py) --------------------------------------------------------
    def room(self, conversation_id: int) -> Room:
        with self.db() as db:
            c = db.get(Conversation, conversation_id)
            members = db.scalars(select(Agent).join(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id, ConversationMember.left_at.is_(None))
                .order_by(ConversationMember.id))
            return Room(c.id, c.type, c.title, tuple(Member(a.id, a.name, a.role, a.is_active) for a in members))

    def history(self, conversation_id: int, limit: int = 400) -> tuple[str, list[Line]]:
        """The notes about the older part, and every message since."""
        with self.db() as db:
            notes = db.get(ConversationMemory, conversation_id)
            rows = db.scalars(select(Message).where(
                Message.conversation_id == conversation_id, Message.id > (notes.up_to_message_id if notes else 0))
                .order_by(Message.id.desc()).limit(limit)).all()
            return notes.summary if notes else "", [Line(m.id, m.sender_agent_id, m.body) for m in reversed(rows)]

    def save_notes(self, conversation_id: int, summary: str, up_to_message_id: int) -> None:
        with self.db.begin() as db:
            db.merge(ConversationMemory(conversation_id=conversation_id, summary=summary,
                                        up_to_message_id=up_to_message_id, updated_at=now_ms()))

    def set_problem(self, conversation_id: int, text: str | None) -> None:
        if self.problems.get(conversation_id) == text:
            return
        if text:
            self.problems[conversation_id] = text
        else:
            self.problems.pop(conversation_id, None)
        self.publish(conversation_id, {"type": "problem", "conversation_id": conversation_id, "problem": text})

    def agent_draft(self, conversation_id: int, agent_id: str, text: str | None) -> None:
        """An answer while it is being written: always the whole text so far. None takes it away again."""
        self.publish(conversation_id, {"type": "draft", "conversation_id": conversation_id, "agent_id": agent_id,
                                       "text": text})

    def agent_typing(self, conversation_id: int, agent_id: str, typing: bool = True) -> None:
        self.publish(conversation_id, {"type": "typing", "conversation_id": conversation_id, "agent_id": agent_id,
                                       "typing": typing})

    def agent_read(self, conversation_id: int, agent_id: str, message_id: int) -> None:
        with self.db.begin() as db:
            member = self._member(db, conversation_id, agent_id)
            if member is None:
                raise ChatError(404, "This agent isn't in the conversation.")
            now = now_ms()
            changed = list(db.scalars(
                select(MessageStatus).join(Message).where(
                    MessageStatus.member_id == member.id, Message.id <= message_id, MessageStatus.read_at.is_(None))))
            for row in changed:
                row.read_at, row.delivered_at = now, row.delivered_at or now
            db.flush()
            views = self._message_views(db, list(db.scalars(
                select(Message).where(Message.id.in_([r.message_id for r in changed])))))
        statuses = {v["id"]: v["status"] for v in views if v["status"]}
        if statuses:
            self.publish(conversation_id, {"type": "status", "conversation_id": conversation_id, "statuses": statuses})

    def agent_says(self, conversation_id: int, agent_id: str, body: str) -> dict:
        with self.db.begin() as db:
            member = self._member(db, conversation_id, agent_id)
            if member is None or member.left_at is not None:
                raise ChatError(404, "This agent isn't in the conversation.")
            message, _ = self._save(db, db.get(Conversation, conversation_id), body, agent_id=agent_id)
            view = self._message_views(db, [message])[0]
        self.agent_typing(conversation_id, agent_id, False)
        self.publish(conversation_id, {"type": "message", "message": view})
        return view
