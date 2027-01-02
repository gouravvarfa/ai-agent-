"""Deployments: prepared and checked by the app, approved by the CEO, then started, watched and health-checked.

Each target in a project's settings names an adapter. A new platform is one more class in ADAPTERS with the same
three methods. Nothing here runs without an approval of exactly the plan that was shown, and a deployment that was
started is never started a second time by itself.
"""
from __future__ import annotations

import os
import re
import shutil
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

import httpx
from pydantic import Field, StringConstraints, TypeAdapter, field_validator

from .errors import EngineeringError
from .git import good_branch
from .github import GitHub, token_for
from .process import basic_env, run
from .redact import has_secret, redact

Name = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,40}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
KEY_FILE = r"^DEPLOY_SSH_KEY_FILE(_[A-Z0-9_]{1,40})?$"
RENDER_KEY = r"^RENDER_API_KEY(_[A-Z0-9_]{1,40})?$"
DEPLOY_SECONDS = 2400
Log = Callable[[str], None]


def _strict():
    from .projects import Strict
    return Strict


class _Target(_strict()):   # type: ignore[misc]
    name: Name
    health_url: Annotated[str, StringConstraints(pattern=r"^(https?://[^\s]+)?$", max_length=300)] = ""
    environment: Literal["staging", "production"] = "production"
    after: Annotated[str, StringConstraints(pattern=r"^([a-z0-9][a-z0-9-]{0,40})?$")] = ""   # the target where the same commit must have run well before


class Workflow(_strict()):   # type: ignore[misc]
    workflow: Annotated[str, StringConstraints(pattern=r"^[\w.-]+\.ya?ml$")]
    ref: str = "main"
    inputs: dict[Annotated[str, StringConstraints(pattern=r"^[\w-]{1,60}$")], Text] = {}

    @field_validator("ref")
    @classmethod
    def _ref(cls, v: str) -> str:
        if not good_branch(v):
            raise ValueError("ref must be a branch")
        return v

    @field_validator("inputs")
    @classmethod
    def _inputs(cls, v: dict) -> dict:
        if any(has_secret(x) for x in v.values()):
            raise ValueError("Secrets belong in GitHub's own secrets, not in the inputs")
        return v


class ActionsTarget(_Target, Workflow):
    adapter: Literal["github_actions"]
    rollback: Workflow | None = None


class SshTarget(_Target):
    """A server reached over SSH, e.g. AWS EC2, with or without Docker on it. {commit} stands for the approved commit."""
    adapter: Literal["ssh"]
    host: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,200}$")]
    user: Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_-]{0,31}$")]
    port: int = Field(22, ge=1, le=65535)
    host_key: Annotated[str, StringConstraints(pattern=r"^(ssh-ed25519|ecdsa-sha2-nistp256|ssh-rsa) [A-Za-z0-9+/=]{40,800}$")]
    key_env: Annotated[str, StringConstraints(pattern=KEY_FILE)] = "DEPLOY_SSH_KEY_FILE"
    deploy_command: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    rollback_command: Text = ""


class RenderTarget(_Target):
    """A service on Render, for example with its automatic deployments switched off."""
    adapter: Literal["render"]
    service_id: Annotated[str, StringConstraints(pattern=r"^srv-[a-z0-9]{10,40}$")]
    key_env: Annotated[str, StringConstraints(pattern=RENDER_KEY)] = "RENDER_API_KEY"


_target = TypeAdapter(Annotated[ActionsTarget | SshTarget | RenderTarget, Field(discriminator="adapter")])


def check_target(value: dict) -> dict:
    return _target.validate_python(value).model_dump()


class Adapter(Protocol):
    def check(self, project: Any, target: dict, action: str) -> list[dict]: ...
    def steps(self, target: dict, action: str, commit: str) -> list[str]: ...
    def run(self, project: Any, target: dict, action: str, commit: str, external: dict, save: Callable[[dict], None],
            log: Log, stopped: Callable[[], bool]) -> bool:
        """Does it and waits for the end. external holds what save() kept of an earlier, interrupted run()."""


def line(name: str, state: str, text: str) -> dict:
    return {"name": name, "state": state, "text": redact(text)}


class GitHubActions:
    def __init__(self, github: Callable[[Any], GitHub], sleep: Callable[[float], None] = time.sleep):
        self.github, self.sleep = github, sleep

    @staticmethod
    def _workflow(target: dict, action: str) -> dict:
        w = target if action == "deploy" else target.get("rollback")
        if not w:
            raise EngineeringError("No rollback workflow is set for this target.")
        return w

    def check(self, project: Any, target: dict, action: str) -> list[dict]:
        w = self._workflow(target, action)
        if not token_for(project.credential_env):
            return [line("GitHub token", "problem", f"{project.credential_env} isn't set on this server.")]
        try:
            found = self.github(project).workflow(w["workflow"])
        except EngineeringError as exc:
            return [line("Workflow", "problem", str(exc))]
        ok = found.get("state") == "active"
        return [line("Workflow", "ok" if ok else "problem", f"{w['workflow']} is {found.get('state')}")]

    def steps(self, target: dict, action: str, commit: str) -> list[str]:
        w = self._workflow(target, action)
        return [f"Make sure that {w['ref']} is still at {commit[:10]}", f"Start the workflow {w['workflow']} on {w['ref']}",
                "Follow it until it ends"]

    def run(self, project, target, action, commit, external, save, log, stopped) -> bool:
        gh, w = self.github(project), self._workflow(target, action)
        if not external.get("run_id"):
            if external.get("asked"):
                raise EngineeringError("The app was restarted just after the start was requested. Please look on GitHub whether it runs.")
            now = next((b["commit"] for b in gh.branches() if b["name"] == w["ref"]), "")
            if now != commit:
                raise EngineeringError(f"{w['ref']} has moved to {now[:10]} since you approved {commit[:10]}. Please prepare it again.")
            before = {r["id"] for r in gh.runs(w["workflow"])}
            save({"asked": datetime.now(timezone.utc).isoformat()})
            gh.start_workflow(w["workflow"], w["ref"], w["inputs"])
            log(f"Started {w['workflow']} on {w['ref']}")
            for _ in range(24):
                fresh = [r for r in gh.runs(w["workflow"]) if r["id"] not in before and r["head_sha"] == commit]
                if fresh:
                    external = {"run_id": fresh[0]["id"], "url": fresh[0]["html_url"]}
                    save(external)
                    break
                self.sleep(5)
            else:
                raise EngineeringError("The workflow was requested, but its run didn't appear within two minutes. Please look on GitHub.")
        shown: set[str] = set()
        end = time.monotonic() + DEPLOY_SECONDS
        while time.monotonic() < end and not stopped():
            state, jobs = gh.run(external["run_id"]), gh.jobs(external["run_id"])
            for j in jobs:
                text = f"{j['name']}: {j['conclusion'] or j['status']}"
                if text not in shown:
                    shown.add(text)
                    log(text)
            if state["status"] == "completed":
                for j in jobs:
                    if j["conclusion"] == "failure":
                        log(f"--- end of the log of {j['name']} ---\n{gh.job_log(j['id'])[-4000:]}")
                return state["conclusion"] == "success"
            self.sleep(10)
        raise EngineeringError("It is still running on GitHub; this app has stopped waiting for it.")


class Ssh:
    def __init__(self, home: Path, start=run):
        self.home, self.start = home, start

    def check(self, project: Any, target: dict, action: str) -> list[dict]:
        out = []
        key = os.environ.get(target["key_env"], "")
        out.append(line("SSH key", "ok" if key and Path(key).is_file() else "problem",
                        f"{target['key_env']} names a key file" if key and Path(key).is_file() else f"{target['key_env']} doesn't name an existing key file."))
        if not shutil.which("ssh"):
            out.append(line("SSH", "problem", "The ssh program isn't installed."))
        if action == "rollback" and not target["rollback_command"]:
            out.append(line("Rollback", "problem", "No rollback command is set for this target."))
        return out

    def _command(self, target: dict, action: str, commit: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise EngineeringError("The commit isn't known.")
        return target["deploy_command" if action == "deploy" else "rollback_command"].replace("{commit}", commit)

    def steps(self, target: dict, action: str, commit: str) -> list[str]:
        return [f"Connect to {target['user']}@{target['host']} (only if its host key matches)", f"Run: {self._command(target, action, commit)}"]

    def run(self, project, target, action, commit, external, save, log, stopped) -> bool:
        if external.get("asked"):
            raise EngineeringError("The app was restarted while the command ran on the server. Please check the server itself.")
        known = self.home / f"known-{target['name']}"
        self.home.mkdir(parents=True, exist_ok=True)
        where = target["host"] if target["port"] == 22 else f"[{target['host']}]:{target['port']}"
        known.write_bytes(f"{where} {target['host_key']}\n".encode())
        save({"asked": datetime.now(timezone.utc).isoformat()})
        argv = [shutil.which("ssh") or "ssh", "-F", os.devnull, "-i", os.environ[target["key_env"]], "-p", str(target["port"]), "-o", "BatchMode=yes",
                "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known}", "-o", "ConnectTimeout=15",
                f"{target['user']}@{target['host']}", self._command(target, action, commit)]
        result = self.start(argv, self.home, basic_env(self.home), DEPLOY_SECONDS)
        log(result.output[-20_000:])
        log(f"The command {'was stopped: ' + result.stopped if result.stopped else f'ended with exit code {result.exit_code}'}")
        return result.ok


class Render:
    """Render's own API: deploys one commit, follows it, and can go back to the deployment that ran before."""
    API = "https://api.render.com/v1"
    GOOD, BAD = {"live"}, {"build_failed", "update_failed", "pre_deploy_failed", "canceled", "deactivated"}

    def __init__(self, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep):
        self.transport, self.sleep = transport, sleep

    def _call(self, target: dict, method: str, path: str, **kwargs: Any) -> Any:
        from ..net import tls
        key = os.environ.get(target["key_env"], "").strip()
        if not key:
            raise EngineeringError(f"{target['key_env']} isn't set on this server.")
        try:
            with httpx.Client(transport=self.transport, timeout=30, verify=tls(), headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}) as http:
                r = http.request(method, f"{self.API}/services/{target['service_id']}{path}", **kwargs)
        except httpx.HTTPError as exc:
            raise EngineeringError(f"Render can't be reached ({type(exc).__name__}).", 502) from None
        if r.status_code >= 400:
            hint = {401: "the key isn't valid", 404: "there's no such service for this key"}.get(r.status_code, redact(r.text[:200]))
            raise EngineeringError(f"Render: HTTP {r.status_code} ({hint})", 502)
        return r.json() if r.content else {}

    def _before(self, target: dict) -> dict | None:
        """The deployment that ran before the present one."""
        every = [d.get("deploy", d) for d in self._call(target, "GET", "/deploys", params={"limit": 20})]
        live = next((i for i, d in enumerate(every) if d.get("status") == "live"), None)
        return next((d for d in every[live + 1:] if d.get("status") == "deactivated"), None) if live is not None else None

    def check(self, project: Any, target: dict, action: str) -> list[dict]:
        try:
            service = self._call(target, "GET", "")
            out = [line("Render", "problem" if service.get("suspended") == "suspended" else "ok", f"{service.get('name')} ({service.get('type')})")]
            if action == "deploy" and service.get("autoDeploy") == "yes":
                out.append(line("Automatic deployments", "warning", "Render also deploys this service by itself after every push to its branch."))
            if action == "rollback":
                before = self._before(target)
                out.append(line("Rollback", "ok" if before else "problem", f"Back to {before['id']} (commit {((before.get('commit') or {}).get('id') or '?')[:10]})" if before else
                                "There's no earlier deployment to go back to."))
            return out
        except EngineeringError as exc:
            return [line("Render", "problem", str(exc))]

    def steps(self, target: dict, action: str, commit: str) -> list[str]:
        return ([f"Ask Render to deploy the commit {commit[:10]} to {target['service_id']}"] if action == "deploy" else
                [f"Ask Render to put {target['service_id']} back to the deployment before the present one"]) + ["Follow it until it ends"]

    def run(self, project, target, action, commit, external, save, log, stopped) -> bool:
        if not external.get("id"):
            if external.get("asked"):
                raise EngineeringError("The app was restarted just after the start was requested. Please look on Render whether it runs.")
            before = self._before(target) if action == "rollback" else None
            if action == "rollback" and not before:
                raise EngineeringError("There's no earlier deployment to go back to.")
            save({"asked": datetime.now(timezone.utc).isoformat()})
            made = self._call(target, "POST", "/rollback", json={"deployId": before["id"]}) if before else self._call(target, "POST", "/deploys", json={"commitId": commit})
            if not made.get("id"):
                raise EngineeringError("Render accepted the request but didn't name the deployment. Please look on Render.")
            external = {"id": made["id"]}
            save(external)
            log(f"Render started {made['id']}")
        shown, end = "", time.monotonic() + DEPLOY_SECONDS
        while time.monotonic() < end and not stopped():
            state = str(self._call(target, "GET", f"/deploys/{external['id']}").get("status"))
            if state != shown:
                shown = state
                log(f"Render: {state}")
            if state in self.GOOD | self.BAD:
                return state in self.GOOD
            self.sleep(10)
        raise EngineeringError("It is still running on Render; this app has stopped waiting for it.")


def check_health(url: str, http: httpx.Client, log: Log, sleep: Callable[[float], None] = time.sleep, tries: int = 6) -> bool:
    for i in range(tries):
        try:
            code = http.get(url).status_code
            log(f"Health check {url}: HTTP {code}")
            if code == 200:
                return True
        except httpx.HTTPError as exc:
            log(f"Health check {url}: {type(exc).__name__}")
        if i < tries - 1:
            sleep(10)
    return False
