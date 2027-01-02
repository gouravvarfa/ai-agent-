"""What the agents did, how long it took and what it used. Counted from the database, never from what an AI says."""
from __future__ import annotations

import logging
import re
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from sqlalchemy import case, func, or_, select

from .projects import now_ms
from ..models import Deployment, EngineeringTask, ModelCall, TaskEvent, ToolExecution

if TYPE_CHECKING:
    from .service import Engineering

log = logging.getLogger(__name__)
TASK: ContextVar[int | None] = ContextVar("engineering_task", default=None)
ROLE: ContextVar[str] = ContextVar("engineering_role", default="")   # which colleague asks; several may use the same model


def read_prices(text: str) -> dict[str, tuple[float, float]]:
    """claude=5/25, groq/some-model=0.1/0.3: money for a million tokens read and written. Prices change, so they aren't built in."""
    out = {}
    for name, read, written in re.findall(r"([\w./:-]+)\s*=\s*([\d.]+)\s*/\s*([\d.]+)", text):
        try:
            out[name] = (float(read), float(written))
        except ValueError:
            log.warning("LLM_PRICES: '%s' isn't a price", name)
    return out


class Monitor:
    def __init__(self, service: Engineering, prices: str = ""):
        self.s, self.prices = service, read_prices(prices)

    def model_call(self, about: dict) -> None:
        with self.s.db.begin() as db:
            db.add(ModelCall(task_id=TASK.get(), created_at=now_ms(), **{**about, "agent": (ROLE.get() or about["agent"])[:40], "route": about["route"][:120]}))

    def cost(self, route: str, read: int, written: int) -> float | None:
        price = self.prices.get(route) or self.prices.get(route.split("/")[0])
        return None if price is None else (read * price[0] + written * price[1]) / 1e6

    def _sum(self, rows: list[tuple[str, int, int]]) -> float | None:
        """Nothing rather than a wrong sum, when a price is missing."""
        costs = [self.cost(route, read, written) for route, read, written in rows if read or written]
        return round(sum(c for c in costs if c is not None), 4) if costs and None not in costs else None

    def task_usage(self, task_id: int) -> dict:
        with self.s.db() as db:
            rows = db.execute(select(ModelCall.route, func.count(), func.sum(ModelCall.tokens_in), func.sum(ModelCall.tokens_out))
                              .where(ModelCall.task_id == task_id).group_by(ModelCall.route)).all()
        return {"requests": sum(r[1] for r in rows), "tokens_in": sum(r[2] for r in rows), "tokens_out": sum(r[3] for r in rows),
                "cost": self._sum([(r[0], r[2], r[3]) for r in rows])}

    def overview(self, who: Any, days: int = 7, project_id: str = "") -> dict:
        since, mine = now_ms() - days * 86_400_000, [p.id for p in self.s.projects.all(who.role) if not project_id or p.id == project_id]
        count_if = lambda test: func.coalesce(func.sum(case((test, 1), else_=0)), 0)  # noqa: E731
        with self.s.db() as db:
            tasks = list(db.scalars(select(EngineeringTask).where(EngineeringTask.project_id.in_(mine), EngineeringTask.created_at > since)))
            ids = select(EngineeringTask.id).where(EngineeringTask.project_id.in_(mine))
            # the chat's own requests belong to no project: they count only when no project is chosen
            calls = [ModelCall.created_at > since, ModelCall.task_id.in_(ids) if project_id else or_(ModelCall.task_id.in_(ids), ModelCall.task_id.is_(None))]
            models = db.execute(select(ModelCall.route, func.count(), count_if(ModelCall.problem == ""), func.coalesce(func.sum(ModelCall.tokens_in), 0),
                                       func.coalesce(func.sum(ModelCall.tokens_out), 0), func.avg(ModelCall.duration_ms)).where(*calls).group_by(ModelCall.route)).all()
            problems = db.execute(select(ModelCall.route, ModelCall.problem, func.count()).where(*calls, ModelCall.problem != "", ModelCall.problem != "cancelled")
                                  .group_by(ModelCall.route, ModelCall.problem)).all()
            agents = db.execute(select(ModelCall.agent, func.count(), func.coalesce(func.sum(ModelCall.tokens_in), 0), func.coalesce(func.sum(ModelCall.tokens_out), 0))
                                .where(*calls).group_by(ModelCall.agent)).all()
            tools = db.execute(select(ToolExecution.tool, func.count(), count_if(ToolExecution.ok.is_(False)), func.avg(ToolExecution.duration_ms))
                               .where(ToolExecution.created_at > since, ToolExecution.task_id.in_(ids)).group_by(ToolExecution.tool).order_by(func.count().desc())).all()
            errors = db.execute(select(TaskEvent.task_id, TaskEvent.text, TaskEvent.created_at).where(TaskEvent.kind == "problem", TaskEvent.created_at > since,
                                                                                                      TaskEvent.task_id.in_(ids)).order_by(TaskEvent.id.desc()).limit(20)).all()
            deployments = db.execute(select(Deployment.status, func.count()).where(Deployment.project_id.in_(mine), Deployment.created_at > since).group_by(Deployment.status)).all()
        ended = [t for t in tasks if t.status in ("completed", "failed")]
        times = sorted(t.finished_at - t.created_at for t in ended if t.finished_at)
        runs = [r for t in tasks for r in t.tests if r["kind"] == "test"]
        return {
            "days": days, "projects": mine,
            "tasks": {"total": len(tasks), **{s: sum(t.status == s for t in tasks) for s in ("queued", "running", "waiting_approval", "completed", "failed", "cancelled")},
                      "median_seconds": round(times[len(times) // 2] / 1000) if times else None},
            "tests": {"runs": len(runs), "not_ok": sum(not r["ok"] for r in runs), "passed": sum(r["passed"] for r in runs), "failed": sum(r["failed"] for r in runs)},
            "models": [{"route": r, "requests": n, "answered": int(good), "tokens_in": int(i), "tokens_out": int(o), "average_ms": round(ms or 0), "cost": self._sum([(r, i, o)]),
                        "problems": {p: k for route, p, k in problems if route == r}} for r, n, good, i, o, ms in models],
            "cost": self._sum([(r, i, o) for r, _, _, i, o, _ in models]), "prices_set": bool(self.prices),
            "agents": [{"agent": a or "chat", "requests": n, "tokens_in": int(i), "tokens_out": int(o)} for a, n, i, o in agents],
            "tools": [{"tool": t, "calls": n, "failed": int(bad), "average_ms": round(ms or 0)} for t, n, bad, ms in tools],
            "errors": [{"task": t, "text": text[:400], "at": at} for t, text, at in errors],
            "deployments": {s: n for s, n in deployments}}
