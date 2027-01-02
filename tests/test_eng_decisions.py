"""Decisions on a task, publishing, cancelling, restarts, limits and rights."""
import json
import threading

import httpx
import pytest

from pa.engineering.errors import Denied, EngineeringError
from pa.engineering.github import GitHub
from pa.llm.types import RateLimited

from eng_kit import EDIT, PLAN, READ, TESTS, git, kit  # noqa: F401


def test_request_changes_reject_and_stale_decisions(kit):  # noqa: F811
    again = ("replace_code", {"path": "backend/strategy.py", "old": "RSI_ENTRY = 65", "new": "RSI_ENTRY = 70"})
    k = kit([READ], [PLAN], [EDIT], "65 it is.", [READ], [again], "70 it is.")
    first = k.wait(k.ask())
    with pytest.raises(EngineeringError, match="write what"):
        k.decide(first, "request_changes")
    k.decide(first, "request_changes", "Make it 70")
    second = k.wait(k.eng._task(first["id"]))
    assert "+RSI_ENTRY = 70" in second["diff"] and "Make it 70" in k.ai.jobs[-1] and "65 it is." in k.ai.jobs[-1]
    with pytest.raises(EngineeringError, match="newest version"):
        k.decide({**second, "approvals": first["approvals"]})
    k.decide(second, "reject", "Not now")
    t = k.eng.task(k.who["chat"], first["id"])
    assert t["status"] == "cancelled" and [a["status"] for a in t["approvals"]] == ["changes_requested", "rejected"]
    with pytest.raises(EngineeringError):
        k.decide(second)


def test_what_changed_after_the_review_is_not_committed(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Done.")
    t = k.wait(k.ask())
    (k.eng.store.task_dir(t["id"]) / "work/backend/strategy.py").write_text("RSI_ENTRY = 1\n")
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]), "completed", "failed")
    assert t["status"] == "failed" and "changed after you saw" in t["error"] and not t["commit"]


def test_push_and_pull_request(kit, tmp_path, monkeypatch):  # noqa: F811
    seen = []

    def api(request):
        seen.append((request.method, request.url.path, json.loads(request.content) if request.content else None))
        pull = {"number": 7, "title": "x", "html_url": "https://github.com/me/demo/pull/7", "head": {"ref": "b", "sha": "s"}, "state": "open"}
        return httpx.Response(200, json=[] if request.method == "GET" else pull)
    k = kit([READ], [PLAN], [EDIT], "Done.", github=lambda url, token: GitHub("https://github.com/me/demo", token, httpx.MockTransport(api)))
    remote = tmp_path / "remote.git"
    git(tmp_path, "clone", "-q", "--bare", str(k.repo), str(remote))
    k.set_project(repo_url=str(remote))
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_" + "a" * 36)
    t = k.wait(k.ask())
    assert "open a pull request into main" in t["approvals"][-1]["summary"]["next"] and not seen   # nothing leaves before the approval
    assert git(remote, "branch", "--list", "agent/*") == ""
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]), "completed", "failed")
    assert t["status"] == "completed" and t["pr_url"].endswith("/pull/7"), t["error"]
    assert t["branch"] in git(remote, "branch", "--list", "agent/*") and "RSI_ENTRY = 60" in git(remote, "show", "main:backend/strategy.py")
    assert seen[-1][0] == "POST" and seen[-1][2]["base"] == "main" and not any("merge" in path for _, path, _ in seen)
    assert "ghp_" not in json.dumps(t)


def test_cancel_while_it_works(kit):  # noqa: F811
    at_it, go = threading.Event(), threading.Event()

    def slow(_):
        at_it.set()
        go.wait(10)
        return [READ]
    k = kit(slow, "never")
    t = k.ask()
    assert at_it.wait(20)
    k.eng.cancel(k.who["chat"], t.id)
    go.set()
    assert k.wait(t)["status"] == "cancelled"
    with pytest.raises(EngineeringError):
        k.eng.cancel(k.who["chat"], t.id)


def test_a_restart_goes_on_where_it_stopped(kit):  # noqa: F811
    at_it, go = threading.Event(), threading.Event()

    def slow(_):
        at_it.set()
        go.wait(10)
        return [TESTS]
    k = kit([READ], [PLAN], [EDIT], slow)
    t = k.ask()
    assert at_it.wait(30)
    threading.Timer(0.3, go.set).start()
    k.eng.close()
    assert k.eng._task(t.id).status == "running"   # as after a crash
    k.ai.answers = ["Finished after the restart."]
    k.eng = k.service()
    k.eng.start()
    t = k.wait(t)
    assert t["status"] == "waiting_approval" and "+RSI_ENTRY = 65" in t["diff"]
    assert "replace_code" in k.ai.jobs[-1] and any("restarted" in e["text"] for e in t["events"])


def test_the_ai_limit_is_waited_for_and_then_told(kit):  # noqa: F811
    k = kit(*[RateLimited("x", 600)] * 9)
    t = k.wait(k.ask())
    assert t["status"] == "failed" and "limit of Pretend AI" in t["error"] and any("Waiting for the AI" in e["text"] for e in t["events"])
    k.gateway.routes[0].resting_until = 0
    k.ai.answers = ["Here is the answer."]
    k.eng.retry(k.who["chat"], t["id"])
    assert k.wait(k.eng._task(t["id"]), "completed")["report"] == "Here is the answer."


def test_one_message_starts_one_task_and_rights_count(kit):  # noqa: F811
    k = kit("a", "b", [READ], [PLAN], "I may only look.")
    with k.db.begin() as s:
        from pa.models import Conversation
        s.add(Conversation(id=5, type="group", title="x", created_by=k.who["chat"].user_id, created_at=1))
    assert k.ask(conversation_id=5, message_id=9).id == k.ask(conversation_id=5, message_id=9).id
    k.wait(k.eng._task(1))
    assert k.said == ["a"] and {e["type"] for e in k.events} == {"task"} and k.events[-1]["task"]["status"] == "completed"
    k.ai.answers.pop(0)
    k.set_project(access={"office": "manage", "chat": "view"})
    t = k.wait(k.ask("change it"))
    assert t["status"] == "completed" and "submit_plan" not in k.ai.tools and k.ai.results[-1].failed
    with pytest.raises(Denied):
        k.eng.projects.change(k.who["chat"], "demo", {"name": "Mine"})
    k.set_project(access={"office": "manage", "chat": "none"})
    for call in (lambda: k.eng.task(k.who["chat"], t["id"]), lambda: k.ask()):
        with pytest.raises(EngineeringError) as e:
            call()
        assert e.value.status == 404
    assert k.eng.tasks(k.who["chat"]) == [] and len(k.eng.tasks(k.who["office"])) == 2
