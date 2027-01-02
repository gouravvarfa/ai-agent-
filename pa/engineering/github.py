"""GitHub's REST API, for one project's repository. There is no method that merges: that stays with the CEO."""
from __future__ import annotations

import os
import re
from typing import Any

import httpx

from .errors import EngineeringError
from .redact import redact

API = "https://api.github.com"
TOKEN_NAME = re.compile(r"GITHUB_TOKEN(_[A-Z0-9_]{1,40})?")
REPO_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?")


def token_for(variable: str) -> str:
    return os.environ.get(variable, "").strip() if TOKEN_NAME.fullmatch(variable or "") else ""


class GitHub:
    def __init__(self, repo_url: str, token: str = "", transport: httpx.BaseTransport | None = None):
        found = REPO_URL.fullmatch(repo_url or "")
        if not found:
            raise EngineeringError("The project has no GitHub address (https://github.com/owner/name).")
        from ..net import tls
        self.owner, self.name = found[1], found[2]
        self.token = token
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "agent-office"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(base_url=API, headers=headers, timeout=20, transport=transport, verify=tls())
        self.storage = httpx.Client(timeout=30, transport=transport, verify=tls())   # never gets the token

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            r = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise EngineeringError(f"GitHub can't be reached ({type(exc).__name__}).", 502) from None
        if r.status_code in (301, 302, 307) and method == "GET":   # logs live on a storage server: go there without the token
            try:
                return self.storage.get(r.headers["location"]).text
            except (httpx.HTTPError, KeyError):
                raise EngineeringError("GitHub's log can't be read.", 502) from None
        if r.status_code >= 400:
            try:
                data = r.json()
                text = "; ".join([str(data.get("message", "")), *(str(e.get("message", "")) for e in data.get("errors", []) if isinstance(e, dict))])
            except (ValueError, AttributeError):
                text = ""
            hint = {401: "the token isn't valid", 403: "the token isn't allowed to do this, or the limit is used up",
                    404: "not found, or the token has no access to it"}.get(r.status_code, "")
            raise EngineeringError(f"GitHub: {redact(text.strip('; ')) or r.status_code}{f' ({hint})' if hint else ''}", 502)
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else r.text

    def _repo(self, method: str, rest: str = "", **kwargs: Any) -> Any:
        return self._call(method, f"/repos/{self.owner}/{self.name}{rest}", **kwargs)

    # ---- looking ------------------------------------------------------------------------
    def repositories(self) -> list[dict]:
        if not self.token:
            raise EngineeringError("This needs a GitHub token.")
        return [{"name": r["full_name"], "private": r["private"], "default_branch": r["default_branch"]}
                for r in self._call("GET", "/user/repos", params={"per_page": 100, "sort": "pushed"})]

    def info(self) -> dict:
        r = self._repo("GET")
        return {"name": r["full_name"], "private": r["private"], "default_branch": r["default_branch"],
                "can_push": bool((r.get("permissions") or {}).get("push"))}

    def branches(self) -> list[dict]:
        return [{"name": b["name"], "commit": b["commit"]["sha"], "protected": b.get("protected", False)}
                for b in self._repo("GET", "/branches", params={"per_page": 100})]

    def commits(self, branch: str, count: int = 15) -> list[dict]:
        return [{"commit": c["sha"], "message": redact(c["commit"]["message"].split("\n")[0]),
                 "author": c["commit"]["author"]["name"], "date": c["commit"]["author"]["date"]}
                for c in self._repo("GET", "/commits", params={"sha": branch, "per_page": count})]

    @staticmethod
    def _pull(p: dict) -> dict:
        return {"number": p["number"], "title": redact(p["title"]), "url": p["html_url"], "branch": p["head"]["ref"],
                "state": "merged" if p.get("merged_at") else p["state"], "commit": p["head"]["sha"], "merge_commit": p.get("merge_commit_sha") or ""}

    def checks(self, commit: str) -> list[dict]:
        """What ran for a commit, newest run of each. GitHub Actions' check ids are its job ids."""
        found = self._repo("GET", f"/commits/{commit}/check-runs", params={"per_page": 100, "filter": "latest"}).get("check_runs", [])
        return [{"id": c.get("id", 0), "name": redact(c["name"]), "result": c.get("conclusion") or c["status"], "url": c.get("html_url") or ""} for c in found]

    def runs_of(self, commit: str) -> list[dict]:
        found = self._repo("GET", "/actions/runs", params={"head_sha": commit, "per_page": 30}).get("workflow_runs", [])
        return [{"name": redact(r.get("name") or ""), "result": r["conclusion"] or r["status"], "url": r["html_url"]} for r in found]

    def pulls(self, state: str = "open") -> list[dict]:
        return [self._pull(p) for p in self._repo("GET", "/pulls", params={"state": state, "per_page": 30})]

    def pull(self, number: int) -> dict:
        p = self._repo("GET", f"/pulls/{number}")
        return {**self._pull(p), "mergeable": p.get("mergeable"), "checks": self.checks(p["head"]["sha"])}

    # ---- changing (only after an approval) --------------------------------------------------
    def open_pull(self, branch: str, base: str, title: str, body: str) -> dict:
        """The branch's pull request: the open one, or a new one."""
        found = self._repo("GET", "/pulls", params={"head": f"{self.owner}:{branch}", "base": base, "state": "open"})
        return self._pull(found[0] if found else self._repo(
            "POST", "/pulls", json={"head": branch, "base": base, "title": title, "body": body}))

    def start_workflow(self, workflow: str, ref: str, inputs: dict) -> None:
        self._repo("POST", f"/actions/workflows/{workflow}/dispatches", json={"ref": ref, "inputs": inputs})

    def runs(self, workflow: str, event: str = "workflow_dispatch") -> list[dict]:
        return self._repo("GET", f"/actions/workflows/{workflow}/runs", params={"event": event, "per_page": 20})["workflow_runs"]

    def workflow(self, workflow: str) -> dict:
        return self._repo("GET", f"/actions/workflows/{workflow}")

    def run(self, run_id: int) -> dict:
        return self._repo("GET", f"/actions/runs/{run_id}")

    def jobs(self, run_id: int) -> list[dict]:
        return self._repo("GET", f"/actions/runs/{run_id}/jobs", params={"per_page": 50})["jobs"]

    def job_log(self, job_id: int) -> str:
        return redact(str(self._repo("GET", f"/actions/jobs/{job_id}/logs")))
