"""Copies the one agent list (pa.office.AGENTS) into the database, with the same ids.

The list in office.py stays the only place where agents are written down. The tables exist so that
conversations can point at an agent; what an agent is doing right now always comes from the office.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AccessRole, Agent, Department, User
from .office import AGENTS

DEPARTMENTS = {"front": "Front Office", "ops": "Operations", "eng": "Engineering", "biz": "Business"}
ROLES = ("office", "chat")
AVATARS = Path(__file__).resolve().parent / "static" / "avatars"


def avatar(person: str) -> str:
    """Her photo from the office pictures; empty when there is none that shows her face (then: initials)."""
    return f"/static/avatars/{person}.webp" if (AVATARS / f"{person}.webp").exists() else ""


def sync(db: Session, owner_name: str) -> None:
    for dept_id, name in DEPARTMENTS.items():
        db.merge(Department(id=dept_id, name=name))
    db.flush()
    for a in AGENTS:
        db.merge(Agent(id=a.id, name=a.person, role=a.name, department_id=a.zone, description=a.duty,
                       avatar=avatar(a.id), is_active=a.active))
    # an agent taken off the list keeps her old messages but can't be used any more
    for gone in db.scalars(select(Agent).where(Agent.id.not_in([a.id for a in AGENTS]))):
        gone.is_active = False
    for code in ROLES:
        role = db.scalar(select(AccessRole).where(AccessRole.code == code))
        if role is None:
            role = AccessRole(code=code)
            db.add(role)
            db.flush()
        user = db.scalar(select(User).where(User.role_id == role.id).order_by(User.id).limit(1))
        if user is None:
            db.add(User(display_name=owner_name, role_id=role.id))
        else:
            user.display_name = owner_name


def agent_list(db: Session, office: Any) -> list[dict]:
    """Every agent on the list, with her live status from the office."""
    live = {a["id"]: a for a in office.state()["agents"]}
    rows = {a.id: a for a in db.scalars(select(Agent))}
    out = []
    for defn in AGENTS:
        a, now = rows[defn.id], live[defn.id]
        out.append({"id": a.id, "name": a.name, "role": a.role,
                    "department": {"id": a.department_id, "name": DEPARTMENTS[a.department_id]},
                    "description": a.description, "avatar": a.avatar, "color": defn.color,
                    "active": a.is_active, "status": now["status"], "status_text": now["bubble"]})
    return out
