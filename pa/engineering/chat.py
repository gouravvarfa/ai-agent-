"""What Isha can do with engineering tasks while she talks in the chat. Deciding isn't among it: only the CEO's buttons do that."""
from __future__ import annotations

import difflib
import json
import re
from typing import Any

from sqlalchemy import select

from .errors import EngineeringError
from .redact import redact
from .reports import one_line
from .service import Engineering
from .toolkit import Param, Registry, check_arguments
from ..llm.types import ToolCall
from ..models import Message

registry = Registry()
INSTRUCTIONS = """You have engineering tools. Work on code happens in tasks that run in the background; the app shows their progress under the message and posts the result by itself.
- When the CEO asks for anything that needs a project's code (find, explain, analyse, change, fix, test, diff), call start_engineering_task right away, in the same answer. Don't answer such questions from memory, don't ask for details first and don't say that you can't see the code: the task looks at it.
- If it belongs to a task that exists (run the tests again, change something about it, fix what failed), call continue_engineering_task with that task's number.
- When the CEO chooses a project for the conversation ("let's work on the scanner"), call select_project. Later requests that name no project are about that one.
- A project is named as soon as one of its names, or a part of it, is in the message, in any language. Only if none is named and none is chosen, ask which one is meant; don't guess.
- When the CEO wants to see a plan before anything is changed, set plan_first. Large work shows its plan by itself.
- After starting a task say in one sentence what you have started. Never claim a result before the task has it.
- When the CEO asks for a deployment of a project, call prepare_deployment right away: it only checks and plans, and the CEO decides afterwards. This goes before the general rule about deploying; restarts and scans stay impossible.
- You can't approve, merge or deploy. The CEO decides with the buttons on the Engineering page (/engineering)."""


def instructions(projects: list[dict], chosen: dict | None) -> str:
    """With the names of the projects: an AI that doesn't know them asks back instead of starting."""
    known = "".join(f"\n  - {p['id']}: {p['name']}" + (f" (also: {', '.join(p['aliases'])})" if p["aliases"] else "") for p in projects) or " none yet"
    return (f"{INSTRUCTIONS}\n- The projects you know:{known}\n- "
            + (f"The project chosen in this conversation: {chosen['name']} ({chosen['id']})." if chosen else "No project is chosen in this conversation yet."))


def named(projects: list[dict], text: str, nearly: bool = False) -> list[str]:
    """The ids of the projects whose names are in a text. nearly: a slip of the keyboard counts as well."""
    plain = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()  # noqa: E731
    text, out = plain(text), []
    for p in projects:
        names = [n for n in map(plain, (p["id"], p["name"], *p["aliases"])) if n]
        if any(re.search(rf"\b{re.escape(n)}\b", text) for n in names) or (
                nearly and any(difflib.get_close_matches(n, text.split(), 1, 0.8) for n in names if " " not in n and len(n) > 3)):
            out.append(p["id"])
    return out


def settle(given: str, projects: list[dict], said: str, before: str, chosen: str) -> str:
    """Which project a request is about. The AI's word alone isn't enough: a project nobody has named would be a guess."""
    now = named(projects, said)
    if not given:
        if len(now) == 1:
            return now[0]
        if chosen and not now:
            return chosen
    elif given == chosen or given in named(projects, f"{said}\n{before}", nearly=True) or re.search(r"[^\W\d_a-zA-Z\u00c0-\u024f]", said):
        return given   # names in another script (Hindi) can't be compared: there her understanding has to do
    raise EngineeringError("The CEO hasn't said which project is meant, and none is chosen in this conversation. Don't guess: ask which one. There are: "
                           + ", ".join(p["name"] for p in projects) + ".")


class Toolbox:
    """The tools for one answer: it knows who asked, where, and with which message."""

    def __init__(self, service: Engineering, who: Any, conversation_id: int, message_id: int, text: str):
        self.service, self.who, self.conversation_id, self.message_id, self.text = service, who, conversation_id, message_id, text
        chosen = service.chosen_project(conversation_id, who.role)
        self.chosen = chosen.id if chosen else ""
        self.projects = [{"id": p.id, "name": p.name, "aliases": p.aliases} for p in service.projects.all(who.role) if p.status == "active"]
        self.instructions = instructions(self.projects, next((p for p in self.projects if p["id"] == self.chosen), None))
        self.tools = [t.spec() for t in registry.all()]
        self.names = {t["name"] for t in self.tools}

    def before(self) -> str:
        """What the CEO wrote lately, and the message right before this one ("which one?" - "the first")."""
        with self.service.db() as db:
            rows = list(db.scalars(select(Message).where(Message.conversation_id == self.conversation_id, Message.id < self.message_id).order_by(Message.id.desc()).limit(20)))
        return "\n".join(m.body for i, m in enumerate(rows) if m.sender_user_id is not None or i == 0)

    def use(self, call: ToolCall) -> tuple[str, bool]:
        tool = registry.get(call.name)
        try:
            return redact(tool.run(self, **check_arguments(tool, call.arguments))), False
        except EngineeringError as exc:
            return str(exc), True


PROJECT = Param("string", "The project's id or name; leave out for the one chosen in this conversation", False, max_length=120)


def project_of(b: Toolbox, name: str) -> Any:
    given = b.service.projects.find(name, b.who.role).id if name.strip() else ""
    return b.service.projects.get(settle(given, b.projects, b.text, b.before(), b.chosen), b.who.role, usable=True)


@registry.tool("select_project", "Chooses the project this conversation is about from now on.", project=Param("string", "The project's id or name", max_length=120))
def select_project(b: Toolbox, project: str) -> str:
    p = project_of(b, project)
    b.service.choose_project(b.conversation_id, p.id)
    return json.dumps({"chosen": p.id, "name": p.name})


@registry.tool("list_projects", "The company's software projects: id, name, technology, state.")
def list_projects(b: Toolbox) -> str:
    return json.dumps([{"id": p.id, "name": p.name, "other_names": p.aliases, "status": p.status, "description": p.description, "backend": p.backend,
                        "frontend": p.frontend, "deployment_targets": [d["name"] for d in p.deployments],
                        "last_check": (p.health or {}).get("state", "never checked")} for p in b.service.projects.all(b.who.role)], ensure_ascii=False)


# The gateway may repeat an answer with another AI model. Each of these gives the same result when called twice with the same message.
@registry.tool("start_engineering_task", "Starts a task on a project's code, in the background.", project=PROJECT,
               title=Param("string", "A short title in English, e.g. 'Raise the RSI entry threshold to 65'", max_length=120),
               request=Param("string", "The whole task in clear English, with every detail from the conversation that matters", max_length=6000),
               plan_first=Param("boolean", "The CEO wants to approve the plan before anything is changed", False))
def start_engineering_task(b: Toolbox, title: str, request: str, project: str = "", plan_first: bool = False) -> str:
    p = project_of(b, project)
    t = b.service.create(b.who, p.id, f"{request}\n\nThe CEO's own words: {b.text}", title, b.conversation_id, b.message_id, plan_first)
    return json.dumps({"task": t.id, "project": p.name, "status": t.status})


@registry.tool("continue_engineering_task", "Gives an existing task a new instruction, in the same copy of the code.",
               task=Param("integer", "The task's number"), instruction=Param("string", "What to do now, in clear English", max_length=6000))
def continue_engineering_task(b: Toolbox, task: int, instruction: str) -> str:
    now = b.service.task(b.who, task)
    if now["status"] in ("queued", "running"):
        return json.dumps({"task": task, "status": now["status"], "note": "It is at work already; the instruction was not added."})
    t = b.service.follow_up(b.who, task, f"{instruction}\n(The CEO's own words: {b.text})")
    return json.dumps({"task": t.id, "status": t.status})


@registry.tool("get_engineering_tasks", "The latest tasks and their state; or one task with its report, files, tests and diff.",
               task=Param("integer", "The task's number; leave out for the list", False))
def get_engineering_tasks(b: Toolbox, task: int = 0) -> str:
    if not task:
        return json.dumps([{k: t[k] for k in ("id", "project", "title", "status", "phase", "pr_url")} for t in b.service.tasks(b.who, limit=10)], ensure_ascii=False)
    t = b.service.task(b.who, task)
    return json.dumps({**{k: t[k] for k in ("id", "project", "title", "status", "phase", "branch", "pr_url", "error", "risks", "parts", "ci")},
                       "report": t["report"][:2000], "files": [f["path"] for f in t["file_list"]], "tests": [one_line(x) for x in t["tests"][-5:]],
                       "diff": t["diff"][:2500]}, ensure_ascii=False)


@registry.tool("prepare_deployment", "Checks whether a project can be deployed and puts the plan before the CEO. Deploys nothing.", project=PROJECT,
               target=Param("string", "Name of the deployment target", False, max_length=60))
def prepare_deployment(b: Toolbox, project: str = "", target: str = "") -> str:
    p = project_of(b, project)
    try:
        d = b.service.prepare_deployment(b.who, p.id, target)
    except EngineeringError as exc:
        if exc.status != 409:
            raise
        return str(exc)
    return json.dumps({"deployment": d.id, "status": d.status, "note": "The CEO sees the checks and the plan on the Engineering page and decides there."})
