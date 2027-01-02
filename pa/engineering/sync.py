"""Keeps an eye on the repositories: what other people did, and what became of her pull requests.

Only looks. A change by others is never pulled into her work by itself: the CEO sees it and can press "Bring up to date".
"""
from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from .errors import EngineeringError
from .github import token_for
from .projects import now_ms
from .redact import redact, redact_data
from ..models import EngineeringTask, Project

if TYPE_CHECKING:
    from .service import Engineering

log = logging.getLogger(__name__)
KEEP = 15                       # changes by others that are kept for the screen
PULL_DAYS = 30                  # a pull request nobody touches for so long is no longer asked about
BAD = ("failure", "timed_out", "cancelled", "action_required", "startup_failure")


class Watch:
    def __init__(self, service: Engineering, minutes: float):
        self.s, self.minutes = service, minutes
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.minutes > 0 and self._thread is None and not self._stop.is_set():
            self._thread = threading.Thread(target=self._loop, name="engineering-watch", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(15)

    def _loop(self) -> None:
        self._stop.wait(20)   # the app starts first
        while not self._stop.is_set():
            began = time.monotonic()
            self.round()
            self._stop.wait(max(60.0, self.minutes * 60 - (time.monotonic() - began)))

    def round(self) -> None:
        with self.s.db() as db:
            projects = list(db.scalars(select(Project).where(Project.status == "active")))
        for p in projects:
            if self._stop.is_set():
                return
            try:
                self.project(p)
                self.pulls(p)
            except Exception:  # noqa: BLE001 - one project's trouble must not stop the others
                log.exception("watching %s failed", p.id)

    # ---- the code ---------------------------------------------------------------------------------
    def project(self, p: Project) -> dict:
        """Fetches, compares with what was there last time, and keeps the index fresh."""
        s, old = self.s, dict(p.sync or {})
        try:
            newest, _ = s.projects.refresh(p)
        except EngineeringError as exc:
            return self._save(p.id, {**old, "problem": redact(str(exc)), "at": now_ms()})
        heads = s.store.heads(p.id)
        known, news = old.get("heads", {}), list(old.get("news", []))
        for name in sorted(set(heads) | set(known)):
            if not known or name.startswith("agent/") or heads.get(name) == known.get(name):
                continue
            if name not in heads or name not in known:
                news.insert(0, {"branch": name, "what": "new branch" if name in heads else "branch deleted", "at": now_ms()})
                continue
            entry: dict[str, Any] = {"branch": name, "what": "changed", "from": known[name], "to": heads[name], "at": now_ms()}
            try:
                seen = s.store.compare(p.id, known[name], heads[name])
                entry |= {"what": "history rewritten" if seen["rewritten"] else "changed", "count": seen["count"], "files": seen["files"][:60],
                          "commits": redact_data(seen["commits"][:10])}
                if name == p.default_branch:
                    self._others_changed(p, set(seen["files"]))
            except EngineeringError as exc:
                entry["problem"] = redact(str(exc))
            news.insert(0, entry)
        view = s.index.view(p.id, s.store.main_copy(p.id, newest))
        s.projects.refresh_overview(p.id, view, newest)
        learned = view.learn(stopped=self._stop.is_set)
        return self._save(p.id, {"heads": heads, "commit": newest, "news": news[:KEEP], "at": now_ms(), "problem": "",
                                 "index": {"files": len(view.facts), "read": view.read, "learned": learned}})

    def _save(self, project_id: str, state: dict) -> dict:
        with self.s.db.begin() as db:
            db.get(Project, project_id).sync = state
        return state

    def _others_changed(self, p: Project, files: set[str]) -> None:
        self.s.projects.mark_outdated(p.id, files)
        with self.s.db() as db:
            waiting = list(db.scalars(select(EngineeringTask).where(EngineeringTask.project_id == p.id, EngineeringTask.status == "waiting_approval")))
        for t in waiting:
            both = sorted(files & {f["path"] for f in t.files})
            if both:
                text = f"Others have changed {', '.join(both[:5])} on {p.default_branch} in the meantime. 'Bring up to date' puts both together."
                self.s._update(t.id, ("problem", text))
                self.s._say(t, f"Task #{t.id}: {text}")

    # ---- her pull requests --------------------------------------------------------------------------
    def pulls(self, p: Project) -> None:
        if not (p.repo_url and token_for(p.credential_env)):
            return
        with self.s.db() as db:
            tasks = [t for t in db.scalars(select(EngineeringTask).where(EngineeringTask.project_id == p.id, EngineeringTask.pr_url != "",
                                                                         EngineeringTask.updated_at > now_ms() - PULL_DAYS * 864e5))
                     if t.ci and t.ci.get("number") and t.status not in ("queued", "running") and (
                         t.ci.get("pull") == "open" or (t.ci.get("pull") == "merged" and t.ci.get("after") != "done"))]
        for t in tasks:
            try:
                self.pull(p, t)
            except EngineeringError as exc:
                log.info("the pull request of task %s can't be read: %s", t.id, exc)

    def pull(self, p: Project, t: EngineeringTask) -> None:
        gh, old = self.s.projects.github(p), t.ci
        now = gh.pull(old["number"])
        results = [c["result"] for c in now["checks"]]
        state = "failed" if any(r in BAD for r in results) else "pending" if any(r in ("queued", "in_progress", "pending", "waiting") for r in results) \
            else "passed" if results else "none"
        ci = {"number": old["number"], "pull": now["state"], "state": state, "checks": now["checks"][:40], "mergeable": now["mergeable"], "at": now_ms()}
        event = None
        if now["state"] != old.get("pull"):
            event = f"Pull request #{now['number']} was {now['state']}"
        elif state != old.get("state") and state in ("failed", "passed"):
            bad = ", ".join(c["name"] for c in now["checks"] if c["result"] in BAD)
            event = f"The checks on pull request #{now['number']} passed" if state == "passed" else f"Checks failed on pull request #{now['number']}: {bad}"
        if now["state"] == "merged" and now["merge_commit"]:   # where a merge starts a deployment, this is where it shows
            runs = gh.runs_of(now["merge_commit"])
            over = all(r["result"] not in ("queued", "in_progress", "pending", "waiting") for r in runs)
            merged = old.get("merged_at") or now_ms()
            ci |= {"runs": runs, "merged_at": merged, "after": "done" if over and (runs or now_ms() - merged > 600_000) else "waiting"}
            if runs and ci["after"] == "done":
                event = (event + ". " if event else "") + "After the merge: " + ", ".join(f"{r['name']} {r['result']}" for r in runs)
        if {**ci, "at": 0} != {**old, "at": 0}:
            self.s._update(t.id, ("problem" if state == "failed" and event else "phase", event) if event else None, ci=ci)
        if event:
            self.s._say(t, f"Task #{t.id}: {event}. {t.pr_url}")
