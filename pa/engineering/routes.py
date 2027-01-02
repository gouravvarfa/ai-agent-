"""The Engineering page's web addresses: /api/eng/... Both logins may come in; what each may do is set per project."""
# No "from __future__ import annotations" here: FastAPI could then not find the type `Me` made inside install().
from typing import Annotated, Any, Callable, Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from ..auth import Identity
from . import evaluate
from .errors import EngineeringError
from .projects import NewProject
from .redact import redact
from .service import Engineering

Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class TaskIn(BaseModel):
    project_id: str = Field(max_length=40)
    request: Words
    plan_first: bool = False


class NoteIn(BaseModel):
    kind: str = Field(max_length=20)
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]


class InstructionIn(BaseModel):
    text: Words


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject", "request_changes"]
    fingerprint: str = Field(max_length=64)
    note: str = Field("", max_length=4000)


class DeployIn(BaseModel):
    project_id: str = Field(max_length=40)
    target: str = Field("", max_length=60)
    action: Literal["deploy", "rollback"] = "deploy"


class DeployDecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    fingerprint: str = Field(max_length=64)
    note: str = Field("", max_length=4000)


def readable(exc: ValidationError) -> str:
    return " ".join(f"{'.'.join(map(str, e['loc'])) or 'project'}: {e['msg'].removeprefix('Value error, ')}." for e in exc.errors()[:4])


def install(app: FastAPI, service: Engineering, who_is: Callable[[Request], Identity]) -> None:
    router = APIRouter(prefix="/api/eng")
    Me = Annotated[Identity, Depends(who_is)]
    projects = service.projects

    @app.exception_handler(EngineeringError)
    async def failed(_request: Request, exc: EngineeringError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, exc.status)

    @app.exception_handler(ValidationError)
    async def wrong(_request: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse({"detail": readable(exc)}, 422)

    @router.get("/status")
    def status(who: Me) -> dict:
        return {**service.status(), "role": who.role}

    # ---- projects ----
    @router.get("/projects")
    def project_list(who: Me) -> list:
        return [projects.view(p, who.role) for p in projects.all(who.role)]

    @router.post("/projects")
    def project_add(who: Me, body: dict[str, Any]) -> dict:
        return projects.view(projects.add(who, NewProject.model_validate(body)), who.role)

    @router.patch("/projects/{project_id}")
    def project_change(who: Me, project_id: str, body: dict[str, Any]) -> dict:
        return projects.view(projects.change(who, project_id, body), who.role)

    @router.delete("/projects/{project_id}")
    def project_remove(who: Me, project_id: str) -> dict:
        projects.remove(who, project_id)
        return {"ok": True}

    @router.post("/projects/{project_id}/check")
    def project_check(who: Me, project_id: str) -> dict:
        return projects.check(who, project_id)

    @router.get("/projects/{project_id}/notes")
    def notes(who: Me, project_id: str) -> list:
        projects.get(project_id, who.role)
        return [{"id": n.id, "kind": n.kind, "text": n.text, "task_id": n.task_id, "outdated": n.outdated, "files": n.files, "at": n.created_at}
                for n in projects.notes(project_id)]

    @router.post("/projects/{project_id}/notes")
    def note_add(who: Me, project_id: str, body: NoteIn) -> dict:
        projects.note(who, project_id, body.kind, body.text)
        return {"ok": True}

    @router.post("/projects/{project_id}/sync")
    def sync(who: Me, project_id: str) -> dict:
        return service.watch.project(projects.get(project_id, who.role, "run", usable=True))

    @router.get("/projects/{project_id}/code")
    def code(who: Me, project_id: str, q: Annotated[str, Query(min_length=2, max_length=300)]) -> list:
        """Searches the main branch as it was last fetched."""
        project = projects.get(project_id, who.role)
        commit = (project.sync or {}).get("commit") or (project.health or {}).get("commit") or projects.refresh(project)[0]
        ws = service.store.main_copy(project.id, commit)
        view = service.index.view(project.id, ws)
        return [{"path": h.path, "first": h.first, "last": h.last, "name": h.name, "why": h.why, "text": redact(view.show([h], ws, 40).split("\n", 1)[1])} for h in view.search(q, 8)]

    @router.post("/projects/{project_id}/libraries")
    def libraries(who: Me, project_id: str) -> dict:
        return service.scan_libraries(who, project_id)

    @router.post("/projects/{project_id}/up")
    def up(who: Me, project_id: str) -> list:
        return service.is_it_up(who, project_id)

    @router.delete("/projects/{project_id}/notes/{note_id}")
    def note_remove(who: Me, project_id: str, note_id: int) -> dict:
        projects.forget(who, project_id, note_id)
        return {"ok": True}

    @router.get("/projects/{project_id}/github")
    def github(who: Me, project_id: str) -> dict:
        gh = projects.github(projects.get(project_id, who.role))
        info = gh.info()
        return {**info, "branches": gh.branches(), "commits": gh.commits(info["default_branch"]), "pulls": gh.pulls()}

    @router.get("/projects/{project_id}/github/pulls/{number}")
    def pull(who: Me, project_id: str, number: int) -> dict:
        return projects.github(projects.get(project_id, who.role)).pull(number)

    @router.get("/projects/{project_id}/github/repositories")
    def repositories(who: Me, project_id: str) -> list:
        return projects.github(projects.get(project_id, who.role, "manage")).repositories()

    # ---- tasks ----
    @router.get("/tasks")
    def task_list(who: Me, project_id: str = "", conversation_id: int | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list:
        return service.tasks(who, project_id, conversation_id, limit)

    @router.post("/tasks")
    def task_add(who: Me, body: TaskIn) -> dict:
        return service.brief(service.create(who, body.project_id, body.request, plan_first=body.plan_first))

    @router.get("/tasks/{task_id}")
    def task(who: Me, task_id: int) -> dict:
        return service.task(who, task_id)

    @router.get("/tasks/{task_id}/diff")
    def diff(who: Me, task_id: int) -> PlainTextResponse:
        return PlainTextResponse(service.task(who, task_id)["diff"], headers={"Content-Disposition": f'attachment; filename="task-{task_id}.patch"'})

    @router.post("/tasks/{task_id}/continue")
    def task_continue(who: Me, task_id: int, body: InstructionIn) -> dict:
        return service.brief(service.follow_up(who, task_id, body.text))

    @router.post("/tasks/{task_id}/retry")
    def task_retry(who: Me, task_id: int) -> dict:
        return service.brief(service.retry(who, task_id))

    @router.post("/tasks/{task_id}/update")
    def task_update(who: Me, task_id: int) -> dict:
        return service.brief(service.bring_up_to_date(who, task_id))

    @router.post("/tasks/{task_id}/fix-checks")
    def task_fix(who: Me, task_id: int) -> dict:
        return service.brief(service.fix_checks(who, task_id))

    @router.post("/tasks/{task_id}/cancel")
    def task_cancel(who: Me, task_id: int) -> dict:
        return service.brief(service.cancel(who, task_id))

    @router.post("/tasks/{task_id}/decision")
    def task_decide(who: Me, task_id: int, body: DecisionIn) -> dict:
        return service.brief(service.decide(who, task_id, body.decision, body.fingerprint, body.note))

    # ---- deployments ----
    @router.get("/deployments")
    def deployment_list(who: Me, project_id: str = "") -> list:
        return service.deployments(who, project_id)

    @router.post("/deployments")
    def deployment_add(who: Me, body: DeployIn) -> dict:
        return {"id": service.prepare_deployment(who, body.project_id, body.target, body.action).id}

    @router.post("/deployments/{deployment_id}/decision")
    def deployment_decide(who: Me, deployment_id: int, body: DeployDecisionIn) -> dict:
        return {"status": service.decide_deployment(who, deployment_id, body.decision, body.fingerprint, body.note).status}

    @router.get("/monitor")
    def monitor(who: Me, days: Annotated[int, Query(ge=1, le=90)] = 7, project_id: str = "") -> dict:
        return {**service.monitor.overview(who, days, project_id), "evaluations": evaluate.saved(service.store.root / "evals")}

    @router.get("/audit")
    def audit(who: Me) -> list:
        return service.audit_log(who)

    app.include_router(router)
