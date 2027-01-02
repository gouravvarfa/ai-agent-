"""The Project Registry: which software projects exist, where their code is, and who may do what with them."""
from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .commands import check_command, check_install
from .errors import Denied, EngineeringError
from .git import good_branch
from .github import REPO_URL, TOKEN_NAME, GitHub, token_for
from .redact import SECRET_NAME, has_secret, redact, redact_data
from .runner import Runner
from .workspace import Store
from ..models import AuditEntry, Project, ProjectNote

LEVELS = ("none", "view", "run", "approve", "manage")   # each one includes those before it
NOTE_KINDS = ("architecture", "module", "convention", "decision", "bug", "document")
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Level = Literal["none", "view", "run", "approve", "manage"]


def now_ms() -> int:
    return int(time.time() * 1000)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Commands(Strict):
    test: list[Short] = []
    build: list[Short] = []
    lint: list[Short] = []
    typecheck: list[Short] = []

    @model_validator(mode="after")
    def allowed(self) -> Commands:
        for argv in (self.test, self.build, self.lint, self.typecheck):
            if argv:
                check_command(argv, scripts=True)
        return self


def relative(path: str) -> str:
    path = path.replace("\\", "/").strip("/") or "."
    if ".." in path.split("/") or ":" in path or not re.fullmatch(r"[\w./@+\- ]+", path):
        raise ValueError(f"'{path}' must be a path inside the project")
    return path


class Component(Strict):
    """A folder that is tested and built on its own, e.g. backend and frontend."""
    name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,30}$")]
    dir: Short = "."
    language: Literal["python", "node"]
    image: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._/-]{0,100}(:[\w.-]{1,60})?(@sha256:[0-9a-f]{64})?$")]
    manifests: list[Short] = []                # files that decide which dependencies are installed
    install: list[list[Short]] = []
    commands: Commands = Commands()
    env: dict[Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,60}$")], Short] = {}
    local_python: Short = ""                   # a Python that has the dependencies already (only for the local runner)

    @field_validator("dir")
    @classmethod
    def _dir(cls, v: str) -> str:
        return relative(v)

    @field_validator("manifests")
    @classmethod
    def _manifests(cls, v: list[str]) -> list[str]:
        return [relative(x) for x in v]

    @model_validator(mode="after")
    def _safe(self) -> Component:
        for argv in self.install:
            check_install(argv)
        for name, value in self.env.items():
            if value and SECRET_NAME.search(name) or has_secret(value):
                raise ValueError(f"{name} looks like a secret. Tests must work without real secrets.")
        return self


class ProjectIn(Strict):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    type: Annotated[str, StringConstraints(max_length=40)] = "web application"
    aliases: list[Short] = []
    git_provider: Literal["github"] = "github"
    repo_url: Short = ""
    default_branch: Short = "main"
    local_path: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    credential_env: Short = "GITHUB_TOKEN"
    backend: Short = ""
    frontend: Short = ""
    database: Short = ""
    components: list[Component] = []
    deployments: list[dict] = []
    access: dict[Literal["office", "chat"], Level] = {"office": "manage", "chat": "manage"}

    @field_validator("repo_url")
    @classmethod
    def _url(cls, v: str) -> str:
        if v and not REPO_URL.fullmatch(v):
            raise ValueError("The repository address must look like https://github.com/owner/name")
        return v

    @field_validator("default_branch")
    @classmethod
    def _branch(cls, v: str) -> str:
        if not good_branch(v):
            raise ValueError("This isn't a valid branch name")
        return v

    @field_validator("credential_env")
    @classmethod
    def _env(cls, v: str) -> str:
        if not TOKEN_NAME.fullmatch(v):
            raise ValueError("Give the NAME of the variable that holds the token: GITHUB_TOKEN or GITHUB_TOKEN_SOMETHING")
        return v

    @field_validator("deployments")
    @classmethod
    def _deployments(cls, v: list[dict]) -> list[dict]:
        from .deploy import check_target
        out = [check_target(t) for t in v]
        if len({t["name"] for t in out}) < len(out):
            raise ValueError("Two deployment targets have the same name")
        for t in out:
            if t["after"] and (t["after"] == t["name"] or t["after"] not in {x["name"] for x in out}):
                raise ValueError(f"{t['name']}: 'after' must be the name of another target")
        return out

    @model_validator(mode="after")
    def _whole(self) -> ProjectIn:
        if "manage" not in self.access.values():
            raise ValueError("At least one login must be able to manage the project")
        if len({c.name for c in self.components}) < len(self.components):
            raise ValueError("Two components have the same name")
        return self


class NewProject(ProjectIn):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,38}$")]


FIELDS = tuple(ProjectIn.model_fields)


def first_projects(scanner_repo: str, online: bool = False) -> list[dict]:
    """The projects the registry starts with. Online other people use the chat login too: there it may give tasks, and only
    the office login decides. Everything here was read from their repositories; what isn't known
    (folders on this computer, tokens) stays empty and is filled in on the Engineering page."""
    projects = [
        {"id": "scanner", "name": "A Group Scanner", "type": "stock scanner",
         "description": "Stock scanner: FastAPI backend with Angel One live data (on Render), React website (on Vercel).",
         "aliases": ["scanner", "stock scanner", "stockscanner", "a group"],
         "repo_url": f"https://github.com/{scanner_repo}", "credential_env": "GITHUB_TOKEN_SCANNER",
         "backend": "Python, FastAPI", "frontend": "React, TypeScript, Vite", "database": "SQLAlchemy (SQLite / PostgreSQL)",
         "components": [
             # the version its own Dockerfile uses; not "slim", because pyswisseph has to be compiled for it
             {"name": "backend", "dir": ".", "language": "python", "image": "python:3.12", "manifests": ["requirements.txt"],
              "install": [["pip", "install", "-r", "requirements.txt"]],
              "commands": {"test": ["python", "-m", "pytest", "-q"], "build": ["python", "-m", "compileall", "-q", "backend"]}},
             {"name": "frontend", "dir": "frontend", "language": "node", "image": "node:22-slim",
              "manifests": ["package.json", "package-lock.json"], "install": [["npm", "ci", "--ignore-scripts"]],
              "commands": {"test": ["npm", "test"], "build": ["npm", "run", "build"], "lint": ["npm", "run", "lint"]}}]},
        {"id": "sahi", "name": "SAHI Trading App", "type": "paper trading app",
         "description": "Paper-trading platform with virtual money. A push to main deploys to production (AWS EC2) by itself.",
         "aliases": ["sahi", "sahi trading", "trading app", "sahi app"],
         "repo_url": "https://github.com/lucky-9111/SAHI-trading-", "credential_env": "GITHUB_TOKEN_SAHI",
         "backend": "Python, FastAPI", "frontend": "React, TypeScript, Vite, Tailwind",
         "database": "SQLAlchemy, Alembic (SQLite, PostgreSQL-ready)",
         "components": [
             {"name": "backend", "dir": "backend", "language": "python", "image": "python:3.14-slim",
              "manifests": ["requirements.lock", "requirements-dev.lock"],
              "install": [["pip", "install", "--require-hashes", "--no-deps", "-r", "requirements.lock", "-r", "requirements-dev.lock"]],
              "env": {"DISABLE_AUTO_SYNC": "1", "DISABLE_ENGINE": "1", "FEED_MODE": "off"},
              "commands": {"test": ["python", "-m", "pytest", "-q"], "lint": ["python", "-m", "ruff", "check", "."],
                           "build": ["python", "-m", "compileall", "-q", "app"]}},
             {"name": "frontend", "dir": "frontend", "language": "node", "image": "node:22-slim",
              "manifests": ["package.json", "package-lock.json"], "install": [["npm", "ci", "--ignore-scripts"]],
              "commands": {"test": ["npm", "test"], "build": ["npm", "run", "build"]}}],
         "deployments": [{"name": "production", "adapter": "github_actions", "workflow": "deploy.yml", "ref": "main",
                          "inputs": {"reason": "Approved in the Agent Office"}}]},
        {"id": "office", "name": "Agent Office", "type": "web application",
         "description": "This app itself: the office, the chat and the Engineering page. A merge into main deploys it to Render and Vercel by itself.",
         "aliases": ["office", "agent office", "office app"],
         "repo_url": "https://github.com/gouravvarfa/ai-agent-", "credential_env": "GITHUB_TOKEN_OFFICE",
         "backend": "Python, FastAPI", "frontend": "HTML, CSS, JavaScript without a framework", "database": "SQLAlchemy, Alembic (SQLite / PostgreSQL)",
         "components": [   # not "slim": the tests need Git
             {"name": "app", "dir": ".", "language": "python", "image": "python:3.13", "manifests": ["requirements.txt", "requirements-dev.txt"],
              "install": [["pip", "install", "-r", "requirements-dev.txt"]],
              "commands": {"test": ["python", "-m", "pytest", "-q"], "build": ["python", "-m", "compileall", "-q", "pa", "tools", "migrations"]}}]},
    ]
    return [{**p, "access": {"office": "manage", "chat": "run"}} for p in projects] if online else projects


class Projects:
    def __init__(self, db: sessionmaker[Session], store: Store, runner: Runner, on_render: bool = False,
                 github: Callable[[str, str], GitHub] = GitHub):
        self.db, self.store, self.runner, self.on_render, self._github = db, store, runner, on_render, github

    # ---- registry -------------------------------------------------------------------------
    def seed(self, projects: list[dict]) -> None:
        with self.db.begin() as db:
            for p in projects:
                if db.get(Project, p["id"]) is None:   # one that was changed or removed is left alone
                    data = NewProject.model_validate(p).model_dump()
                    db.add(Project(**data, created_at=now_ms(), updated_at=now_ms()))

    def get(self, project_id: str, role: str | None = None, level: str = "view", usable: bool = False) -> Project:
        with self.db() as db:
            p = db.get(Project, project_id)
        if p is None or p.status == "removed" or (role and self.level(p, role) == "none"):
            raise EngineeringError("There's no such project.", 404)
        if role:
            self.need(p, role, level)
        if usable and p.status != "active":
            raise EngineeringError(f"The project {p.name} is switched off.", 409)
        return p

    @staticmethod
    def level(p: Project, role: str) -> str:
        return (p.access or {}).get(role, "none")

    def need(self, p: Project, role: str, level: str) -> None:
        if LEVELS.index(self.level(p, role)) < LEVELS.index(level):
            raise Denied(f"This login may not do that in {p.name} (needed: {level}).")

    def all(self, role: str) -> list[Project]:
        with self.db() as db:
            rows = db.scalars(select(Project).where(Project.status != "removed").order_by(Project.created_at, Project.id))
            return [p for p in rows if self.level(p, role) != "none"]

    def find(self, text: str, role: str) -> Project:
        """By id, name or another name. An unclear name is an error, never a guess."""
        want = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
        plain = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()  # noqa: E731
        projects = [p for p in self.all(role) if p.status == "active"]
        exact = [p for p in projects if want in {plain(p.id), plain(p.name), *map(plain, p.aliases)}]
        part = [p for p in projects if any(re.search(rf"\b{re.escape(plain(n))}\b", want) for n in (p.id, p.name, *p.aliases) if plain(n))]
        found = exact or part
        if len(found) != 1:
            names = ", ".join(f"{p.name} ({p.id})" for p in found or projects) or "none"
            raise EngineeringError(f"Which project is meant by '{text[:80]}'? {'These fit' if found else 'These exist'}: {names}.", 404)
        return found[0]

    def _check_local(self, data: dict) -> None:
        if self.on_render and (data.get("local_path") or any(c.get("local_python") for c in data.get("components", []))):
            raise EngineeringError("Folders on this computer can only be used when the app runs on your own computer.")
        if data.get("local_path") and not Path(data["local_path"]).is_absolute():
            raise EngineeringError("The local path must be complete, for example C:\\projects\\scanner.")

    def add(self, who: Any, data: NewProject) -> Project:
        values = data.model_dump()
        self._check_local(values)
        with self.db.begin() as db:
            old = db.get(Project, data.id)
            if old is not None and old.status != "removed":
                raise EngineeringError("There's already a project with this id.", 409)
            if old is not None and self.level(old, who.role) != "manage":
                raise Denied("This login may not bring this project back.")
            p = db.merge(Project(**values, status="active", health=None, created_at=now_ms(), updated_at=now_ms()))
            self.audit(db, who, "project added", p.id, {"name": p.name})
        return p

    def change(self, who: Any, project_id: str, changes: dict) -> Project:
        self.get(project_id, who.role, "manage")
        changes = dict(changes)
        status = changes.pop("status", None)
        with self.db.begin() as db:
            p = db.get(Project, project_id)
            values = ProjectIn.model_validate({**{f: getattr(p, f) for f in FIELDS}, **changes}).model_dump()
            self._check_local(values)
            changed = [f for f in FIELDS if getattr(p, f) != values[f]]
            for f in changed:
                setattr(p, f, values[f])
            if status is not None:
                if status not in ("active", "disabled"):
                    raise EngineeringError("The status is either active or disabled.")
                changed += ["status"] if p.status != status else []
                p.status = status
            p.updated_at = now_ms()
            self.audit(db, who, "project changed", p.id, {"fields": changed, "status": p.status})
        return p

    def remove(self, who: Any, project_id: str) -> None:
        """Only the registration goes. The repository, the CEO's folder and the history of tasks stay."""
        self.get(project_id, who.role, "manage")
        with self.db.begin() as db:
            p = db.get(Project, project_id)
            p.status, p.updated_at = "removed", now_ms()
            self.audit(db, who, "project removed", p.id, {})

    @staticmethod
    def audit(db: Session, who: Any, action: str, project_id: str | None, details: dict) -> None:
        db.add(AuditEntry(user_id=getattr(who, "user_id", None), role=getattr(who, "role", "system"), action=action,
                          project_id=project_id, details=redact_data(details), created_at=now_ms()))

    def view(self, p: Project, role: str) -> dict:
        out = {f: getattr(p, f) for f in ("id", "status", "health", "sync", "libraries", "created_at", "updated_at", *FIELDS)}
        out["my_level"] = self.level(p, role)
        out["token_set"] = bool(token_for(p.credential_env))
        if LEVELS.index(out["my_level"]) < LEVELS.index("manage"):
            out["local_path"] = ""
        return out

    # ---- repository ---------------------------------------------------------------------------
    def github(self, p: Project) -> GitHub:
        return self._github(p.repo_url, token_for(p.credential_env))

    def refresh(self, p: Project) -> tuple[str, list[str]]:
        return self.store.refresh(p.id, p.repo_url, p.local_path, token_for(p.credential_env), p.default_branch)

    def check(self, who: Any, project_id: str) -> dict:
        """Can the code be reached, may branches be pushed, can tests run? Every line is the result of trying it."""
        p = self.get(project_id, who.role, "run")
        lines: list[dict] = []

        def line(name: str, state: str, text: str) -> None:
            lines.append({"name": name, "state": state, "text": redact(text)})

        try:
            commit, sources = self.refresh(p)
            bad = [s for s in sources if s.startswith("(")]
            line("Code", "warning" if bad else "ok", f"{p.default_branch} at {commit[:8]}, from {' and '.join(s for s in sources if s not in bad)} {' '.join(bad)}".strip())
        except EngineeringError as exc:
            commit = ""
            line("Code", "problem", str(exc))
        if p.local_path and Path(p.local_path, ".git").exists():
            try:
                out = subprocess.run(["git", "--no-optional-locks", "-C", p.local_path, "status", "--porcelain"], capture_output=True,
                                     text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
                if out.strip():
                    line("Your folder", "warning", f"{len(out.splitlines())} uncommitted changes there. Isha only sees what is committed.")
            except (OSError, subprocess.SubprocessError):
                pass
        if p.repo_url and commit:
            try:
                theirs = self.store.git(p.id)("ls-remote", "--symref", p.repo_url, "HEAD", token=token_for(p.credential_env), timeout=30)
                named = re.search(r"(?m)^ref: refs/heads/(\S+)\s+HEAD", theirs)
                if named:
                    same = named[1] == p.default_branch
                    line("Main branch", "ok" if same else "warning", f"GitHub's main branch is {named[1]}" + ("" if same else f", but {p.default_branch} is set here"))
            except EngineeringError as exc:
                line("Main branch", "warning", f"GitHub couldn't be asked: {exc}")
        token = token_for(p.credential_env)
        if not p.repo_url:
            line("GitHub", "warning", "No repository address is set: approved changes stay on this computer.")
        elif not token:
            line("GitHub", "warning", f"{p.credential_env} isn't set: approved changes are committed here but not pushed.")
        else:
            try:
                info = self.github(p).info()
                line("GitHub", "ok" if info["can_push"] else "warning",
                     f"{info['name']}: " + ("branches can be pushed" if info["can_push"] else "the token can only read"))
            except EngineeringError as exc:
                line("GitHub", "problem", str(exc))
        problem = self.runner.problem()
        line("Tests", "problem" if problem else "ok" if self.runner.isolated else "warning", problem or (
            "Run inside Docker" if self.runner.isolated else "Run directly on this computer, without a sandbox"))
        if not p.components:
            line("Commands", "warning", "No test or build commands are set.")
        state = next((s for s in ("problem", "warning") if any(x["state"] == s for x in lines)), "ok")
        health = {"state": state, "lines": lines, "commit": commit, "checked_at": now_ms()}
        with self.db.begin() as db:
            db.get(Project, p.id).health = health
        return health

    # ---- what she knows about a project ----------------------------------------------------------
    def remember(self, project_id: str, kind: str, text: str, task_id: int | None = None, commit: str = "", files: list[str] | None = None) -> None:
        text = redact(text.strip())[:3000]
        with self.db.begin() as db:
            same = db.scalar(select(ProjectNote).where(ProjectNote.project_id == project_id, ProjectNote.kind == kind,
                                                       ProjectNote.text == text))
            if kind == "overview":   # there is only the newest one
                for old in db.scalars(select(ProjectNote).where(ProjectNote.project_id == project_id, ProjectNote.kind == kind)):
                    db.delete(old)
            elif same:
                same.outdated, same.commit = False, commit or same.commit   # said again: it still holds
                return
            db.add(ProjectNote(project_id=project_id, kind=kind, text=text, task_id=task_id, commit=commit, files=files or [], created_at=now_ms()))

    def refresh_overview(self, project_id: str, view: Any, commit: str) -> None:
        """Her picture of the whole project, worked out from its files whenever the main branch has moved."""
        old = next((n for n in self.notes(project_id) if n.kind == "overview"), None)
        if old is None or old.commit != commit:
            self.remember(project_id, "overview", view.summary(), commit=commit)

    def mark_outdated(self, project_id: str, files: set[str]) -> int:
        """Notes about files that others have changed since: still shown, but as doubtful. What was done stays done."""
        with self.db.begin() as db:
            touched = [n for n in db.scalars(select(ProjectNote).where(ProjectNote.project_id == project_id, ProjectNote.outdated.is_(False)))
                       if n.kind not in ("overview", "change", "decision") and files & set(n.files)]
            for n in touched:
                n.outdated = True
        return len(touched)

    def note(self, who: Any, project_id: str, kind: str, text: str) -> None:
        """Something the CEO wants her to know."""
        self.get(project_id, who.role, "run")
        if kind not in NOTE_KINDS:
            raise EngineeringError(f"The kind is one of: {', '.join(NOTE_KINDS)}.")
        if has_secret(text):
            raise EngineeringError("This looks like it contains a secret. Notes are read by the AI, so it wasn't saved.")
        self.remember(project_id, kind, text)
        with self.db.begin() as db:
            self.audit(db, who, "note added", project_id, {"kind": kind})

    def notes(self, project_id: str) -> list[ProjectNote]:
        with self.db() as db:
            return list(db.scalars(select(ProjectNote).where(ProjectNote.project_id == project_id).order_by(ProjectNote.id.desc()).limit(300)))

    def forget(self, who: Any, project_id: str, note_id: int) -> None:
        self.get(project_id, who.role, "manage")
        with self.db.begin() as db:
            note = db.get(ProjectNote, note_id)
            if note is None or note.project_id != project_id:
                raise EngineeringError("There's no such note.", 404)
            db.delete(note)

    def context(self, project_id: str, request: str, limit: int = 4000) -> str:
        """The overview, and of the other notes only those that fit the request, newest first among equals."""
        words = {w for w in re.findall(r"[a-z0-9_]{3,}", request.lower())} - {"the", "and", "for", "with", "change", "project"}
        notes = self.notes(project_id)
        score = lambda n: len(words & set(re.findall(r"[a-z0-9_]{3,}", n.text.lower()))) + (n.kind in ("convention", "decision"))  # noqa: E731
        chosen = [n for n in notes if n.kind == "overview"] + sorted((n for n in notes if n.kind != "overview" and score(n)), key=score, reverse=True)[:12]
        out = ""
        for n in chosen:
            piece = f"- [{n.kind}{', may be outdated: check it' if n.outdated else ''}] {n.text}\n"
            if len(out) + len(piece) > limit:
                continue
            out += piece
        return out


def folder_overview(files: list[str]) -> str:
    """The shape of a repository: folders with the number of files in them."""
    count: dict[str, int] = {}
    for f in files:
        parts = f.split("/")
        for depth in range(1, min(len(parts), 4)):
            key = "/".join(parts[:depth])
            count[key] = count.get(key, 0) + 1
    shown = sorted(k for k, n in count.items() if k.count("/") < 2 or n > 3)
    top = [f for f in files if "/" not in f]
    return "\n".join([f"{'  ' * k.count('/')}{k.rsplit('/', 1)[-1]}/ ({count[k]} files)" for k in shown[:120]] + top[:40])
