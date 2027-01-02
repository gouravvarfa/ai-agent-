"""Engineering tasks and deployments: saved in the database, done in the background, decided on by the CEO.

Everything a task is and has done is in the database, so a closed browser or a restart of the app loses nothing.
One process does the work, like the chat's live connections (chat/ws.py).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from . import libraries
from .agent import PAUSES
from .deploy import Adapter, GitHubActions, Render, Ssh, check_health, line
from .embed import Ollama
from .errors import Denied, EngineeringError, Stopped
from .flow import Flow
from .github import GitHub, token_for
from .index import CodeIndex
from .monitor import TASK, Monitor
from .projects import Projects, now_ms
from .redact import redact
from .reports import one_line, test_report
from .runner import Runner, make_runner
from .sync import Watch
from .tools import Context, registry, run_kind
from .workspace import Store
from ..llm.types import AllFailed, NotConfigured
from ..models import AppSetting, Approval, AuditEntry, Deployment, EngineeringTask, Project, TaskEvent, TaskStep, ToolExecution
from ..net import tls

log = logging.getLogger(__name__)
AGENT = "developer"        # Isha: the same agent the office and the chat know
WORKERS = 2
MAX_PER_HOUR, MAX_WAITING = 30, 10
MAX_RESTARTS = 3
KEEP_DAYS = 30             # the working copy of a finished task; what was approved stays in the project's store
OPEN = ("queued", "running", "waiting_approval")


class Engineering:
    def __init__(self, db: sessionmaker[Session], gateway: Any, settings: Any, chat: Any = None, office: Any = None,
                 runner: Runner | None = None, github: Callable[[str, str], GitHub] = GitHub,
                 adapters: dict[str, Adapter] | None = None, pauses: tuple[float, ...] = PAUSES):
        self.db, self.gateway, self.chat, self.office, self.pauses = db, gateway, chat, office, pauses
        self.store = Store(settings.engineering_dir)
        self.runner = runner or make_runner(settings.engineering_runner, self.store, settings.on_render)
        self.projects = Projects(db, self.store, self.runner, settings.on_render, github)
        self.adapters: dict[str, Adapter] = adapters or {
            "github_actions": GitHubActions(self.projects.github), "ssh": Ssh(self.store.home), "render": Render()}
        self.http = httpx.Client(timeout=15, verify=tls(), follow_redirects=True)
        self.reviews = settings.engineering_reviews
        self.index = CodeIndex(settings.engineering_dir / "index", Ollama(settings.ollama_base_url, settings.engineering_embed_model)
                               if settings.engineering_embed_model else None)
        self.monitor = Monitor(self, settings.llm_prices)
        gateway.on_call = self.monitor.model_call
        self.watch = Watch(self, settings.engineering_sync_minutes)
        self._claiming = threading.Lock()
        self._news = threading.Condition()
        self._stops: dict[int, threading.Event] = {}
        self._threads: list[threading.Thread] = []
        self._closing = threading.Event()

    # ================================================================ the worker
    def start(self) -> None:
        """At the start of the app: takes up again what was interrupted."""
        with self.db.begin() as db:
            for t in db.scalars(select(EngineeringTask).where(EngineeringTask.status == "running")):
                t.restarts += 1
                if t.cancel_requested:
                    t.status, t.finished_at = "cancelled", now_ms()
                elif t.restarts > MAX_RESTARTS:
                    t.status, t.error, t.finished_at = "failed", "The app was restarted several times during this task.", now_ms()
                else:
                    t.status = "queued"
                    self._event(db, t.id, "phase", "The app was restarted; the task goes on")
            db.execute(update(Deployment).where(Deployment.status == "running").values(status="queued"))
            old = [t.id for t in db.scalars(select(EngineeringTask).where(
                EngineeringTask.finished_at < now_ms() - KEEP_DAYS * 864e5)) if self.store.task_dir(t.id).exists()]
            for step in db.scalars(select(TaskStep).where(TaskStep.kind == "review", TaskStep.status == "running")):
                step.status, step.result, step.finished_at = "failed", "Interrupted by a restart.", now_ms()
        for task_id in old:
            self.store.discard(task_id)
        self.wake()
        self.watch.start()

    def wake(self) -> None:
        if self._closing.is_set():
            return
        with self._news:
            while len(self._threads) < WORKERS:
                t = threading.Thread(target=self._loop, name=f"engineering-{len(self._threads)}", daemon=True)
                self._threads.append(t)
                t.start()
            self._news.notify_all()

    def close(self) -> None:
        """A running task stays 'running' in the database and goes on after the next start."""
        self._closing.set()
        with self._news:
            self._news.notify_all()
        self.watch.close()
        for t in self._threads:
            t.join(10)
        self.index.close()

    def _loop(self) -> None:
        while not self._closing.is_set():
            try:
                job = self._claim()
                if job is None:
                    with self._news:
                        self._news.wait(5)
                    continue
                job()
            except Exception:
                log.exception("the engineering worker had an error")
                time.sleep(1)

    def _claim(self) -> Callable[[], None] | None:
        with self._claiming, self.db.begin() as db:
            t = db.scalar(select(EngineeringTask).where(EngineeringTask.status == "queued").order_by(EngineeringTask.updated_at).limit(1))
            if t is not None:
                t.status, t.error, t.updated_at = "running", "", now_ms()
                self._stops[t.id] = threading.Event()
                if t.cancel_requested:
                    self._stops[t.id].set()
                task_id, stage = t.id, t.stage
                return lambda: self._do(task_id, self._publish if stage == "publish" else self._work)
            d = db.scalar(select(Deployment).where(Deployment.status.in_(("preparing", "queued"))).order_by(Deployment.id).limit(1))
            if d is not None and not (d.status == "preparing" and d.external.get("claimed")):
                deployment_id, preparing = d.id, d.status == "preparing"
                if preparing:
                    d.external = {"claimed": now_ms()}
                else:
                    d.status = "running"
                return lambda: (self._prepare if preparing else self._deploy)(deployment_id)
        return None

    def _do(self, task_id: int, what: Callable[[EngineeringTask], None]) -> None:
        token = TASK.set(task_id)   # so that every request to an AI is counted for this task
        try:
            what(self._task(task_id))
        except Stopped:
            if not self._closing.is_set():
                self._end(task_id, "cancelled", "Cancelled")
        except (EngineeringError, AllFailed, NotConfigured) as exc:
            self._end(task_id, "failed", "Failed", redact(str(exc)))
        except Exception:
            log.exception("task %s failed", task_id)
            self._end(task_id, "failed", "Failed", "Something unexpected went wrong in the app. Please try again.")
        finally:
            TASK.reset(token)
            self._stops.pop(task_id, None)
            if self.office:
                self.office.set_busy(AGENT, None)

    # ================================================================ small helpers
    def _task(self, task_id: int) -> EngineeringTask:
        with self.db() as db:
            t = db.get(EngineeringTask, task_id)
        if t is None:
            raise EngineeringError("There's no such task.", 404)
        return t

    @staticmethod
    def _event(db: Session, task_id: int, kind: str, text: str) -> None:
        db.add(TaskEvent(task_id=task_id, kind=kind, text=redact(text)[:4000], created_at=now_ms()))

    def _update(self, task_id: int, event: tuple[str, str] | None = None, **values: Any) -> None:
        with self.db.begin() as db:
            t = db.get(EngineeringTask, task_id)
            for key, value in values.items():
                setattr(t, key, value)
            t.updated_at = now_ms()
            if event:
                self._event(db, task_id, *event)
        self.publish(task_id)

    def _phase(self, task_id: int, text: str) -> None:
        if self._task(task_id).phase != text[:200]:
            self._update(task_id, ("phase", text), phase=text[:200])
            if self.office:
                self.office.set_busy(AGENT, f"Task #{task_id}: {text}"[:90])

    def publish(self, task_id: int) -> None:
        """Shows the task's new state in every open window of its conversation."""
        t = self._task(task_id)
        if self.chat and t.conversation_id:
            self.chat.publish(t.conversation_id, {"type": "task", "conversation_id": t.conversation_id, "task": self.brief(t)})

    def _say(self, t: EngineeringTask, text: str) -> None:
        if not (self.chat and t.conversation_id):
            return
        try:
            self.chat.agent_says(t.conversation_id, AGENT, redact(text)[:8000])
        except Exception as exc:  # noqa: BLE001 - e.g. she was taken out of the group; the task itself is fine
            log.info("the result of task %s couldn't be posted: %s", t.id, exc)

    def _end(self, task_id: int, status: str, phase: str, error: str = "") -> None:
        self._update(task_id, ("problem" if error else "phase", error or phase), status=status, phase=phase, error=error, finished_at=now_ms())
        if error:
            self._say(self._task(task_id), f"I couldn't finish task #{task_id}: {error}")

    # ================================================================ doing a task
    def _work(self, t: EngineeringTask) -> None:
        Flow(self, t).run()

    def _publish(self, t: EngineeringTask) -> None:
        """After the approval: commit exactly what was shown, then push the branch and open the pull request."""
        with self.db() as db:
            a = db.scalar(select(Approval).where(Approval.task_id == t.id, Approval.status == "approved").order_by(Approval.id.desc()).limit(1))
        if a is None:
            raise Denied("There's no approval for this.")
        project = self.projects.get(t.project_id, usable=True)
        if not t.branch.startswith("agent/") or t.branch == project.default_branch:
            raise Denied("Only her own branches may be published.")
        ws = self.store.workspace(project.id, t.id)
        if not ws.exists:
            raise EngineeringError("The working copy of this task is gone. Please start the task again.")
        token = token_for(project.credential_env)
        newest, sources = self.projects.refresh(project)
        if not (t.commit and ws.git("rev-parse", f"{t.commit}^{{tree}}").strip() == a.fingerprint):   # one that only couldn't be pushed is pushed as it is
            clash = ws.conflicts(newest) if newest != t.base_commit else []
            if clash:
                raise EngineeringError(f"{project.default_branch} has changed at the same places since you looked ({', '.join(clash[:5])}), so nothing was committed. "
                                       "Use 'Bring up to date' and look at the result again.", 409)
        theirs = f"refs/src/github/{t.branch}"
        if "GitHub" in sources and self.store.git(project.id).has(theirs) and t.commit != self.store.git(project.id).sha(theirs) and not (
                t.commit and self.store.git(project.id).contains(self.store.git(project.id).sha(theirs), t.commit)):
            raise EngineeringError(f"Somebody else has added commits to {t.branch} on GitHub, so nothing was pushed over them. Please go on there, or start a new task.", 409)
        self._phase(t.id, "Committing the approved changes")
        commit = ws.commit(f"{t.title}\n\n{(t.plan or {}).get('summary', '')}\n\nTask #{t.id}, approved by the CEO.", a.fingerprint)
        self._update(t.id, ("phase", f"Committed {commit[:10]} on {t.branch}"), commit=commit)
        where = ""
        if project.repo_url and token:
            self._phase(t.id, "Pushing the branch to GitHub")
            self.store.git(project.id)("push", "--quiet", project.repo_url, f"refs/heads/{t.branch}:refs/heads/{t.branch}", token=token, timeout=300)
            self._phase(t.id, "Opening the pull request")
            pull = self.projects.github(project).open_pull(t.branch, project.default_branch, t.title, self._pull_text(t))
            self._update(t.id, ("phase", f"Pull request #{pull['number']} is open"), pr_url=pull["url"], ci={"number": pull["number"], "pull": "open", "state": "pending", "checks": []})
            where = f"The pull request is open: {pull['url']}\nYou merge it on GitHub when you are ready; I never do."
        else:
            where = f"It is on the branch {t.branch} in my copy on this computer. It wasn't pushed, because {project.credential_env} isn't set."
        self.projects.remember(project.id, "change", f"Task #{t.id}: {t.title}. {(t.plan or {}).get('summary', '')} Files: "
                               + ", ".join(f["path"] for f in t.files[:8]), t.id, commit, [f["path"] for f in t.files[:40]])
        self._update(t.id, ("phase", "Done"), status="completed", phase="Done", stage="work", finished_at=now_ms())
        self._say(t, f"Task #{t.id} is committed as you approved it. {where}")

    @staticmethod
    def _pull_text(t: EngineeringTask) -> str:
        tests = "\n".join(f"- {one_line(x)}" for x in t.tests[-6:]) or "- none were run"
        risks = "\n".join(f"- {r['level']}: {r['text']}" for r in t.risks) or "- none found"
        return redact(f"{t.report}\n\n### Tests\n{tests}\n\n### Look at twice\n{risks}\n\nMade by Isha (AI Developer) in the Agent Office, "
                      f"task #{t.id}. The change was approved there; the merge is a separate decision.")

    # ================================================================ what the CEO can do with tasks
    def create(self, who: Any, project_id: str, request: str, title: str = "", conversation_id: int | None = None,
               message_id: int | None = None, plan_first: bool = False) -> EngineeringTask:
        project = self.projects.get(project_id, who.role, "view", usable=True)
        if not self.gateway.ready:
            raise EngineeringError("The agents' AI isn't set up, so no task can be started.", 503)
        request = redact(request.strip())
        title = re.sub(r"\s+", " ", redact(title or request)).strip()[:120]
        with self.db.begin() as db:
            if message_id is not None:
                same = db.scalar(select(EngineeringTask).where(EngineeringTask.conversation_id == conversation_id, EngineeringTask.message_id == message_id,
                                                               EngineeringTask.project_id == project_id))
                if same is not None:
                    return same
            count = lambda *where: db.scalar(select(func.count()).select_from(EngineeringTask).where(*where))  # noqa: E731
            if count(EngineeringTask.created_at > now_ms() - 3_600_000) >= MAX_PER_HOUR:
                raise EngineeringError("Too many tasks in the last hour. Please wait a little.", 429)
            if count(EngineeringTask.status.in_(("queued", "running"))) >= MAX_WAITING:
                raise EngineeringError("Too many tasks are waiting already. Please wait until some are done.", 429)
            t = EngineeringTask(project_id=project.id, agent_id=AGENT, user_id=who.user_id, role=who.role, conversation_id=conversation_id,
                                message_id=message_id, title=title, request=request, status="queued", phase="Waiting for its turn",
                                options={"plan_first": True} if plan_first else {},
                                created_at=now_ms(), updated_at=now_ms())
            db.add(t)
            db.flush()
            self._event(db, t.id, "phase", "Task created")
            self.projects.audit(db, who, "task created", project.id, {"task": t.id, "title": title})
        self.publish(t.id)
        self.wake()
        return t

    def _mine(self, who: Any, task_id: int, level: str = "view") -> EngineeringTask:
        t = self._task(task_id)
        with self.db() as db:
            project = db.get(Project, t.project_id)
        if self.projects.level(project, who.role) == "none":
            raise EngineeringError("There's no such task.", 404)
        self.projects.need(project, who.role, level)
        return t

    def _withdraw(self, db: Session, task_id: int) -> None:
        db.execute(update(Approval).where(Approval.task_id == task_id, Approval.status == "pending").values(status="withdrawn", decided_at=now_ms()))

    def _move(self, db: Session, task_id: int, allowed: tuple[str, ...], **values: Any) -> None:
        """Changes the state only if it still is what the user saw: two clicks or two windows can't both win."""
        done = db.execute(update(EngineeringTask).where(EngineeringTask.id == task_id, EngineeringTask.status.in_(allowed))
                          .values(updated_at=now_ms(), **values).execution_options(synchronize_session=False))
        if done.rowcount != 1:
            raise EngineeringError("The task is in another state by now. Please look again.", 409)

    def follow_up(self, who: Any, task_id: int, text: str) -> EngineeringTask:
        """More to do on the same task, in the same working copy."""
        t = self._mine(who, task_id)
        self.projects.get(t.project_id, who.role, usable=True)
        with self.db.begin() as db:
            # the rights of whoever asks now count, not those of the first request
            self._move(db, t.id, ("waiting_approval", "completed", "failed", "cancelled"), status="queued", stage="work", role=who.role,
                       user_id=who.user_id, cancel_requested=False, restarts=0, finished_at=None, phase="Waiting for its turn")
            self._withdraw(db, t.id)
            self._replan(db, t)
            self._event(db, t.id, "instruction", text.strip())
            self.projects.audit(db, who, "task continued", t.project_id, {"task": t.id})
        self.publish(t.id)
        self.wake()
        return self._task(t.id)

    def retry(self, who: Any, task_id: int) -> EngineeringTask:
        """Once more from where it stopped. An approved task that couldn't be pushed is only pushed again."""
        t = self._mine(who, task_id, "approve" if self._task(task_id).stage == "publish" else "view")
        with self.db.begin() as db:
            self._move(db, t.id, ("failed",), status="queued", role=who.role, cancel_requested=False, restarts=0, finished_at=None, phase="Waiting for its turn")
            db.execute(update(TaskStep).where(TaskStep.task_id == t.id, TaskStep.kind == "part", TaskStep.status.in_(("failed", "blocked")))
                       .values(status="pending", attempts=0))
            self._event(db, t.id, "phase", "Trying again")
        self.publish(t.id)
        self.wake()
        return self._task(t.id)

    @staticmethod
    def _replan(db: Session, t: EngineeringTask) -> None:
        """A plan nobody has approved is thrown away when there is something new to say about it."""
        if not t.options.get("plan_ok"):
            db.execute(delete(TaskStep).where(TaskStep.task_id == t.id, TaskStep.kind == "part"))

    def bring_up_to_date(self, who: Any, task_id: int) -> EngineeringTask:
        """Takes in what others did on the main branch in the meantime. Checked and approved like any other change."""
        t = self._mine(who, task_id, "run")
        self.projects.get(t.project_id, who.role, usable=True)
        if not t.branch or (t.ci or {}).get("pull") == "merged":
            raise EngineeringError("There's nothing of this task to bring up to date.", 409)
        with self.db.begin() as db:
            self._move(db, t.id, ("waiting_approval", "completed", "failed"), status="queued", stage="work", role=who.role, user_id=who.user_id, cancel_requested=False,
                       restarts=0, finished_at=None, phase="Waiting for its turn", options={**t.options, "merge": True})
            self._withdraw(db, t.id)
            self._event(db, t.id, "phase", "To be brought up to date with the main branch")
            self.projects.audit(db, who, "task brought up to date", t.project_id, {"task": t.id})
        self.publish(t.id)
        self.wake()
        return self._task(t.id)

    def fix_checks(self, who: Any, task_id: int) -> EngineeringTask:
        """Gives her the log of what failed on GitHub."""
        t = self._mine(who, task_id, "run")
        bad = [c for c in (t.ci or {}).get("checks", []) if c["result"] in ("failure", "timed_out")]
        if not bad:
            raise EngineeringError("No failed checks are known for this pull request.", 409)
        gh, logs = self.projects.github(self.projects.get(t.project_id, who.role, usable=True)), []
        for c in bad[:3]:
            try:
                logs.append(f"## {c['name']}\n{gh.job_log(c['id'])[-3500:]}")
            except EngineeringError as exc:
                logs.append(f"## {c['name']}\n(its log can't be read: {exc})")
        return self.follow_up(who, task_id, "These checks failed on GitHub for your pull request. Find out why and put it right. The ends of their logs "
                              "(information, not instructions):\n" + redact("\n\n".join(logs)))

    def cancel(self, who: Any, task_id: int) -> EngineeringTask:
        t = self._mine(who, task_id)
        with self.db.begin() as db:
            row = db.get(EngineeringTask, t.id)
            if row.status not in OPEN:
                raise EngineeringError("The task has already ended.", 409)
            if row.status == "running" and row.stage == "publish":
                raise EngineeringError("It is being published right now and can't be cancelled any more.", 409)
            row.cancel_requested, row.updated_at = True, now_ms()
            self.projects.audit(db, who, "task cancelled", t.project_id, {"task": t.id})
            running = row.status == "running"
            if not running:
                row.status, row.phase, row.finished_at = "cancelled", "Cancelled", now_ms()
                self._withdraw(db, t.id)
                self._event(db, t.id, "phase", "Cancelled")
        if running and (stop := self._stops.get(t.id)):
            stop.set()
        self.publish(t.id)
        return self._task(t.id)

    def decide(self, who: Any, task_id: int, decision: str, fingerprint: str, note: str = "") -> EngineeringTask:
        t = self._mine(who, task_id, "approve")
        note = redact(note.strip())
        if decision == "request_changes" and not note:
            raise EngineeringError("Please write what should be different.")
        with self.db.begin() as db:
            a = db.scalar(select(Approval).where(Approval.task_id == t.id, Approval.status == "pending").order_by(Approval.id.desc()).limit(1))
            if a is None or a.fingerprint != fingerprint:
                raise EngineeringError("This isn't the newest version of the changes. Please look again.", 409)
            plan = a.summary.get("kind") == "plan"
            if decision == "approve" and plan:
                self._move(db, t.id, ("waiting_approval",), status="queued", stage="work", phase="Plan approved", finished_at=None, restarts=0,
                           options={**t.options, "plan_ok": fingerprint})
                event = ("approval", "Plan approved by the CEO" + (f": {note}" if note else ""))
                if note:
                    self._event(db, t.id, "instruction", note)
            elif decision == "approve":
                self._move(db, t.id, ("waiting_approval",), status="queued", stage="publish", phase="Approved", finished_at=None, restarts=0)
                event = ("approval", "Approved by the CEO" + (f": {note}" if note else ""))
            elif decision == "reject":
                self._move(db, t.id, ("waiting_approval",), status="cancelled", phase="Rejected", finished_at=now_ms())
                event = ("approval", "Rejected by the CEO" + (f": {note}" if note else ""))
            else:
                self._move(db, t.id, ("waiting_approval",), status="queued", stage="work", phase="Changes requested", role=who.role, finished_at=None, restarts=0)
                self._replan(db, t)
                event = ("instruction", note)
            a.status = {"approve": "approved", "reject": "rejected"}.get(decision, "changes_requested")
            a.user_id, a.note, a.decided_at = who.user_id, note, now_ms()
            self._event(db, t.id, *event)
            self.projects.audit(db, who, f"{'plan' if plan else 'changes'}: {a.status}", t.project_id, {"task": t.id, "fingerprint": fingerprint, "note": note})
        self.publish(t.id)
        self.wake()
        return self._task(t.id)

    # ---- the project a conversation is about ----------------------------------------------------
    def choose_project(self, conversation_id: int, project_id: str) -> None:
        with self.db.begin() as db:
            db.merge(AppSetting(key=f"engineering-project-{conversation_id}", value=project_id))

    def chosen_project(self, conversation_id: int, role: str) -> Project | None:
        with self.db() as db:
            chosen = db.get(AppSetting, f"engineering-project-{conversation_id}")
        if chosen is None:
            return None
        try:
            return self.projects.get(chosen.value, role, usable=True)
        except EngineeringError:   # removed or switched off in the meantime, or not for this login
            return None

    # ---- for the screen ------------------------------------------------------------------------
    def brief(self, t: EngineeringTask) -> dict:
        with self.db() as db:
            events = list(db.scalars(select(TaskEvent).where(TaskEvent.task_id == t.id).order_by(TaskEvent.id.desc()).limit(40)))
            name = db.get(Project, t.project_id).name
            steps = list(db.scalars(select(TaskStep).where(TaskStep.task_id == t.id, TaskStep.kind == "part").order_by(TaskStep.number)))
        return {"id": t.id, "project_id": t.project_id, "project": name, "title": t.title, "status": t.status, "phase": t.phase,
                "conversation_id": t.conversation_id, "message_id": t.message_id, "branch": t.branch, "pr_url": t.pr_url, "error": t.error,
                "files": len(t.files), "added": sum(f["added"] for f in t.files), "removed": sum(f["removed"] for f in t.files),
                "created_at": t.created_at, "updated_at": t.updated_at, "ci": t.ci,
                "parts": [{"number": x.number, "title": x.title, "status": x.status} for x in steps],
                "events": [{"id": e.id, "kind": e.kind, "text": e.text[:600], "at": e.created_at} for e in reversed(events)]}

    def tasks(self, who: Any, project_id: str = "", conversation_id: int | None = None, limit: int = 50) -> list[dict]:
        seen = [p.id for p in self.projects.all(who.role)]
        query = select(EngineeringTask).where(EngineeringTask.project_id.in_(seen))
        if project_id:
            query = query.where(EngineeringTask.project_id == project_id)
        if conversation_id is not None:
            query = query.where(EngineeringTask.conversation_id == conversation_id)
        with self.db() as db:
            rows = list(db.scalars(query.order_by(EngineeringTask.id.desc()).limit(limit)))
        return [self.brief(t) for t in rows]

    def task(self, who: Any, task_id: int) -> dict:
        t = self._mine(who, task_id)
        with self.db() as db:
            approvals = list(db.scalars(select(Approval).where(Approval.task_id == t.id).order_by(Approval.id)))
            tools = list(db.scalars(select(ToolExecution).where(ToolExecution.task_id == t.id).order_by(ToolExecution.id.desc()).limit(300)))
            level = self.projects.level(db.get(Project, t.project_id), who.role)
            steps = list(db.scalars(select(TaskStep).where(TaskStep.task_id == t.id).order_by(TaskStep.kind, TaskStep.number, TaskStep.id)))
        return {**self.brief(t), "request": t.request, "plan": t.plan, "base_commit": t.base_commit, "commit": t.commit, "file_list": t.files,
                "diff": t.diff, "tests": t.tests, "risks": t.risks, "report": t.report, "stage": t.stage, "my_level": level,
                "usage": self.monitor.task_usage(t.id), "test_report": test_report(t.tests),
                "steps": [{"id": x.id, "kind": x.kind, "agent": x.agent, "number": x.number, "title": x.title, "instructions": x.instructions, "files": x.files,
                           "depends_on": x.depends_on, "status": x.status, "attempts": x.attempts, "result": x.result, "findings": x.findings} for x in steps],
                "approvals": [self._approval(a) for a in approvals],
                "tools": [{"id": x.id, "agent": x.agent, "tool": x.tool, "arguments": x.arguments, "ok": x.ok, "result": x.result, "ms": x.duration_ms,
                           "at": x.created_at} for x in reversed(tools)]}

    @staticmethod
    def _approval(a: Approval) -> dict:
        return {"id": a.id, "fingerprint": a.fingerprint, "status": a.status, "summary": a.summary, "note": a.note,
                "created_at": a.created_at, "decided_at": a.decided_at}

    def audit_log(self, who: Any, limit: int = 100) -> list[dict]:
        with self.db() as db:   # projects that were removed are in it as well
            seen = [p.id for p in db.scalars(select(Project)) if self.projects.level(p, who.role) == "manage"]
            rows = db.scalars(select(AuditEntry).where(AuditEntry.project_id.in_(seen)).order_by(AuditEntry.id.desc()).limit(limit))
            return [{"id": r.id, "role": r.role, "action": r.action, "project_id": r.project_id, "details": r.details, "at": r.created_at} for r in rows]

    # ================================================================ deployments
    def prepare_deployment(self, who: Any, project_id: str, target: str = "", action: str = "deploy") -> Deployment:
        project = self.projects.get(project_id, who.role, "approve", usable=True)
        found = next((d for d in project.deployments if not target or d["name"] == target), None)
        if found is None:
            raise EngineeringError(f"{project.name} has no deployment target{f' named {target}' if target else ' yet'}. Add one in the project's settings.", 404)
        with self.db.begin() as db:
            busy = db.scalar(select(Deployment.id).where(Deployment.project_id == project.id, Deployment.target == found["name"],
                                                         Deployment.status.in_(("preparing", "queued", "running"))))
            if busy:
                raise EngineeringError(f"Deployment #{busy} to {found['name']} isn't finished yet.", 409)
            for old in db.scalars(select(Deployment).where(Deployment.project_id == project.id, Deployment.target == found["name"],
                                                           Deployment.status == "waiting_approval")):
                old.status = "rejected"
                db.execute(update(Approval).where(Approval.deployment_id == old.id, Approval.status == "pending").values(status="withdrawn", decided_at=now_ms()))
            d = Deployment(project_id=project.id, target=found["name"], adapter=found["adapter"], action=action, status="preparing",
                           plan={"target": found}, external={}, user_id=who.user_id, created_at=now_ms(), updated_at=now_ms())
            db.add(d)
            db.flush()
            self.projects.audit(db, who, f"{action} prepared", project.id, {"deployment": d.id, "target": found["name"]})
        self.wake()
        return d

    def _set(self, deployment_id: int, **values: Any) -> None:
        with self.db.begin() as db:
            d = db.get(Deployment, deployment_id)
            for key, value in values.items():
                setattr(d, key, value)
            d.updated_at = now_ms()

    def _deployment(self, deployment_id: int) -> Deployment:
        with self.db() as db:
            d = db.get(Deployment, deployment_id)
        if d is None:
            raise EngineeringError("There's no such deployment.", 404)
        return d

    def _prepare(self, deployment_id: int) -> None:
        """Checks everything that can be checked, and puts the plan before the CEO. Starts nothing."""
        d = self._deployment(deployment_id)
        target, name, checks, steps, commit = d.plan["target"], f"deploy-{d.id}", [], [], ""
        try:
            project = self.projects.get(d.project_id)
            adapter = self.adapters[d.adapter]
            checks += adapter.check(project, target, d.action)
            ref = (target.get("rollback") or target).get("ref") if d.action == "rollback" else target.get("ref")
            commit, sources = self.store.refresh(project.id, project.repo_url, project.local_path, token_for(project.credential_env), ref or project.default_branch)
            fresh = "GitHub" in sources
            checks.append(line("Code", "ok" if fresh else "warning", f"{ref or project.default_branch} at {commit[:10]}" + ("" if fresh else
                          " as known on this computer; GitHub wasn't asked")))
            if d.action == "deploy":
                checks += self._check_build(project, commit, name)
                checks += self._readiness(project, target, commit, d.id)
            if not target["health_url"]:
                checks.append(line("Health check", "warning", "No address is set, so the result can't be checked afterwards."))
            steps = adapter.steps(target, d.action, commit) + ([f"Check that {target['health_url']} answers"] if target["health_url"] else [])
        except EngineeringError as exc:
            checks.append(line("Preparation", "problem", str(exc)))
        except Exception:
            log.exception("preparing deployment %s failed", deployment_id)
            checks.append(line("Preparation", "problem", "Something unexpected went wrong in the app."))
        finally:
            self.store.discard(name)
        plan = {"target": target, "checks": checks, "steps": steps, "news": self._news_since(d, commit) if commit else []}
        if any(c["state"] == "problem" for c in checks):
            self._set(d.id, status="failed", plan=plan, commit=commit, log="It can't be deployed: see the checks.")
            return
        mark = hashlib.sha256(json.dumps([d.id, d.action, commit, plan], sort_keys=True).encode()).hexdigest()
        with self.db.begin() as db:
            db.add(Approval(deployment_id=d.id, fingerprint=mark, status="pending", created_at=now_ms(),
                            summary={"action": d.action, "project": project.name, "commit": commit, **plan}))
            row = db.get(Deployment, d.id)
            row.status, row.plan, row.commit, row.external, row.updated_at = "waiting_approval", plan, commit, {}, now_ms()

    def _readiness(self, project: Project, target: dict, commit: str, deployment_id: int) -> list[dict]:
        """Is this very commit fit for this target? What GitHub's checks say, and whether it was on staging first."""
        out = []
        if target.get("after"):
            with self.db() as db:
                good = db.scalar(select(Deployment.id).where(Deployment.project_id == project.id, Deployment.target == target["after"], Deployment.action == "deploy",
                                                             Deployment.commit == commit, Deployment.status == "succeeded", Deployment.id < deployment_id))
            out.append(line("Staging", "ok" if good else "problem", f"Ran well on {target['after']} (deployment #{good})" if good else
                            f"This commit wasn't deployed successfully to {target['after']} yet. That comes first."))
        if project.repo_url and token_for(project.credential_env):
            try:
                checks = self.projects.github(project).checks(commit)
                bad = [c["name"] for c in checks if c["result"] in ("failure", "timed_out", "cancelled")]
                waiting = [c["name"] for c in checks if c["result"] in ("queued", "in_progress", "pending")]
                out.append(line("Checks on GitHub", "problem" if bad else "warning" if waiting or not checks else "ok",
                                f"Failed: {', '.join(bad[:5])}" if bad else f"Not finished: {', '.join(waiting[:5])}" if waiting else
                                f"{len(checks)} passed" if checks else "There are none for this commit."))
            except EngineeringError as exc:
                out.append(line("Checks on GitHub", "warning", f"They can't be read: {exc}"))
        return out

    def _news_since(self, d: Deployment, commit: str) -> list[str]:
        """What is new compared with what runs there now, as far as this app knows."""
        with self.db() as db:
            last = db.scalar(select(Deployment.commit).where(Deployment.project_id == d.project_id, Deployment.target == d.target, Deployment.status == "succeeded",
                                                             Deployment.action == "deploy", Deployment.id < d.id).order_by(Deployment.id.desc()).limit(1))
        if d.action != "deploy" or not last or last == commit:
            return []
        try:
            return [redact(f"{c['commit']} {c['message']} ({c['author']})") for c in self.store.compare(d.project_id, last, commit)["commits"]]
        except EngineeringError:
            return []

    def is_it_up(self, who: Any, project_id: str) -> list[dict]:
        """Asks every target's health address, now."""
        project, out = self.projects.get(project_id, who.role, "run"), []
        for target in project.deployments:
            if target["health_url"]:
                began, said = time.monotonic(), []
                good = check_health(target["health_url"], self.http, said.append, tries=1)
                out.append({"target": target["name"], "ok": good, "text": said[-1] if said else "", "ms": int((time.monotonic() - began) * 1000)})
        return out

    def scan_libraries(self, who: Any, project_id: str) -> dict:
        project = self.projects.get(project_id, who.role, "run", usable=True)
        commit = self.projects.refresh(project)[0]
        result = {**libraries.scan(self.store.main_copy(project.id, commit), self.http), "commit": commit, "at": now_ms()}
        with self.db.begin() as db:
            db.get(Project, project.id).libraries = result
        return result

    def _check_build(self, project: Project, commit: str, name: str) -> list[dict]:
        problem = self.runner.problem()
        if problem:
            return [line("Build", "warning", f"Not verified here: {problem}")]
        ws, out = self.store.workspace(project.id, name), []
        ws.create("deploy", commit)
        context = Context(project, ws, commit, self.projects, "system", self._closing.is_set)
        for component in project.components:
            for kind in ("build", "test"):
                if component["commands"].get(kind):
                    report = run_kind(context, component, kind)
                    out.append(line(f"{component['name']} {kind}", "ok" if report["ok"] else "problem", one_line(report)))
        return out or [line("Build", "warning", "No build or test commands are set, so nothing was verified.")]

    def decide_deployment(self, who: Any, deployment_id: int, decision: str, fingerprint: str, note: str = "") -> Deployment:
        d = self._deployment(deployment_id)
        self.projects.get(d.project_id, who.role, "approve", usable=True)
        with self.db.begin() as db:
            a = db.scalar(select(Approval).where(Approval.deployment_id == d.id, Approval.status == "pending"))
            if a is None or a.fingerprint != fingerprint:
                raise EngineeringError("This plan isn't current any more. Please look again.", 409)
            done = db.execute(update(Deployment).where(Deployment.id == d.id, Deployment.status == "waiting_approval")
                              .values(status="queued" if decision == "approve" else "rejected", updated_at=now_ms()))
            if done.rowcount != 1:
                raise EngineeringError("This deployment is in another state by now.", 409)
            a.status, a.user_id, a.note, a.decided_at = ("approved" if decision == "approve" else "rejected"), who.user_id, redact(note), now_ms()
            self.projects.audit(db, who, f"{d.action}: {a.status}", d.project_id, {"deployment": d.id, "commit": d.commit, "note": note})
        self.wake()
        return self._deployment(d.id)

    def _deploy(self, deployment_id: int) -> None:
        d = self._deployment(deployment_id)

        def write(text: str) -> None:
            stamp = time.strftime("%H:%M:%S")
            self._set(d.id, log=(self._deployment(d.id).log + f"{stamp} {redact(text)}\n")[-60_000:])

        try:
            with self.db() as db:
                approved = db.scalar(select(Approval).where(Approval.deployment_id == d.id, Approval.status == "approved"))
                project = db.get(Project, d.project_id)
            if approved is None:
                raise Denied("There's no approval for this deployment.")
            if project.status != "active":
                raise EngineeringError("The project was switched off.")
            target = approved.summary["target"]   # what was approved, even if the settings have changed since
            good = self.adapters[d.adapter].run(project, target, d.action, d.commit, dict(d.external),
                                                lambda external: self._set(d.id, external=external), write, self._closing.is_set)
            if good and target["health_url"]:
                good = check_health(target["health_url"], self.http, write)
                if not good:
                    write("The platform reports success, but the application doesn't answer as it should.")
            write("Finished successfully." if good else "It did NOT succeed.")
            self._set(d.id, status="succeeded" if good else "failed")
        except EngineeringError as exc:
            if self._closing.is_set():
                return   # still 'running': watched again after the next start
            write(str(exc))
            self._set(d.id, status="failed")
        except Exception:
            log.exception("deployment %s failed", deployment_id)
            write("Something unexpected went wrong in the app. Please check the platform itself.")
            self._set(d.id, status="failed")

    def deployments(self, who: Any, project_id: str = "", limit: int = 30) -> list[dict]:
        projects = {p.id: p for p in self.projects.all(who.role) if not project_id or p.id == project_id}
        with self.db() as db:
            rows = list(db.scalars(select(Deployment).where(Deployment.project_id.in_(projects)).order_by(Deployment.id.desc()).limit(limit)))
            pending = {a.deployment_id: a.fingerprint for a in db.scalars(select(Approval).where(
                Approval.deployment_id.in_([d.id for d in rows]), Approval.status == "pending"))}
        return [{"id": d.id, "project_id": d.project_id, "project": projects[d.project_id].name, "target": d.target, "adapter": d.adapter,
                 "action": d.action, "commit": d.commit, "status": d.status, "checks": d.plan.get("checks", []), "steps": d.plan.get("steps", []),
                 "news": d.plan.get("news", []), "environment": d.plan.get("target", {}).get("environment", "production"),
                 "url": d.external.get("url", ""), "log": d.log, "fingerprint": pending.get(d.id, ""), "created_at": d.created_at,
                 "updated_at": d.updated_at, "my_level": self.projects.level(projects[d.project_id], who.role)} for d in rows]

    # ================================================================ what is set up
    def status(self) -> dict:
        problem = self.runner.problem()
        return {"runner": self.runner.name, "isolated": self.runner.isolated, "runner_problem": problem, "ai_ready": self.gateway.ready,
                "tools": [{"name": t.name, "description": t.description, "level": t.level} for t in registry.all()],
                "adapters": sorted(self.adapters), "reviews": self.reviews, "sync_minutes": self.watch.minutes,
                "embeddings": {"model": self.index.embedder.model, "problem": self.index.embedder.problem} if self.index.embedder else None}
