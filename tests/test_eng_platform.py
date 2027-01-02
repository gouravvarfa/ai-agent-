"""Around the tasks: counting, measuring, weak libraries, Render, staging before production, the chosen project in the chat, backups."""
import json
import sqlite3
from types import SimpleNamespace as NS

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from pa.config import ROOT, Settings
from pa.db import backup, make_engine, open_database
from pa.engineering import evaluate as ev
from pa.engineering import libraries
from pa.engineering.chat import Toolbox, settle
from pa.engineering.deploy import Render, check_target
from pa.engineering.errors import EngineeringError
from pa.engineering.monitor import read_prices
from pa.engineering.reports import test_report as put_together
from pa.llm.gateway import Gateway, Route
from pa.llm.types import ToolCall, Turn
from pa.models import Conversation, Message

from eng_kit import EDIT, PLAN, READ, Script, kit  # noqa: F401
from test_auth_roles import CHAT_PW, log_in, make_app
from test_eng_projects import TARGET, deploying, wait_deployment


# ---------------------------------------------------------------- counting
def test_requests_and_tokens_are_counted_for_the_task(kit):  # noqa: F811
    k = kit([READ], "It is 60.")
    asked = k.ai.ask
    k.ai.ask = lambda *a: (lambda t: Turn(text=t.text, calls=t.calls, raw=t.raw, usage=(1000, 50)))(asked(*a))
    k.eng.monitor.prices = read_prices("pretend=2/10")
    t = k.wait(k.ask("What is the threshold?"))
    assert t["usage"] == {"requests": 2, "tokens_in": 2000, "tokens_out": 100, "cost": 0.005}
    seen = k.eng.monitor.overview(k.who["chat"])
    assert seen["tasks"]["completed"] == 1 and seen["models"][0]["tokens_in"] == 2000 and seen["cost"] == 0.005
    assert {x["tool"]: x["calls"] for x in seen["tools"]} == {"read_file": 1} and seen["agents"][0]["agent"] == "developer"
    k.eng.monitor.prices = {}
    assert k.eng.monitor.overview(k.who["chat"])["cost"] is None   # an unknown price isn't shown as 0
    k.set_project(access={"office": "manage", "chat": "none"})
    hidden = k.eng.monitor.overview(k.who["chat"])
    assert hidden["tasks"]["total"] == 0 and hidden["tools"] == [] and hidden["models"] == []


def test_prices_are_read_and_nonsense_is_left_out():
    assert read_prices("claude=5/25, groq/llama-3.3=0.5/0.8, x=1.2.3/4, y") == {"claude": (5, 25), "groq/llama-3.3": (0.5, 0.8)}


def test_the_test_report_separates_new_from_old_failures():
    run = lambda **more: {"component": "b", "kind": "test", "scope": "all", "edits": 2, "ok": False, "stopped": "", "counted": True, "passed": 3, "failed": 1,  # noqa: E731
                          "skipped": 0, "total": 4, "seconds": 1.0, "exit_code": 1, "failures": ["t.py::a"], **more}
    assert put_together([])["state"] == "none"
    assert put_together([run()])["regressions"] == ["t.py::a"]
    old = put_together([run(failed_before=True, new_failures=[])])
    assert old["state"] == "red before too" and old["regressions"] == [] and not old["ok"]
    mended = put_together([run(edits=1), run(ok=True, failed=0, failures=[])])
    assert mended["state"] == "green" and mended["red_on_the_way"] == 1
    # green from before the last edit says nothing about what is there now
    assert put_together([run(edits=1, ok=True), run(edits=2, kind="build", ok=True)])["state"] == "none"


# ---------------------------------------------------------------- weak libraries
def osv(request):
    if request.url.path == "/v1/querybatch":
        asked = json.loads(request.content)["queries"]
        assert all(set(q) == {"package", "version"} for q in asked)   # nothing else leaves the house
        return httpx.Response(200, json={"results": [{"vulns": [{"id": "GHSA-1"}, {"id": "PYSEC-1"}]} if q["package"]["name"] == "badlib" else {} for q in asked]})
    return httpx.Response(200, json={"id": request.url.path.split("/")[-1], "aliases": ["CVE-2024-1", "GHSA-1", "PYSEC-1"], "summary": "Runs anything",
                                     "database_specific": {"severity": "HIGH"}, "affected": [{"package": {"name": "badlib"}, "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.0"}]}]}]})


def test_weak_libraries_are_found_and_only_new_ones_count_for_a_change(kit):  # noqa: F811
    add = ("replace_code", {"path": "requirements.txt", "old": "pytest\n", "new": "pytest\nbadlib==1.0\nloose>=2\n"})
    plan = ("submit_plan", {"summary": "Add a library", "steps": ["Add it"], "files": ["requirements.txt"]})
    k = kit([("read_file", {"path": "requirements.txt"})], [plan], [add], "Added.")
    k.eng.http = httpx.Client(transport=httpx.MockTransport(osv))
    t = k.wait(k.ask("Add badlib"))
    assert t["status"] == "waiting_approval", t["error"]
    risks = [r for r in t["risks"] if "badlib" in r["text"] or "loose" in r["text"]]
    assert any(r["level"] == "high" and "CVE-2024-1" in r["text"] and "Put right in 2.0" in r["text"] for r in risks), t["risks"]
    assert any("can't be checked: loose" in r["text"] for r in risks) and "pytest" not in str(risks)
    whole = k.eng.scan_libraries(k.who["chat"], "demo")
    assert whole["checked"] == 0 and whole["without_version"] == ["pytest"] and k.eng.projects.get("demo").libraries["found"] == []
    k.eng.http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(EngineeringError, match="can't be reached"):
        libraries.look_up({("PyPI", "badlib", "1.0")}, k.eng.http)


def test_reading_lock_files():
    lock = json.dumps({"packages": {"": {"version": "1"}, "node_modules/a": {"version": "1.2.3"}, "node_modules/x/node_modules/@s/b": {"version": "4.0.0"}, "node_modules/l": {"link": True}}})
    assert libraries.read_packages("f/package-lock.json", lock)[0] == {("npm", "a", "1.2.3"), ("npm", "@s/b", "4.0.0")}
    exact, loose = libraries.read_packages("requirements.txt", "-r other.txt\nFast_API[all]==1.0 ; python_version>'3'\nhttpx>=0.2\n# note\n")
    assert exact == {("PyPI", "fast-api", "1.0")} and loose == {"httpx"}


# ---------------------------------------------------------------- Render
RENDER = check_target({"name": "site", "adapter": "render", "service_id": "srv-abcdefghij12"})


class RenderHost:
    def __init__(self, ends="live"):
        self.ends, self.made, self.polls = ends, [], 0

    def __call__(self, request):
        assert request.headers["authorization"] == "Bearer rnd_key"
        path = request.url.path.removeprefix("/v1/services/srv-abcdefghij12")
        if request.method == "POST":
            self.made.append((path, json.loads(request.content)))
            return httpx.Response(201, json={"id": "dep-new", "status": "build_in_progress"})
        if path == "/deploys":
            return httpx.Response(200, json=[{"deploy": {"id": "dep-2", "status": "live"}}, {"deploy": {"id": "dep-x", "status": "build_failed"}},
                                             {"deploy": {"id": "dep-1", "status": "deactivated", "commit": {"id": "b" * 40}}}])
        if path.startswith("/deploys/"):
            self.polls += 1
            return httpx.Response(200, json={"id": "dep-new", "status": self.ends if self.polls > 1 else "build_in_progress"})
        return httpx.Response(200, json={"name": "site", "type": "web_service", "autoDeploy": "yes", "suspended": "not_suspended"})


def test_render_deploys_one_commit_and_goes_back(monkeypatch):
    host, log, saved = RenderHost(), [], []
    r = Render(httpx.MockTransport(host), sleep=lambda s: None)
    assert r.check(None, RENDER, "deploy")[0]["state"] == "problem"   # no key
    monkeypatch.setenv("RENDER_API_KEY", "rnd_key")
    assert [x["state"] for x in r.check(None, RENDER, "deploy")] == ["ok", "warning"]   # it also deploys by itself: said
    assert r.run(None, RENDER, "deploy", "a" * 40, {}, saved.append, log.append, lambda: False)
    assert host.made == [("/deploys", {"commitId": "a" * 40})] and saved[-1] == {"id": "dep-new"}
    with pytest.raises(EngineeringError, match="restarted"):
        r.run(None, RENDER, "deploy", "a" * 40, saved[0], saved.append, log.append, lambda: False)
    assert r.run(None, RENDER, "deploy", "a" * 40, {"id": "dep-new"}, saved.append, log.append, lambda: False) and len(host.made) == 1   # only watched again
    assert "dep-1" in r.check(None, RENDER, "rollback")[1]["text"]
    assert r.run(None, RENDER, "rollback", "a" * 40, {}, saved.append, log.append, lambda: False) and host.made[-1] == ("/rollback", {"deployId": "dep-1"})
    assert not Render(httpx.MockTransport(RenderHost("build_failed")), sleep=lambda s: None).run(None, RENDER, "deploy", "a" * 40, {}, saved.append, log.append, lambda: False)
    for bad in ({"service_id": "../x"}, {"key_env": "SESSION_SECRET"}):
        with pytest.raises(ValueError):
            check_target({**RENDER, **bad})


# ---------------------------------------------------------------- staging first
def test_production_waits_for_staging(kit, monkeypatch):  # noqa: F811
    k, platform = deploying(kit, monkeypatch)
    with pytest.raises((EngineeringError, ValueError)):
        k.eng.projects.change(k.who["chat"], "demo", {"deployments": [{**TARGET, "after": "nowhere"}]})
    k.eng.projects.change(k.who["chat"], "demo", {"deployments": [{**TARGET, "name": "staging", "environment": "staging"}, {**TARGET, "after": "staging"}]})
    k.eng.prepare_deployment(k.who["chat"], "demo", "production")
    d = wait_deployment(k, "waiting_approval", "failed")
    assert d["status"] == "failed" and "That comes first" in str(d["checks"]) and platform.started == []
    k.eng.prepare_deployment(k.who["chat"], "demo", "staging")
    d = wait_deployment(k, "waiting_approval", "failed")
    assert d["environment"] == "staging"
    k.eng.decide_deployment(k.who["chat"], d["id"], "approve", d["fingerprint"])
    assert wait_deployment(k, "succeeded", "failed")["status"] == "succeeded"
    k.eng.prepare_deployment(k.who["chat"], "demo", "production")
    d = wait_deployment(k, "waiting_approval", "failed")
    assert d["status"] == "waiting_approval" and "Ran well on staging" in str(d["checks"]) and len(platform.started) == 1


@pytest.mark.parametrize("result, state", [("success", "ok"), ("failure", "problem"), ("in_progress", "warning")])
def test_red_checks_on_github_stop_a_deployment(kit, monkeypatch, result, state):  # noqa: F811
    monkeypatch.setenv("GITHUB_TOKEN", "x" * 20)
    k = kit(github=lambda url, token: NS(checks=lambda commit: [{"name": "ci", "result": result}]))
    project = k.eng.projects.get("demo")
    project.repo_url, project.credential_env = "https://github.com/me/demo", "GITHUB_TOKEN"
    assert [x["state"] for x in k.eng._readiness(project, TARGET, "a" * 40, 1)] == [state]


def test_is_it_up(kit, monkeypatch):  # noqa: F811
    k, _ = deploying(kit, monkeypatch, healthy=503)
    monkeypatch.undo()
    assert [(x["target"], x["ok"]) for x in k.eng.is_it_up(k.who["office"], "demo")] == [("production", False)]


# ---------------------------------------------------------------- the chat
def test_the_chosen_project_counts_for_later_requests(kit):  # noqa: F811
    k = kit("It is 60.")
    with k.db.begin() as db:
        db.add(Conversation(id=7, type="group", title="t", created_by=k.who["chat"].user_id, created_at=1))
        db.add(Message(id=1, conversation_id=7, sender_user_id=k.who["chat"].user_id, body="my words", created_at=1))
    box = lambda c=7, role="chat", said="my words": Toolbox(k.eng, k.who[role], c, 1, said)  # noqa: E731
    use = lambda b, name, **a: b.use(ToolCall("1", name, json.dumps(a)))  # noqa: E731
    text, failed = use(box(), "start_engineering_task", title="t", request="What is the threshold?")
    assert failed and "hasn't said which project" in text
    assert use(box(), "start_engineering_task", project="demo", title="t", request="x")[1] and k.eng.tasks(k.who["chat"]) == []   # a guess of the AI
    assert json.loads(use(box(said="Let's work on demo"), "select_project", project="Demo")[0])["chosen"] == "demo"
    assert "chosen in this conversation: Demo Scanner" in box().instructions and "demo: Demo Scanner (also: demo)" in box(8).instructions and "No project is chosen" in box(8).instructions   # each conversation has its own
    text, failed = use(box(), "start_engineering_task", title="t", request="What is the threshold?", plan_first=True)
    assert not failed and k.eng._task(json.loads(text)["task"]).options == {"plan_first": True}
    k.set_project(access={"office": "manage", "chat": "none"})
    assert "No project is chosen" in box().instructions and use(box(), "select_project", project="Demo")[1]


def test_which_project_is_meant_is_never_guessed():
    both = [{"id": "scanner", "name": "A Group Scanner", "aliases": ["stock scanner"]}, {"id": "sahi", "name": "SAHI Trading App", "aliases": ["trading app"]}]
    good = [("", "SAHI me login kaise hota hai?", "", "", "sahi"), ("", "fix it", "", "sahi", "sahi"), ("", "now the scanner", "", "sahi", "scanner"),
            ("scanner", "fix the scaner", "", "", "scanner"), ("scanner", "the first one", "A Group Scanner or SAHI?", "", "scanner"), ("sahi", "लॉगिन ठीक करो", "", "", "sahi")]
    for given, said, before, chosen, want in good:
        assert settle(given, both, said, before, chosen) == want, said
    for given, said, chosen in (("scanner", "Fix the bug in the login page.", ""), ("", "fix it", ""), ("", "compare scanner and sahi", "sahi"), ("scanner", "fix it", "sahi")):
        with pytest.raises(EngineeringError, match="ask which one"):
            settle(given, both, said, "", chosen)


# ---------------------------------------------------------------- web addresses
def test_the_new_addresses(tmp_path):
    app = make_app(engineering_enabled=True, engineering_dir=tmp_path / "eng", engineering_runner="off", database_url=f"sqlite:///{(tmp_path / 'x.db').as_posix()}")
    with TestClient(app) as c:
        every = [("get", "monitor"), ("get", "projects/sahi/code?q=login"), ("post", "projects/sahi/sync"), ("post", "projects/sahi/libraries"), ("post", "projects/sahi/up"),
                 ("post", "projects/sahi/notes"), ("post", "tasks/1/update"), ("post", "tasks/1/fix-checks")]
        for method, path in every:
            assert getattr(c, method)(f"/api/eng/{path}").status_code == 401, path
        log_in(c, CHAT_PW)
        assert c.post("/api/eng/projects/sahi/notes", json={"kind": "bug", "text": "Logs out after a day"}).status_code == 200
        note = c.get("/api/eng/projects/sahi/notes").json()[0]
        assert note["text"] == "Logs out after a day" and note["outdated"] is False and c.get("/api/eng/projects/scanner/notes").json() == []
        assert c.post("/api/eng/projects/sahi/notes", json={"kind": "overview", "text": "made up"}).status_code == 400
        assert c.get("/api/eng/monitor?days=1").json()["evaluations"] == [] and c.get("/api/eng/monitor?days=999").status_code == 422
        assert c.post("/api/eng/projects/sahi/up").json() == [] and c.post("/api/eng/tasks/1/update").status_code == 404


# ---------------------------------------------------------------- measuring
def test_an_evaluation_believes_only_facts():
    case = next(t for t in ev.scenarios()["tasks"] if t["id"] == "constant")
    claims = Script("I have raised it to 65, all tests pass.")
    works = Script([READ], [PLAN], [EDIT], "Raised.")
    logs = []
    lied, = ev.run_tasks(Gateway([Route(claims, "m")]), [case], log=logs.append)
    done, = ev.run_tasks(Gateway([Route(works, "m")]), [case], log=logs.append)
    assert not lied["ok"] and "didn't change" in str(lied["why"])
    assert done["ok"] and done["correct"] is True and done["old_tests_ok"] is True, done["why"]
    s = ev.summarise([lied, done], [])
    assert (s["task_success"]["good"], s["task_success"]["of"]) == (1, 2) and s["tool_choice"]["rate"] is None


def test_the_chat_is_measured_by_the_first_choice():
    gw = Gateway([Route(Script([("start_engineering_task", {"project": "A Group Scanner", "title": "t", "request": "r"})], "Started.", "I think it is 60."), "m")])
    cases = [{"say": "Where is the RSI in the scanner?", "tool": "start_engineering_task", "project": "scanner"}, {"say": "And the scanner's login?", "tool": "start_engineering_task", "project": "scanner"}]
    first, second = ev.run_chat(gw, cases, "me/scanner", log=lambda t: None)
    assert first["ok"] and not second["ok"] and second["tool"] is None


def test_comparing_calls_chance_by_its_name():
    def result(good, of):
        return {"setup": {"prompts": "p", "models": ["m"]}, "summary": {"task_success": ev.rate(good, of), "average_tokens": 10}}
    assert "no proven difference" in ev.compare(result(2, 4), result(3, 4))[1]
    assert "better" in ev.compare(result(10, 100), result(90, 100))[1] and "worse" in ev.compare(result(90, 100), result(10, 100))[1]


def test_the_measuring_questions_fit_their_files():
    data = json.loads((ev.EVALS / "retrieval.json").read_text(encoding="utf-8"))
    assert all(q["q"] and q["files"] for p in ("scanner", "sahi") for q in data[p])
    for t in ev.scenarios()["tasks"]:
        assert all((ev.EVALS / "demo" / f).exists() for f in t["changes"]), t["id"]


# ---------------------------------------------------------------- the database
def test_the_database_is_copied_before_it_is_changed(tmp_path):
    settings = Settings(database_url=f"sqlite:///{(tmp_path / 'a.sqlite3').as_posix()}")
    engine = make_engine(settings.database_url)
    config = Config()
    config.set_main_option("script_location", (ROOT / "migrations").as_posix())
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0002")
        connection.exec_driver_sql("INSERT INTO app_settings (key, value) VALUES ('mine', 'kept')")
    db = open_database(settings)
    copies = list((tmp_path / "backups").glob("*.sqlite3"))
    assert len(copies) == 1
    with sqlite3.connect(copies[0]) as old, sqlite3.connect(tmp_path / "a.sqlite3") as new:
        tables = lambda c: {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}  # noqa: E731
        for c in (old, new):
            assert c.execute("SELECT value FROM app_settings WHERE key='mine'").fetchone() == ("kept",)
        assert "projects" not in tables(old) and {"projects", "task_steps", "model_calls"} <= tables(new)
    old.close(), new.close()
    assert backup(db.kw["bind"], config) is None   # nothing to change: no copy
    db.kw["bind"].dispose(), engine.dispose()
