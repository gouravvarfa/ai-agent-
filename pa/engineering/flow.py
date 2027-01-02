"""The way of one task through the house, from the request to the CEO's decision.

    look and plan -> (the CEO approves the plan, for large work or when asked for) -> write, in parts if it is large
    -> the project's own checks -> colleagues -> answers to their findings -> checks again -> the CEO approves the change

A plain sequence with its state in the database. A framework for such workflows (LangGraph) was looked at: everything it
would bring, saved state, going on after a restart, waiting for a person, is here already and is tied to the approvals.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select

from . import libraries, team
from .agent import Agent, Outcome
from .errors import EngineeringError, Stopped
from .github import token_for
from .index import TEST_FILE
from .monitor import ROLE
from .projects import LEVELS, now_ms
from .redact import redact, redact_data
from .reports import one_line
from .risks import find_risks
from .toolkit import Executor
from .tools import MANIFEST, Context, registry, validate
from ..llm.types import AllFailed
from ..models import Approval, EngineeringTask, TaskEvent, TaskStep, ToolExecution

if TYPE_CHECKING:
    from .service import Engineering

log = logging.getLogger(__name__)
ATTEMPTS = 2                                             # how often one part is tried
TEAM_ONLY = {"submit_findings", "answer_finding"}


def plan_mark(plan: dict, parts: list[dict]) -> str:
    return hashlib.sha256(json.dumps([plan, parts], sort_keys=True).encode()).hexdigest()


class Flow:
    def __init__(self, service: Engineering, t: EngineeringTask):
        self.s, self.t, self.id = service, t, t.id
        stop = service._stops[t.id]
        self.cancelled = lambda: stop.is_set() or service._closing.is_set()
        self.not_run = ""
        self.now: set[int] = set()     # the colleagues' steps of this round; earlier rounds stay in the history

    def phase(self, text: str) -> None:
        self.s._phase(self.id, text)

    def reload(self) -> EngineeringTask:
        self.t = self.s._task(self.id)
        return self.t

    # ================================================================ the whole way
    def run(self) -> None:
        self.prepare()
        conflicts = self.take_in_main() if self.t.options.get("merge") else None
        if self.t.stage == "team":   # interrupted while the colleagues were at it: the work itself is there
            outcome = Outcome(self.t.report, True, validate(self.c))
            self.settle(outcome)
        elif conflicts == [] and self.t.report and self.c.ws.changes(self.c.base):   # put together without any conflict: only to be checked again
            outcome = Outcome(self.t.report, True, validate(self.c))
            self.settle(outcome)
        else:
            outcome = self.write(conflicts)
        if outcome.halted:
            return self.ask_about_the_plan()
        if not outcome.changed:
            report = redact(outcome.report)
            self.s._update(self.id, ("phase", "Done"), status="completed", phase="Done", report=report, files=[], diff="", risks=[], finished_at=now_ms())
            self.s._say(self.t, report)
            return None
        self.s._update(self.id, stage="team", report=redact(outcome.report))
        self.colleagues(outcome)
        self.show(outcome)

    def prepare(self) -> None:
        t, s = self.t, self.s
        self.project = s.projects.get(t.project_id, t.role, usable=True)
        self.phase(f"Project identified: {self.project.name}")
        self.newest, sources = s.projects.refresh(self.project)
        self.phase(f"Repository access verified ({', '.join(x for x in sources if not x.startswith('('))})")
        ws = s.store.workspace(self.project.id, t.id)
        if not ws.exists:
            slug = re.sub(r"[^a-z0-9]+", "-", t.title.lower()).strip("-")[:40].strip("-") or "task"
            branch, base = t.branch or f"agent/{t.id}-{slug}", t.base_commit or self.newest
            ws.create(branch, t.commit or base)
            s._update(t.id, branch=branch, base_commit=base)
            t = self.reload()
            with s.db.begin() as db:   # finished parts are gone with the old copy, unless they were committed
                if not t.commit:
                    for step in db.scalars(select(TaskStep).where(TaskStep.task_id == t.id, TaskStep.kind == "part", TaskStep.status != "pending")):
                        step.status, step.attempts, step.result = "pending", 0, ""
            if t.stage == "team" and not t.commit:
                s._update(t.id, stage="work")
                t = self.reload()
        mine = LEVELS.index(s.projects.level(self.project, t.role)) >= LEVELS.index("run")
        self.rights = {"view", "run"} if mine else {"view"}
        self.c = Context(
            self.project, ws, t.base_commit, s.projects, t.role, self.cancelled, plan=t.plan, task_id=t.id,
            save_plan=lambda plan: s._update(t.id, ("plan", plan["summary"] + "".join(f"\n{i}. {x}" for i, x in enumerate(plan["steps"], 1))), plan=plan),
            save_tests=lambda tests: s._update(t.id, tests=list(tests)),
            look=lambda: s.index.view(self.project.id, ws), ask_plan=bool(t.options.get("plan_first") and not t.options.get("plan_ok")))
        s.projects.refresh_overview(self.project.id, self.c.view, t.base_commit)

    # ================================================================ people in the flow
    def agent(self, context: Context, role: str = "engineer", names: set[str] | None = None, **more: Any) -> Agent:
        def record(tool: str, args: dict, ok: bool, result: str, ms: int) -> None:
            kept = {k: v if len(str(v)) <= 3000 else str(v)[:3000] + "… (cut)" for k, v in args.items()}
            with self.s.db.begin() as db:
                db.add(ToolExecution(task_id=self.id, agent=role, tool=tool, arguments=kept, ok=ok, result=result[:6000], duration_ms=ms, created_at=now_ms()))

        names = names if names is not None else {t.name for t in registry.all()} - TEAM_ONLY - (set() if context.may_split else {"split_task"})
        executor = Executor(registry, context, self.rights, record, self.phase, self.cancelled, names=names)
        routes = getattr(self.s.gateway, "agent_routes", {})
        return Agent(self.s.gateway, context, executor, self.phase, self.cancelled, self.s.pauses,
                     route=role if role in routes else "developer", **more)

    # ================================================================ writing
    def write(self, conflicts: list[str] | None) -> Outcome:
        parts = self.steps("part")
        if any(p.status != "done" for p in parts):
            self.parts()
            extra = ("All parts of your plan are done; what each did stands below. Look at the whole change once (generate_diff), put right what doesn't fit "
                     "together, and write the report about the whole task.\n" + "\n".join(f"- Part {p.number}, {p.title}: {p.result[:600]}" for p in self.steps("part")))
        else:
            self.c.may_split = not parts and "run" in self.rights
            extra = ""
        if conflicts:
            extra += ("\nThe main branch was taken into your work. In these files both sides changed the same place, and Git's marks (<<<<<<<, =======, >>>>>>>) "
                      "are in them now. Put both changes together sensibly and remove the marks: " + ", ".join(conflicts))
        self.phase("Understanding the request")
        return self.engineer(extra)

    def engineer(self, extra: str = "", **more: Any) -> Outcome:
        agent = self.agent(self.c, **more)
        outcome = agent.work(self.job(extra))
        self.not_run = outcome.not_run or self.not_run
        self.c.may_split = self.c.ask_plan = False   # later rounds only put right what is there
        return outcome

    def settle(self, outcome: Outcome) -> None:
        """The project's own checks on what is there now; only if they find something does she have to work again."""
        agent = self.agent(self.c)
        note = agent.not_done()
        self.not_run = agent.not_run or self.not_run
        if note:
            outcome.report = self.engineer(note).report
        outcome.validation = validate(self.c)

    def parts(self) -> None:
        """One after the other, in an order that respects what depends on what. They share one copy of the code, so writing them
        at the same time would only look faster; colleagues who just read do work at the same time."""
        while True:
            every = {p.number: p for p in self.steps("part")}
            ready = [p for p in every.values() if p.status in ("pending", "running") and all(every[n].status == "done" for n in p.depends_on if n in every)]
            if not ready:
                break
            self.part(min(ready, key=lambda p: (-p.priority, p.number)), every)
        bad = [p for p in every.values() if p.status != "done"]
        if bad:
            self.reload()
            for p in bad:
                if p.status == "pending":
                    self.set_step(p.id, status="blocked", result="It depends on a part that failed.")
            failed = next((p for p in bad if p.status == "failed"), bad[0])
            raise EngineeringError(f"Part {failed.number} ({failed.title}) didn't succeed: {failed.result[:400]} "
                                   f"{sum(p.status == 'done' for p in every.values())} of {len(every)} parts are done and kept. 'Try again' goes on from there.")

    def part(self, p: TaskStep, every: dict[int, TaskStep]) -> None:
        self.phase(f"Part {p.number} of {len(every)}: {p.title}"[:200])
        before = p.checkpoint if p.status == "running" and p.checkpoint else self.c.ws.stage()
        self.set_step(p.id, status="running", attempts=p.attempts + 1, checkpoint=before, started_at=p.started_at or now_ms())
        done = "\n".join(f"- Part {x.number}, {x.title}: {x.result[:500]}" for x in every.values() if x.status == "done")
        extra = (f"This is large work, divided into {len(every)} parts. You do ONLY part {p.number} now: {p.title}\n{p.instructions}\nFiles: {', '.join(p.files) or 'not named'}\n"
                 + (f"Done already by you:\n{done}\n" if done else "") + "Other parts come later; don't do them now. Run the tests that fit your part. "
                 "End with two or three sentences: what this part changed, and what later parts need to know."
                 + (f"\nYour first try failed and was taken back: {p.result[:600]}" if p.attempts and p.result else ""))
        try:
            outcome = self.agent(self.c, check=self.errors).work(self.job(extra, history=p.status == "running"))
            self.set_step(p.id, status="done", result=redact(outcome.report)[:3000], finished_at=now_ms())
        except (Stopped, AllFailed):   # not the part's fault: it stays where it is and goes on from there later
            self.set_step(p.id, attempts=p.attempts)
            raise
        except EngineeringError as exc:
            self.c.ws.restore(before)
            self.c.seen.clear()
            self.c.edits += 1
            last = p.attempts + 1 >= ATTEMPTS
            self.set_step(p.id, status="failed" if last else "pending", result=redact(str(exc))[:1000], finished_at=now_ms() if last else None)
            self.s._update(self.id, ("problem", f"Part {p.number} {'failed' if last else 'is tried once more'}: {exc}"))

    def errors(self) -> str:
        found = validate(self.c)["errors"]
        return "Your changes still have errors. Fix them, then report again:\n" + "\n".join(found) if found else ""

    # ================================================================ colleagues
    def colleagues(self, outcome: Outcome) -> None:
        c, files = self.c, self.c.ws.changes(self.c.base)
        can_run = not self.s.runner.problem()
        wanted = team.needed(c, files, self.s.reviews, can_run)
        if not wanted:
            return
        again = [x for x in self.steps("review") if x.status == "done" and x.checkpoint == c.ws.stage() and not any(f["status"] == "fixed" for f in x.findings)]
        done = {x.agent for x in again}   # after a restart
        self.now |= {x.id for x in again}
        edits, gone = c.edits, ""
        for role in (r for r in ("tester", "docs") if r in wanted):
            if gone:
                self.missing(role, gone)
                continue
            c.only = team.TEAM[role].only
            try:
                gone = self.colleague(role, wanted[role], c)[1]
            finally:
                c.only = None
        tree = c.ws.stage()
        readers = [r for r in ("reviewer", "security") if r in wanted and r not in done]
        for role in readers if gone else ():
            self.missing(role, gone)
        if readers and not gone:
            self.phase(" and ".join(team.TEAM[r].label for r in readers) + (": looking at the change" if len(readers) > 1 else " looks at the change"))
            with ThreadPoolExecutor(len(readers)) as pool:
                jobs = [pool.submit(contextvars.copy_context().run, self.colleague, r, wanted[r], self.reader(), tree) for r in readers]
                for j in jobs:
                    j.result()
        found = [f for x in self.reviews() for f in x.findings]
        serious = [f for f in found if f["severity"] in ("high", "medium") and f["status"] == "open"]
        if serious:
            self.answer(serious, outcome)
        elif c.edits != edits:
            self.settle(outcome)
        outcome.validation = validate(c)

    def reader(self) -> Context:
        return replace(self.c, seen={}, findings=[], answers={}, only=None, halt="", report="", tests=list(self.c.tests), save_tests=lambda tests: None)

    def reviews(self) -> list[TaskStep]:
        return [x for x in self.steps("review") if x.id in self.now]

    def missing(self, role: str, why: str) -> None:
        now = now_ms()
        with self.s.db.begin() as db:
            step = TaskStep(task_id=self.id, kind="review", agent=role, title=team.TEAM[role].label, status="failed", result=why, started_at=now, finished_at=now)
            db.add(step)
            db.flush()
            self.now.add(step.id)

    def colleague(self, role: str, why: str, context: Context, tree: str = "", extra: str = "") -> tuple[list[dict], str]:
        """(what she found, why nobody can be asked any more). Her failing doesn't end the task, but the CEO gets to see it."""
        who, looks_only = team.TEAM[role], team.TEAM[role].only is None
        if not looks_only:
            self.phase(f"{who.label}: {why}"[:200])
        token = ROLE.set(role)
        with self.s.db.begin() as db:
            step = TaskStep(task_id=self.id, kind="review", agent=role, title=who.label, instructions=why, status="running", attempts=1, checkpoint=tree, started_at=now_ms())
            db.add(step)
            db.flush()
            step_id = step.id
            self.now.add(step_id)
        check = (lambda: "End your work with submit_findings (an empty list if there is nothing).") if looks_only else self.errors
        try:
            files = context.ws.changes(context.base)
            text = team.job(context, self.request(), files, [one_line(x) for x in context.tests[-4:]]) + (f"\n\n{extra}" if extra else "")
            outcome = self.agent(context, role, set(who.tools), system=who.system, rounds=who.rounds, check=check).work(text)
            if looks_only and outcome.halted != "findings":
                raise EngineeringError("No result was handed in.")
            with self.s.db() as db:
                number = sum(len(x.findings) for x in db.scalars(select(TaskStep).where(TaskStep.task_id == self.id)))
            findings = [{**redact_data(f), "id": f"{'S' if role == 'security' else 'F'}{number + i}", "by": role, "status": "open", "answer": ""}
                        for i, f in enumerate(context.findings, 1)] if looks_only else []
            self.set_step(step_id, status="done", result=redact(context.report if looks_only else outcome.report)[:3000], findings=findings,
                          checkpoint=tree or context.ws.stage(), finished_at=now_ms())
            return findings, ""
        except Stopped:
            self.set_step(step_id, status="failed", result="Interrupted.", finished_at=now_ms())
            raise
        except (EngineeringError, AllFailed) as exc:
            self.set_step(step_id, status="failed", result=redact(str(exc))[:1000], checkpoint=tree or context.ws.stage(), finished_at=now_ms())
            return [], redact(str(exc)) if isinstance(exc, AllFailed) else ""
        finally:
            ROLE.reset(token)

    def answer(self, serious: list[dict], outcome: Outcome) -> None:
        c = self.c
        c.findings, c.answers, before = serious, {}, c.edits
        listed = "\n".join(f"{f['id']} ({f['severity']}, {team.TEAM[f['by']].label}) {f['file']}{':' + str(f['line']) if f.get('line') else ''}: {f['problem']}"
                           + (f" Suggestion: {f['suggestion']}" if f.get("suggestion") else "") for f in serious)
        names = {t.name for t in registry.all()} - {"submit_findings", "split_task"}
        self.phase("Answering the colleagues' findings")
        agent: Agent | None = None

        def check() -> str:
            left = [f["id"] for f in serious if f["id"] not in c.answers]
            return f"These findings have no answer yet (answer_finding): {', '.join(left)}" if left else agent.not_done()

        agent = self.agent(c, names=names, check=check)
        try:
            done = agent.work(self.job(f"{team.ANSWER}\n\n{listed}"))
            outcome.report, self.not_run = done.report, agent.not_run or self.not_run
        except (EngineeringError, AllFailed) as exc:
            if isinstance(exc, Stopped):
                raise
            self.s._update(self.id, ("problem", f"The findings couldn't all be answered: {exc}"))
            self.settle(outcome)
        for f in serious:
            a = c.answers.get(f["id"])
            # "fixed" is believed only if something really changed after the finding
            f["status"] = "open" if a is None or (a["answer"] == "fixed" and c.edits == before) else a["answer"]
            f["answer"] = redact(a["reason"]) if a else ""
        self.save_findings(serious)
        for role in ("reviewer", "security"):   # what was serious is looked at once more by whoever found it
            again = [f for f in serious if f["by"] == role and f["severity"] == "high" and f["status"] == "fixed"]
            if again:
                listed = "\n".join(f"- {f['file']}: {f['problem']}" for f in again)
                left, gone = self.colleague(role, "checks whether the serious findings are put right", self.reader(), c.ws.stage(),
                                            f"You found these problems before, and they are said to be put right now. Check only that. Hand in only those that are still there:\n{listed}")
                last = self.steps("review")[-1]
                for f in again:
                    f["status"] = "open" if any(x["file"] == f["file"] for x in left) else "fixed" if last.status != "done" else "confirmed"
                self.set_step(last.id, findings=[x for x in left if x["file"] not in {f["file"] for f in again}])
                self.save_findings(again)

    def save_findings(self, changed: list[dict]) -> None:
        by_id = {f["id"]: f for f in changed}
        for x in self.steps("review"):
            if any(f["id"] in by_id for f in x.findings):
                self.set_step(x.id, findings=[by_id.get(f["id"], f) for f in x.findings])

    # ================================================================ questions to the CEO
    def ask_about_the_plan(self) -> None:
        c, plan, parts = self.c, self.c.plan, self.c.parts
        mark = plan_mark(plan, parts)
        with self.s.db.begin() as db:
            db.execute(delete(TaskStep).where(TaskStep.task_id == self.id, TaskStep.kind == "part"))
            for p in parts:
                db.add(TaskStep(task_id=self.id, kind="part", agent="engineer", **redact_data(p)))
            db.add(Approval(task_id=self.id, fingerprint=mark, status="pending", created_at=now_ms(), summary=redact_data({
                "kind": "plan", "task": self.t.title, "project": self.project.name, "plan": plan, "parts": parts,
                "next": "Isha starts to write, in her own copy. You see and approve the result again before anything is committed."})))
        self.s._update(self.id, ("approval", "Waiting for your approval of the plan"), status="waiting_approval", phase="Waiting for your approval of the plan",
                       files=[], diff="", risks=[])
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(plan["steps"], 1))
        risks = "\n".join(f"- Risk: {r}" for r in plan.get("risks", []))
        self.s._say(self.t, f"**My plan for task #{self.id} is waiting for your approval.**\n{plan['summary']}\n\n{steps}\n{risks}\n\nFiles: {', '.join(plan['files'][:20])}")

    def show(self, outcome: Outcome) -> None:
        """Everything the CEO needs to decide, gathered by the app itself."""
        s, c, project = self.s, self.c, self.project
        self.phase("Generating the diff")
        tree = c.ws.stage()
        report = redact(outcome.report)
        risks = find_risks(c, outcome.validation, self.not_run, moved=self.newest != c.base)
        add = lambda level, text: risks.append({"level": level, "text": redact(text)[:600]})  # noqa: E731
        if self.newest != c.base:
            for f in c.ws.conflicts(self.newest):
                add("high", f"{f} was changed by others at the same place: use 'Bring up to date' before approving")
        open_findings = []
        for x in self.reviews():
            if x.status == "failed":
                add("medium", f"{x.title} didn't take place: {x.result}")
            open_findings += [f for f in x.findings if f["status"] == "open" and f["severity"] != "low"]
        for f in {(f["file"], f["problem"]): f for f in open_findings}.values():
            add(f["severity"], f"{team.TEAM[f['by']].label}, not put right: {f['file']}: {f['problem']}")
        if any(MANIFEST.search(f["path"]) or f["path"].endswith(("lock", "lock.json")) for f in outcome.validation["files"]):
            self.phase("Checking the libraries for known weaknesses")
            for level, text in libraries.new_problems(c.ws, c.base, s.http):
                add(level, text)
        t = self.reload()
        files, diff = outcome.validation["files"], redact(c.ws.diff(c.base))
        next_step = f"Commit to the branch {t.branch}" + (
            f", push it to GitHub and open a pull request into {project.default_branch}" if project.repo_url and token_for(project.credential_env)
            else f" on this computer (not pushed: {project.credential_env} isn't set)") + ". Nothing is merged or deployed."
        with s.db.begin() as db:
            db.add(Approval(task_id=t.id, fingerprint=tree, status="pending", created_at=now_ms(), summary={
                "kind": "changes", "task": t.title, "project": project.name, "branch": t.branch, "files": files, "plan": t.plan, "report": report,
                "tests": [one_line(x) for x in t.tests], "risks": risks, "next": next_step}))
        s._update(t.id, ("approval", "Waiting for your approval"), status="waiting_approval", phase="Waiting for your approval",
                  report=report, files=files, diff=diff, risks=risks)
        facts = [f"**Task #{t.id} is waiting for your approval** ({len(files)} file{'s' if len(files) != 1 else ''}, "
                 f"+{sum(f['added'] for f in files)} -{sum(f['removed'] for f in files)})"]
        facts += [f"- {one_line(x)}" for x in t.tests if x["edits"] == c.edits] or ["- No tests were run on the final version."]
        colleagues = [x for x in self.reviews() if x.status == "done"]
        if colleagues:
            facts.append("- Looked at by: " + ", ".join(dict.fromkeys(x.title for x in colleagues)))
        facts += [f"- Risk: {r['text']}" for r in risks if r["level"] == "high"]
        s._say(t, report + "\n\n" + "\n".join(facts))

    # ================================================================ other people's changes
    def take_in_main(self) -> list[str]:
        self.phase(f"Taking in the newest {self.project.default_branch}")
        c, conflicts = self.c, []
        if self.newest != c.base:
            conflicts = c.ws.take_in(self.newest, c.base)
            c.base = self.newest
            c.edits += 1
        self.s._update(self.id, base_commit=c.base, options={k: v for k, v in self.t.options.items() if k != "merge"})
        self.reload()
        return conflicts

    # ================================================================ what an AI gets to read at the start
    def request(self) -> str:
        with self.s.db() as db:
            said = list(db.scalars(select(TaskEvent.text).where(TaskEvent.task_id == self.id, TaskEvent.kind == "instruction").order_by(TaskEvent.id)))
        return self.t.request + "".join(f"\nLater: {x}" for x in said)

    def job(self, extra: str = "", history: bool = True) -> str:
        s, t, project = self.s, self.reload(), self.project
        with s.db() as db:
            said = list(db.scalars(select(TaskEvent.text).where(TaskEvent.task_id == t.id, TaskEvent.kind == "instruction").order_by(TaskEvent.id)))
            done = list(db.scalars(select(ToolExecution).where(ToolExecution.task_id == t.id, ToolExecution.agent == "engineer").order_by(ToolExecution.id.desc()).limit(40)))
        parts = [f"Project: {project.name} ({project.id}). {project.description}\nComponents: " + "; ".join(
            f"{k['name']} in {k['dir']} ({k['language']})" for k in project.components)]
        known = s.projects.context(project.id, t.request)
        if known:
            parts.append(f"What is known about it (may be out of date):\n{known}")
        parts.append(f"The task, from the CEO:\n{t.request}")
        if said:
            parts.append("Later instructions from the CEO, newest last. The last one is what to do now:\n" + "\n".join(f"- {x}" for x in said))
        places = [h for h in self.c.view.search(" ".join([t.title, *said[-1:], t.request])[:1500], 8) if not TEST_FILE.search(h.path)]
        if places:
            parts.append("Places that may matter (found by searching, not checked):\n" + "\n".join(f"- {h.path}:{h.first}-{h.last} {h.name}".rstrip() for h in places))
        if t.plan and t.options.get("plan_ok"):
            parts.append(f"Your plan, approved by the CEO:\n{t.plan['summary']}\n" + "\n".join(f"- {x}" for x in t.plan["steps"]))
        if done and history:
            parts.append("Your tool calls on this task so far, oldest first:\n" + "\n".join(
                f"- {x.tool}({json.dumps(x.arguments, ensure_ascii=False)[:160]}) {'ok' if x.ok else 'failed'}: {x.result[:160]!r}" for x in reversed(done)))
        if t.report:
            parts.append(f"Your last report:\n{t.report[:3000]}")
        changes = self.c.ws.changes(self.c.base)
        if changes:
            parts.append("Files you have changed so far: " + ", ".join(f["path"] for f in changes))
        if "run" not in self.rights:
            parts.append("This login may only look at this project: answer, but change nothing.")
        if extra:
            parts.append(f"What to do now:\n{extra}")
        return "\n\n".join(parts)

    # ================================================================ steps in the database
    def steps(self, kind: str) -> list[TaskStep]:
        with self.s.db() as db:
            return list(db.scalars(select(TaskStep).where(TaskStep.task_id == self.id, TaskStep.kind == kind).order_by(TaskStep.number, TaskStep.id)))

    def set_step(self, step_id: int, **values: Any) -> None:
        with self.s.db.begin() as db:
            x = db.get(TaskStep, step_id)
            for key, value in values.items():
                setattr(x, key, value)
        self.s.publish(self.id)
