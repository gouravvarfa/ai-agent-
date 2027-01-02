"""The registry, its web addresses and rights, running code (Docker's arguments, limits), test reports, GitHub and deployments."""
import json
import os
import sys
from types import SimpleNamespace as NS

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pa.engineering.deploy import GitHubActions, Ssh, check_target
from pa.engineering.errors import EngineeringError
from pa.engineering.github import GitHub
from pa.engineering.process import Result, basic_env, run
from pa.engineering.projects import NewProject, first_projects
from pa.engineering.reports import one_line, read_tests
from pa.engineering.runner import DockerRunner, make_runner
from pa.engineering.workspace import Store
from pa.models import Project

from eng_kit import git, kit, make_repo  # noqa: F401
from test_auth_roles import CHAT_PW, OFFICE_PW, log_in, make_app

TOKEN = "ghp_" + "t" * 36


# ---------------------------------------------------------------- registry
def test_the_two_projects_are_known_and_told_apart(kit):  # noqa: F811
    p = kit().eng.projects
    p.seed(first_projects("me/stockscanner"))
    for text, want in (("Scanner", "scanner"), ("the A Group Scanner project", "scanner"), ("SAHI", "sahi"), ("sahi trading app", "sahi"), ("Demo Scanner", "demo")):
        assert p.find(text, "chat").id == want, text
    for text in ("the website", "scanner and sahi"):
        with pytest.raises(EngineeringError, match="Which project"):
            p.find(text, "chat")
    assert p.get("scanner").credential_env != p.get("sahi").credential_env   # two owners, two tokens
    who = NS(role="chat", user_id=1)
    p.change(who, "scanner", {"name": "Renamed", "status": "disabled"})
    p.remove(who, "sahi")
    p.seed(first_projects("me/stockscanner"))   # the next start of the app changes nothing
    assert p.get("scanner").name == "Renamed" and [x.id for x in p.all("chat")] == ["demo", "scanner", "office"]
    with pytest.raises(EngineeringError, match="switched off"):
        p.get("scanner", usable=True)


def test_removing_a_project_keeps_its_repository(kit):  # noqa: F811
    k = kit()
    k.eng.projects.remove(k.who["chat"], "demo")
    assert (k.repo / ".git").exists() and (k.repo / "backend/strategy.py").exists()


@pytest.mark.parametrize("change", [
    {"repo_url": "https://evil.example/x/y"}, {"repo_url": "https://user:pw@github.com/a/b"}, {"credential_env": "OFFICE_PASSWORD_HASH"}, {"default_branch": "--upload-pack=x"},
    {"access": {"chat": "view"}}, {"local_path": "relative/path"}, {"unknown": 1}, {"id": "other"},
    {"components": [{"name": "a", "language": "python", "image": "x", "commands": {"test": ["bash", "-c", "x"]}}]},
    {"components": [{"name": "a", "language": "python", "image": "x\nRUN evil"}]}, {"components": [{"name": "a", "language": "python", "image": "x", "dir": "../.."}]},
    {"components": [{"name": "a", "language": "python", "image": "x", "env": {"API_KEY": "real-value-1"}}]},
    {"components": [{"name": "a", "language": "python", "image": "x", "install": [["curl", "x"]]}]},
    {"deployments": [{"name": "p", "adapter": "ftp"}]}, {"deployments": [{"name": "p", "adapter": "github_actions", "workflow": "../x.yml"}]}])
def test_bad_settings_are_refused(kit, change):  # noqa: F811
    k = kit()
    with pytest.raises((EngineeringError, ValueError)):
        k.eng.projects.change(k.who["chat"], "demo", change)


def test_the_check_says_what_works(kit, monkeypatch):  # noqa: F811
    k = kit()
    (k.repo / "README.md").write_text("not committed")
    lines = {x["name"]: x for x in k.eng.projects.check(k.who["chat"], "demo")["lines"]}
    assert lines["Code"]["state"] == "ok" and "1 uncommitted" in lines["Your folder"]["text"] and lines["Tests"]["state"] == "warning"
    k.set_project(local_path=str(k.tmp / "nowhere"))
    health = k.eng.projects.check(k.who["chat"], "demo")
    assert health["state"] == "problem" and "no Git repository" in health["lines"][0]["text"] and k.eng.projects.get("demo").health["state"] == "problem"


def test_commits_that_are_not_pushed_yet_count_and_others_do_not(tmp_path):
    repo = make_repo(tmp_path / "r")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(repo), str(clone))
    store = Store(tmp_path / "eng")
    (clone / "README.md").write_text("mine")
    git(clone, "commit", "-qam", "mine")
    assert store.refresh("p", "", str(clone), "", "main")[0] == git(clone, "rev-parse", "HEAD").strip()
    (repo / "README.md").write_text("theirs")
    git(repo, "commit", "-qam", "theirs")
    git(clone, "fetch", "-q")
    assert store.refresh("p", "", str(clone), "", "main")[0] == git(repo, "rev-parse", "HEAD").strip()   # they went apart: what is pushed counts
    with pytest.raises(EngineeringError, match="no branch 'dev'"):
        store.refresh("p", "", str(clone), "", "dev")


# ---------------------------------------------------------------- web addresses
def test_the_web_addresses_need_a_login_and_follow_the_rights(tmp_path):
    app = make_app(engineering_enabled=True, engineering_dir=tmp_path / "eng", engineering_runner="off", database_url=f"sqlite:///{(tmp_path / 'x.db').as_posix()}")
    with TestClient(app) as c:
        assert c.get("/engineering").status_code == 200
        for path in ("status", "projects", "tasks", "deployments", "audit"):
            assert c.get(f"/api/eng/{path}").status_code == 401, path
        log_in(c, CHAT_PW)
        assert [p["id"] for p in c.get("/api/eng/projects").json()] == ["scanner", "sahi", "office"]
        new = {"id": "third", "name": "Third", "access": {"office": "manage", "chat": "view"}}
        assert c.post("/api/eng/projects", json=new).json()["my_level"] == "view"
        assert c.post("/api/eng/projects", json=new).status_code == 409
        assert c.patch("/api/eng/projects/third", json={"name": "Hacked"}).status_code == 403 and c.delete("/api/eng/projects/third").status_code == 403
        r = c.patch("/api/eng/projects/sahi", json={"credential_env": "SESSION_SECRET"})
        assert r.status_code == 422 and "GITHUB_TOKEN" in r.json()["detail"]
        assert c.post("/api/eng/tasks", json={"project_id": "sahi", "request": "hi"}).status_code == 503   # no AI is set up
        assert c.get("/api/eng/tasks/99").status_code == 404 and c.post("/api/eng/projects/third/check").status_code == 403
        log_in(c, OFFICE_PW)
        assert c.patch("/api/eng/projects/third", json={"name": "Renamed"}).json()["name"] == "Renamed"
        assert c.delete("/api/eng/projects/third").status_code == 200 and c.get("/api/eng/audit").json()[0]["action"] == "project removed"
        names = {t["name"] for t in c.get("/api/eng/status").json()["tools"]}
        assert {"list_projects", "get_project_info", "list_files", "read_file", "search_code", "get_project_structure", "inspect_dependencies", "inspect_project_config",
                "inspect_git_status", "inspect_recent_commits", "create_file", "edit_file", "replace_code", "delete_file", "apply_patch", "generate_diff", "validate_changes"} <= names


def test_folders_of_this_computer_are_off_limits_on_the_server(kit):  # noqa: F811
    k = kit()
    k.eng.projects.on_render = True
    with pytest.raises(EngineeringError, match="own computer"):
        k.eng.projects.change(k.who["chat"], "demo", {"name": "x y"})
    assert make_runner("local", k.eng.store, on_render=True).name == "off"


# ---------------------------------------------------------------- running code
def test_docker_gets_every_limit(tmp_path):
    calls = []

    def start(argv, cwd, env, timeout, **more):
        calls.append((argv[1:], env, more))
        return Result(tuple(argv), 1 if "inspect" in argv else 0, "", 0.1)
    store = Store(tmp_path / "eng")
    store.refresh("p", "", str(make_repo(tmp_path / "r")), "", "main")
    ws = store.workspace("p", 1)
    ws.create("agent/1", store.git("p").sha("refs/src/local/main"))
    os.environ["SOME_PASSWORD"] = "do-not-leak-me"
    try:
        r = DockerRunner(store, start)
        component = {"name": "web", "dir": ".", "language": "node", "image": "node:22-slim", "manifests": ["requirements.txt"], "install": [["npm", "ci"]], "env": {"A": "1"}}
        r.execute("p", component, ["npm", "test"], ws)
    finally:
        del os.environ["SOME_PASSWORD"]
    kinds = [c[0][0] for c in calls]
    assert kinds == ["version", "image", "build", "run"]
    args = calls[-1][0]
    text = " ".join(args)
    for must in ("--rm", "--network none", "--memory 2048m", "--pids-limit 256", "--read-only", "--cap-drop ALL", "no-new-privileges", "--user ", "--env A=1",
                 f"source={ws.root},target=/work", "--volume /work/node_modules"):
        assert must in text, must
    assert args[-2:] == ["npm", "test"] and "leak" not in text and "SOME_PASSWORD" not in calls[-1][1]
    assert text.count("source=") == 1 and "docker.sock" not in text


def test_time_memory_and_output_have_limits(tmp_path):
    env = basic_env(tmp_path / "home")
    child = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time,pathlib; time.sleep(3); pathlib.Path(\"alive\").touch()']); time.sleep(30)"
    r = run([sys.executable, "-c", child], tmp_path, env, 1)
    assert r.stopped == "timeout" and r.exit_code is None and not r.ok and r.seconds < 10
    r = run([sys.executable, "-c", "print('start'); print('x' * 500_000); print('end')"], tmp_path, env, 20)
    assert len(r.output) < 90_000 and r.output.startswith("start") and r.output.rstrip().endswith("end")
    assert run([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, env, 20, cancelled=lambda: True).stopped == "cancelled"
    with pytest.raises(EngineeringError):
        run(["no-such-program"], tmp_path, env, 5)
    import time
    time.sleep(2.5)
    assert not (tmp_path / "alive").exists()   # the child was ended as well


def test_reports_count_only_what_was_printed():
    def report(output, code=0, kind="test", stopped=""):
        return read_tests(Result(("python", "-m", "pytest"), None if stopped else code, output, 1.5, stopped), "backend", kind)
    r = report("FAILED tests/a.py::test_x - assert 1\n==== 1 failed, 10 passed, 2 skipped, 3 warnings in 4.20s ====", 1)
    assert (r["total"], r["passed"], r["failed"], r["skipped"], r["ok"]) == (13, 10, 1, 2, False) and r["failures"] == ["tests/a.py::test_x - assert 1"]
    assert report("5 passed in 0.10s")["ok"] and report("\x1b[32m Tests \x1b[39m 3 passed (3)")["passed"] == 3
    v = report(" Tests  2 failed | 7 passed | 1 skipped (10)", 1)
    assert (v["framework"], v["failed"], v["passed"], v["skipped"]) == ("vitest/jest", 2, 7, 1)
    assert report("Ran 4 tests in 0.1s\n\nFAILED (failures=1)", 1)["passed"] == 3
    for nothing in (report("everything passed, trust me"), report("no tests ran in 0.01s", 5), report("5 passed in 1s", 1), report("5 passed in 1s", stopped="timeout")):
        assert nothing["ok"] is False, nothing
    assert "stopped (timeout)" in one_line(report("", stopped="timeout")) and report("", kind="build")["ok"]


# ---------------------------------------------------------------- GitHub and deployments
def test_github_errors_are_explained_and_hide_the_token():
    def api(request):
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        return httpx.Response(401, json={"message": f"Bad credentials {TOKEN}"})
    with pytest.raises(EngineeringError, match="the token isn't valid") as e:
        GitHub("https://github.com/a/b", TOKEN, httpx.MockTransport(api)).info()
    assert TOKEN not in str(e.value)
    with pytest.raises(EngineeringError):
        GitHub("https://github.com/a/b/../../user", TOKEN)
    assert not [m for m in dir(GitHub) if "merge" in m]


class Platform:
    """GitHub Actions, pretended: a workflow that runs, and then ends as told."""

    def __init__(self, sha, conclusion="success"):
        self.sha, self.conclusion, self.started, self.asked = sha, conclusion, [], []

    def __call__(self, request):
        path = request.url.path.removeprefix("/repos/me/demo")
        self.asked.append(path)
        if path.endswith("/dispatches"):
            self.started.append(json.loads(request.content))
            return httpx.Response(204)
        if path == "/branches":
            return httpx.Response(200, json=[{"name": "main", "commit": {"sha": self.sha}}])
        if path.endswith("/runs"):
            return httpx.Response(200, json={"workflow_runs": [{"id": 5, "head_sha": self.sha, "html_url": "https://github.com/run/5"}] if self.started else []})
        if path.endswith("/jobs"):
            return httpx.Response(200, json={"jobs": [{"id": 1, "name": "Deploy", "status": "completed", "conclusion": self.conclusion}]})
        if path.endswith("/logs"):
            return httpx.Response(302, headers={"location": "https://storage.test/log"})
        if request.url.host == "storage.test":
            assert "authorization" not in request.headers
            return httpx.Response(200, text=f"ssh failed {TOKEN}")
        if "/actions/runs/" in path:
            return httpx.Response(200, json={"status": "completed", "conclusion": self.conclusion})
        return httpx.Response(200, json={"state": "active"})


TARGET = check_target({"name": "production", "adapter": "github_actions", "workflow": "deploy.yml", "inputs": {"reason": "x"}, "health_url": "https://app.test/health"})


def deploying(kit, monkeypatch, conclusion="success", healthy=200):  # noqa: F811
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    k = kit(deployments=[TARGET])
    platform = Platform(git(k.repo, "rev-parse", "HEAD").strip(), conclusion)
    gh = GitHub("https://github.com/me/demo", TOKEN, httpx.MockTransport(platform))
    k.eng.adapters["github_actions"] = GitHubActions(lambda project: gh, sleep=lambda s: None)
    k.eng.http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(healthy)))
    monkeypatch.setattr("pa.engineering.service.check_health", lambda url, http, log: http.get(url).status_code == 200)
    return k, platform


def wait_deployment(k, *states):
    import time
    for _ in range(1500):
        d = k.eng.deployments(k.who["office"])[0]
        if d["status"] in states:
            return d
        time.sleep(0.03)
    pytest.fail(str(d))


def test_a_deployment_waits_for_the_approval_and_is_watched(kit, monkeypatch):  # noqa: F811
    k, platform = deploying(kit, monkeypatch)
    k.eng.prepare_deployment(k.who["chat"], "demo")
    d = wait_deployment(k, "waiting_approval", "failed")
    assert d["status"] == "waiting_approval", d
    assert {c["name"]: c["state"] for c in d["checks"]} == {"Workflow": "ok", "Code": "warning", "backend build": "ok", "backend test": "ok"}
    assert platform.started == [] and "deploy.yml" in d["steps"][1]
    with pytest.raises(EngineeringError, match="isn't current"):
        k.eng.decide_deployment(k.who["chat"], d["id"], "approve", "0" * 64)
    k.eng.decide_deployment(k.who["chat"], d["id"], "approve", d["fingerprint"])
    with pytest.raises(EngineeringError):
        k.eng.decide_deployment(k.who["chat"], d["id"], "approve", d["fingerprint"])
    d = wait_deployment(k, "succeeded", "failed")
    assert d["status"] == "succeeded" and platform.started == [{"ref": "main", "inputs": {"reason": "x"}}] and d["url"] == "https://github.com/run/5", d["log"]


@pytest.mark.parametrize("conclusion, healthy, moved, text", [
    ("failure", 200, False, "ssh failed"), ("success", 503, False, "doesn't answer"), ("success", 200, True, "has moved")])
def test_a_deployment_that_goes_wrong_says_so(kit, monkeypatch, conclusion, healthy, moved, text):  # noqa: F811
    k, platform = deploying(kit, monkeypatch, conclusion, healthy)
    k.eng.prepare_deployment(k.who["chat"], "demo")
    d = wait_deployment(k, "waiting_approval", "failed")
    if moved:
        platform.sha = "f" * 40
    k.eng.decide_deployment(k.who["chat"], d["id"], "approve", d["fingerprint"])
    d = wait_deployment(k, "succeeded", "failed")
    assert d["status"] == "failed" and text in d["log"] and TOKEN not in d["log"] and len(platform.started) == (0 if moved else 1)


def test_rejecting_a_deployment_and_missing_things(kit, monkeypatch):  # noqa: F811
    k, platform = deploying(kit, monkeypatch)
    k.eng.prepare_deployment(k.who["chat"], "demo")
    d = wait_deployment(k, "waiting_approval")
    k.eng.decide_deployment(k.who["chat"], d["id"], "reject", d["fingerprint"])
    assert wait_deployment(k, "rejected") and platform.started == []
    k.eng.prepare_deployment(k.who["chat"], "demo", action="rollback")
    assert "No rollback workflow" in str(wait_deployment(k, "failed")["checks"])
    monkeypatch.delenv("GITHUB_TOKEN")
    k.eng.prepare_deployment(k.who["chat"], "demo")
    assert "GITHUB_TOKEN isn't set" in str(wait_deployment(k, "failed")["checks"])
    k.set_project(access={"office": "manage", "chat": "run"})
    with pytest.raises(EngineeringError, match="needed: approve"):
        k.eng.prepare_deployment(k.who["chat"], "demo")


def test_ssh_checks_the_server_s_key_and_never_runs_twice(tmp_path, monkeypatch):
    target = check_target({"name": "ec2", "adapter": "ssh", "host": "1.2.3.4", "user": "ubuntu", "host_key": "ssh-ed25519 " + "A" * 68,
                           "deploy_command": "sudo deploy {commit}", "rollback_command": "sudo rollback"})
    key = tmp_path / "key"
    key.write_text("k")
    monkeypatch.setenv("DEPLOY_SSH_KEY_FILE", str(key))
    calls, log, saved = [], [], []
    ssh = Ssh(tmp_path / "home", lambda argv, *a: calls.append(argv) or Result(tuple(argv), 0, "ok", 1))
    assert ssh.run(None, target, "deploy", "a" * 40, {}, saved.append, log.append, lambda: False)
    assert calls[0][-2:] == ["ubuntu@1.2.3.4", "sudo deploy " + "a" * 40] and "StrictHostKeyChecking=yes" in calls[0]
    with pytest.raises(EngineeringError, match="check the server"):
        ssh.run(None, target, "deploy", "a" * 40, saved[0], saved.append, log.append, lambda: False)
    with pytest.raises(EngineeringError):
        ssh.run(None, target, "deploy", "x; rm -rf /", {}, saved.append, log.append, lambda: False)
    for bad in ({"host": "-oProxyCommand=x"}, {"user": "a b"}, {"key_env": "HOME"}, {"host_key": "x\ny"}):
        with pytest.raises(ValueError):
            check_target({**target, **bad})


def test_online_the_chat_login_gives_tasks_and_only_the_office_decides(kit):  # noqa: F811
    k = kit()
    k.eng.projects.seed(first_projects("me/scanner", online=True))
    for p in ("scanner", "sahi", "office"):
        k.eng.projects.get(p, "chat", "run"), k.eng.projects.get(p, "office", "manage")
        with pytest.raises(EngineeringError, match="needed: approve"):
            k.eng.projects.get(p, "chat", "approve")
    assert k.eng.projects.find("office app", "chat").id == "office"


def test_the_first_projects_are_valid_and_hold_no_secret(kit):  # noqa: F811
    for p in first_projects("me/scanner"):
        NewProject.model_validate(p)
    k = kit()
    with k.db() as s:
        assert TOKEN not in str([x.__dict__ for x in s.scalars(select(Project))])
