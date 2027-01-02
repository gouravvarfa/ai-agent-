"""Plans and parts, the colleagues who look at a change, and what happens when others change the same project."""
import json

import httpx
import pytest

from pa.engineering import team
from pa.engineering.errors import EngineeringError
from pa.engineering.github import GitHub
from pa.llm.types import RateLimited
from pa.models import TaskStep

from eng_kit import EDIT, PLAN, READ, git, kit  # noqa: F401

PARTS = ("split_task", {"summary": "Two changes", "risks": ["The level is used in the tests"], "parts": [
    {"title": "Raise the level", "instructions": "Set RSI_ENTRY to 65", "files": ["backend/strategy.py"]},
    {"title": "Triple instead of twice", "instructions": "Change twice", "files": ["backend/other.py"], "depends_on": [1]}]})
BROKEN = ("replace_code", {"path": "backend/strategy.py", "old": "rsi > RSI_ENTRY", "new": "rsi >= RSI_ENTRY"})
FIXED = ("replace_code", {"path": "backend/strategy.py", "old": "rsi >= RSI_ENTRY", "new": "rsi > RSI_ENTRY"})


def steps(t, kind):
    return [(x["agent"], x["status"]) for x in t["steps"] if x["kind"] == kind]


# ---------------------------------------------------------------- plans
def test_the_plan_is_shown_first_when_asked_for(kit):  # noqa: F811
    k = kit([READ], [PLAN], "Done.", [READ], [EDIT], "Done.")   # "Done." without a changed file isn't believed
    t = k.wait(k.ask(plan_first=True))
    assert t["status"] == "waiting_approval" and t["approvals"][-1]["summary"]["kind"] == "plan" and t["diff"] == "" and t["file_list"] == []
    k.decide(t, note="Mind the tests")
    t = k.wait(k.eng._task(t["id"]))
    assert t["approvals"][-1]["summary"]["kind"] == "changes" and "+RSI_ENTRY = 65" in t["diff"]
    assert "approved by the CEO" in k.ai.jobs[-1] and "Mind the tests" in k.ai.jobs[-1]
    assert [a["status"] for a in t["approvals"]] == ["approved", "pending"]
    k.decide(t)
    assert k.wait(k.eng._task(t["id"]), "completed", "failed")["commit"]


def test_large_work_is_done_in_parts_after_the_plan_is_approved(kit):  # noqa: F811
    more = ("replace_code", {"path": "backend/other.py", "old": "2 * x", "new": "x + x"})
    k = kit([PARTS], [READ], [EDIT], "Part one: 65.", [("read_file", {"path": "backend/other.py"})], [more], "Part two: done.", "Both are done.")
    t = k.wait(k.ask())
    assert t["approvals"][-1]["summary"]["kind"] == "plan" and steps(t, "part") == [("engineer", "pending")] * 2
    assert git(k.repo, "status", "--porcelain") == ""
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]))
    assert t["status"] == "waiting_approval", t["error"]
    assert steps(t, "part") == [("engineer", "done")] * 2 and {f["path"] for f in t["file_list"]} == {"backend/strategy.py", "backend/other.py"}
    assert t["report"] == "Both are done." and "Part one: 65." in k.ai.jobs[-1]
    assert t["test_report"]["state"] == "green" and "split_task" not in k.ai.tools


def test_parts_must_make_sense(kit):  # noqa: F811
    def bad(**change):
        parts = json.loads(json.dumps(PARTS[1]["parts"]))
        parts[1] |= change
        return [("split_task", {**PARTS[1], "parts": parts})]
    k = kit(bad(depends_on=[2]), bad(files=["../x"]), bad(files="x"), [("split_task", {**PARTS[1], "parts": PARTS[1]["parts"][:1]})], [READ], [PLAN], [EDIT], [PARTS], "ok")
    t = k.wait(k.ask())
    told = [r.content for r in k.ai.results if r.failed]
    assert any("before it" in x for x in told) and any("outside" in x for x in told) and any("must be a list" in x for x in told) and any("2 to 8" in x for x in told)
    assert any("comes first" in x for x in told) and t["approvals"][-1]["summary"]["kind"] == "changes"


def test_a_failed_part_is_taken_back_tried_again_and_kept_apart(kit, monkeypatch):  # noqa: F811
    monkeypatch.setattr("pa.engineering.agent.MAX_ROUNDS", 3)
    import pa.engineering.agent as agent
    original = agent.Agent.__init__
    monkeypatch.setattr(agent.Agent, "__init__", lambda self, *a, **more: original(self, *a, **{"rounds": 3, **more}))
    lost = [[READ], [BROKEN], [("list_files", {})]]   # changes something, then never comes to an end
    k = kit([PARTS], *lost, *lost)
    t = k.wait(k.ask())
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]))
    assert t["status"] == "failed" and "Part 1" in t["error"] and "0 of 2" in t["error"]
    assert steps(t, "part") == [("engineer", "failed"), ("engineer", "blocked")]
    ws = k.eng.store.workspace("demo", t["id"])
    assert ws.changes(t["base_commit"]) == []   # nothing half-finished stays behind
    k.ai.answers = [[READ], [EDIT], "One.", "Two: nothing to do.", "All done."]
    k.eng.retry(k.who["chat"], t["id"])
    t = k.wait(k.eng._task(t["id"]))
    assert t["status"] == "waiting_approval" and steps(t, "part") == [("engineer", "done")] * 2, t["error"]


def test_the_ai_s_limit_in_the_middle_costs_no_finished_part(kit):  # noqa: F811
    k = kit([PARTS], [READ], [EDIT], "One.", *[RateLimited("x", 600)] * 9)
    t = k.wait(k.ask())
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]))
    assert t["status"] == "failed" and "limit" in t["error"] and [s for _, s in steps(t, "part")] == ["done", "running"]
    k.gateway.routes[0].resting_until = 0
    k.ai.answers = ["Two.", "All."]
    k.eng.retry(k.who["chat"], t["id"])
    t = k.wait(k.eng._task(t["id"]))
    assert t["status"] == "waiting_approval" and "+RSI_ENTRY = 65" in t["diff"]


# ---------------------------------------------------------------- colleagues
def by_role(**answers):
    """One pretend AI plays everybody: who is asked is seen from the instructions."""
    def play(ai):
        original = ai.ask

        def ask(model, system, conversation, tools, on_text):
            role = next((r for r, c in team.TEAM.items() if c.system == system), "engineer")
            ai.answers = answers.setdefault(role, [])
            asked.append((role, {t["name"] for t in tools}))
            return original(model, system, conversation, tools, on_text)
        ai.ask = ask
    asked = []
    return play, asked


NEW_TEST = ("create_file", {"path": "tests/test_level.py", "content": "from backend.strategy import RSI_ENTRY\n\n\ndef test_level():\n    assert RSI_ENTRY == 65\n"})
FOUND = ("submit_findings", {"summary": "One problem.", "findings": [{"severity": "high", "file": "backend/strategy.py", "line": 5, "problem": "The level itself counts now", "suggestion": "Use >"}]})
NOTHING = ("submit_findings", {"summary": "Looked at the change; nothing to put right.", "findings": []})


def test_colleagues_test_review_and_get_answers(kit):  # noqa: F811
    play, asked = by_role(
        engineer=[[READ], [PLAN], [EDIT, BROKEN], "Raised it.", "Raised it; the old test is right.", "Raised it.", "Raised it.",
                  [FIXED, ("answer_finding", {"id": "F1", "answer": "fixed", "reason": "Back to >"})], "Final report: 65, and above it only."],
        tester=[[("replace_code", {"path": "backend/strategy.py", "old": "a", "new": "b"}), NEW_TEST], "Added one test."],
        reviewer=[[READ], [FOUND], [NOTHING]], security=[[NOTHING]])
    k = kit()
    k.eng.reviews = "full"
    play(k.ai)
    t = k.wait(k.ask())
    assert t["status"] == "waiting_approval", t["error"]
    reviews = {x["agent"]: x for x in t["steps"] if x["kind"] == "review"}
    assert {a: x["status"] for a, x in reviews.items()} == {"tester": "done", "docs": "done", "reviewer": "done", "security": "done"}
    finding = [f for x in t["steps"] for f in x["findings"]]
    assert [(f["status"], f["by"]) for f in finding] == [("confirmed", "reviewer")]   # looked at once more by whoever found it
    assert t["report"].startswith("Final report") and "rsi > RSI_ENTRY" in (k.eng.store.task_dir(t["id"]) / "work/backend/strategy.py").read_text()
    assert {f["path"] for f in t["file_list"]} == {"backend/strategy.py", "tests/test_level.py"} and t["test_report"]["state"] == "green" and t["test_report"]["passed"] == 3
    refused = [x for x in t["tools"] if x["agent"] == "tester" and not x["ok"]]
    assert "isn't yours to change" in refused[0]["result"]   # the tester writes tests, not code
    assert {a["agent"] for a in k.eng.monitor.overview(k.who["office"])["agents"]} == {"developer", "tester", "docs", "reviewer", "security"}
    for role, tools in asked:
        assert ("submit_findings" in tools) == (role in ("reviewer", "security"))
        assert role == "engineer" or not {"submit_plan", "split_task", "delete_file", "apply_patch", "run_command"} & tools
        assert role not in ("reviewer", "security") or not {"create_file", "replace_code", "run_tests"} & tools


def test_fixed_is_not_believed_without_a_change_and_a_missing_review_is_told(kit):  # noqa: F811
    play, _ = by_role(engineer=[[READ], [PLAN], [EDIT], "Raised.", [("answer_finding", {"id": "F1", "answer": "fixed", "reason": "sure"})], "All is fixed!"],
                      tester=["Nothing to add."], docs=["No."], reviewer=[[FOUND]], security=["I like it."] * 9)
    k = kit()
    k.eng.reviews = "full"
    play(k.ai)
    t = k.wait(k.ask())
    risks = [r["text"] for r in t["risks"]]
    assert any("Code review, not put right" in r for r in risks) and any("Security didn't take place" in r for r in risks)
    assert [f["status"] for x in t["steps"] for f in x["findings"]] == ["open"]


def test_findings_about_files_that_do_not_exist_are_refused(kit):  # noqa: F811
    wrong = ("submit_findings", {"summary": "x", "findings": [{"severity": "high", "file": "backend/ghost.py", "problem": "bad"}]})
    play, _ = by_role(engineer=[[READ], [PLAN], [EDIT], "Raised."], tester=["-"], docs=["-"], reviewer=[[wrong], [NOTHING]], security=[[NOTHING]])
    k = kit()
    k.eng.reviews = "full"
    play(k.ai)
    t = k.wait(k.ask())
    assert t["status"] == "waiting_approval" and not [f for x in t["steps"] for f in x["findings"]]
    assert any("no file 'backend/ghost.py'" in x["result"] for x in t["tools"])


def test_who_is_needed_is_decided_from_the_files(kit):  # noqa: F811
    from pa.engineering.tools import Context
    k = kit()
    project = k.eng.projects.get("demo")
    commit, _ = k.eng.projects.refresh(project)
    ws = k.eng.store.workspace("demo", 99)
    ws.create("agent/x", commit)
    c = Context(project, ws, commit, k.eng.projects, "chat", look=lambda: k.eng.index.view("demo", ws))
    need = lambda mode="auto": set(team.needed(c, ws.changes(commit), mode, True))  # noqa: E731
    (ws.root / "README.md").write_bytes(b"# Demo\nhello\n")
    assert need() == set()
    (ws.root / "backend/other.py").write_bytes(b"def twice(x):\n    return x + x\n")
    assert need() == {"tester"} and team.needed(c, ws.changes(commit), "auto", False) == {} and need("off") == set()
    (ws.root / "backend/other.py").write_bytes(b"import os\nimport subprocess\n\nLEVEL = os.environ.get('NEW_SETTING')\n\n\ndef twice(x):\n    subprocess.run(x)\n    return x + x\n")
    assert need() == {"tester", "reviewer", "security"}   # the README was changed too, so nobody is asked for documents
    ws.undo("README.md", commit)
    assert need() == {"tester", "docs", "reviewer", "security"}


def test_a_restart_while_colleagues_look_does_not_repeat_the_work(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Raised.")
    t = k.wait(k.ask())
    k.eng.close()
    with k.db.begin() as s:   # as if the app had ended in the middle of the reviews
        from pa.models import EngineeringTask
        row = s.get(EngineeringTask, t["id"])
        row.status, row.stage = "running", "team"
        s.add(TaskStep(task_id=t["id"], kind="review", agent="security", title="Security", status="running"))
    k.eng = k.service()
    k.ai.answers = []
    asked = len(k.ai.jobs)
    k.eng.start()
    t = k.wait(k.eng._task(t["id"]))
    assert t["status"] == "waiting_approval" and t["report"] == "Raised." and len(k.ai.jobs) == asked   # no AI was needed
    assert steps(t, "review") == [("security", "failed")]


# ---------------------------------------------------------------- other people's changes
def others(k, path, text, message="by somebody else"):
    (k.repo / path).write_bytes(text.encode())
    git(k.repo, "commit", "-qam", message)


def test_other_changes_are_taken_in_without_asking_an_ai(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Raised.")
    t = k.wait(k.ask())
    others(k, "backend/other.py", "def twice(x):\n    return x + x\n")
    asked = len(k.ai.jobs)
    k.eng.bring_up_to_date(k.who["chat"], t["id"])
    new = k.wait(k.eng._task(t["id"]))
    assert new["status"] == "waiting_approval" and new["base_commit"] != t["base_commit"] and len(k.ai.jobs) == asked, new["error"]
    assert [f["path"] for f in new["file_list"]] == ["backend/strategy.py"] and [a["status"] for a in new["approvals"]] == ["withdrawn", "pending"]
    k.decide(new)
    done = k.wait(k.eng._task(t["id"]), "completed", "failed")
    store = k.eng.store.git("demo")
    assert "x + x" in store("show", f"{done['branch']}:backend/other.py") and len(store("log", "--format=%h", done["branch"]).split()) == 3


def test_a_conflict_is_named_and_put_right_by_her(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Raised.")
    t = k.wait(k.ask())
    others(k, "backend/strategy.py", "RSI_ENTRY = 62\n\n\ndef should_buy(rsi):\n    return rsi > RSI_ENTRY\n")
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]), "completed", "failed")
    assert t["status"] == "failed" and "Bring up to date" in t["error"] and not t["commit"]   # never committed over the others' work

    def solve(_):
        text = (k.eng.store.task_dir(t["id"]) / "work/backend/strategy.py").read_text()
        assert "<<<<<<<" in text and "62" in text and "65" in text
        return [READ]
    whole = ("edit_file", {"path": "backend/strategy.py", "start_line": 1, "end_line": 5, "new": "RSI_ENTRY = 65"})
    k.ai.answers = [solve, [whole], "65 stays."]
    k.eng.bring_up_to_date(k.who["chat"], t["id"])
    t = k.wait(k.eng._task(t["id"]))
    assert t["status"] == "waiting_approval" and "-RSI_ENTRY = 62" in t["diff"] and "<<<<" not in t["diff"] and "both sides changed" in k.ai.jobs[-1], t["error"]


def test_a_branch_that_was_pushed_is_joined_not_rewritten(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Raised.")
    t = k.wait(k.ask())
    k.decide(t)
    first = k.wait(k.eng._task(t["id"]), "completed", "failed")
    others(k, "backend/other.py", "def twice(x):\n    return x + x\n")
    k.eng.bring_up_to_date(k.who["chat"], t["id"])
    t = k.wait(k.eng._task(t["id"]), "waiting_approval", "failed")
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]), "completed", "failed")
    store = k.eng.store.git("demo")
    assert t["status"] == "completed" and store.contains(first["commit"], t["commit"]), t["error"]   # so a push needs no force
    assert len(store("log", "-1", "--format=%P", t["commit"]).split()) == 2


def test_syncing_shows_what_others_did(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Raised.")
    p = k.eng.projects.get("demo")
    first = k.eng.watch.project(p)
    assert first["news"] == [] and first["index"]["files"] > 5
    k.eng.projects.remember("demo", "module", "backend/strategy.py decides who buys", files=["backend/strategy.py"])
    k.eng.projects.remember("demo", "convention", "Short names")
    t = k.wait(k.ask())
    others(k, "backend/strategy.py", "RSI_ENTRY = 61\n\n\ndef should_buy(rsi):\n    return rsi > RSI_ENTRY\n", "Level 61")
    git(k.repo, "branch", "idea")
    state = k.eng.watch.project(k.eng.projects.get("demo"))
    changed = next(n for n in state["news"] if n["branch"] == "main")
    assert changed["count"] == 1 and changed["commits"][0]["author"] == "CEO" and changed["files"] == ["backend/strategy.py"]
    assert {(n["branch"], n["what"]) for n in state["news"]} == {("main", "changed"), ("idea", "new branch")}
    notes = {n.text: n.outdated for n in k.eng.projects.notes("demo") if n.kind in ("module", "convention")}
    assert notes == {"backend/strategy.py decides who buys": True, "Short names": False}
    assert "may be outdated" in k.eng.projects.context("demo", "who buys in the strategy")
    assert any("Others have changed backend/strategy.py" in e["text"] for e in k.eng.task(k.who["chat"], t["id"])["events"])
    git(k.repo, "commit", "-q", "--amend", "-m", "Level 61 again")
    assert k.eng.watch.project(k.eng.projects.get("demo"))["news"][0]["what"] == "history rewritten"


def test_the_pull_request_is_watched_to_the_end(kit, tmp_path, monkeypatch):  # noqa: F811
    world = {"state": "open", "merged_at": None, "merge_commit_sha": None, "checks": [], "runs": []}

    def api(request):
        path = request.url.path
        if path.endswith("/check-runs"):
            return httpx.Response(200, json={"check_runs": world["checks"]})
        if path.endswith("/actions/runs"):
            return httpx.Response(200, json={"workflow_runs": world["runs"]})
        if path.endswith("/logs"):
            return httpx.Response(200, text="E   assert 1 == 2")
        pull = {"number": 7, "title": "x", "html_url": "https://github.com/me/demo/pull/7", "head": {"ref": "b", "sha": "s"}, **{k: world[k] for k in ("state", "merged_at", "merge_commit_sha")}}
        return httpx.Response(200, json=[] if path.endswith("/pulls") and request.method == "GET" else pull)
    k = kit([READ], [PLAN], [EDIT], "Done.", github=lambda url, token: GitHub("https://github.com/me/demo", token, httpx.MockTransport(api)))
    remote = tmp_path / "remote.git"
    git(tmp_path, "clone", "-q", "--bare", str(k.repo), str(remote))
    k.set_project(repo_url=str(remote))
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_" + "a" * 36)
    t = k.wait(k.ask())
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]), "completed", "failed")
    look = lambda: (k.eng.watch.pulls(k.eng.projects.get("demo")), k.eng.task(k.who["chat"], t["id"]))[1]  # noqa: E731
    world["checks"] = [{"id": 5, "name": "tests", "status": "in_progress", "conclusion": None}]
    assert look()["ci"]["state"] == "pending"
    world["checks"] = [{"id": 5, "name": "tests", "status": "completed", "conclusion": "failure"}]
    now = look()
    assert now["ci"]["state"] == "failed" and any("Checks failed on pull request #7: tests" in e["text"] for e in now["events"])
    k.ai.answers = ["I looked at it."]
    k.eng.fix_checks(k.who["chat"], t["id"])
    k.wait(k.eng._task(t["id"]), "waiting_approval")
    assert "assert 1 == 2" in k.ai.jobs[-1]
    world |= {"state": "closed", "merged_at": "2027-01-02T00:00:00Z", "merge_commit_sha": "m" * 40, "runs": [{"name": "Deploy", "status": "completed", "conclusion": "success", "html_url": "https://github.com/x"}]}
    now = look()
    assert now["ci"]["pull"] == "merged" and any("After the merge: Deploy success" in e["text"] for e in now["events"])
    asked = []
    monkeypatch.setattr(k.eng.watch, "pull", lambda *a: asked.append(a))
    look()
    assert asked == []   # finished: GitHub isn't asked about it any more


def test_commits_of_others_on_her_branch_are_not_pushed_over(kit, tmp_path, monkeypatch):  # noqa: F811
    again = ("replace_code", {"path": "backend/strategy.py", "old": "RSI_ENTRY = 65", "new": "RSI_ENTRY = 70"})
    answer = {"number": 7, "title": "x", "html_url": "https://github.com/me/demo/pull/7", "head": {"ref": "b", "sha": "s"}, "state": "open"}
    k = kit([READ], [PLAN], [EDIT], "Done.", [READ], [again], "70.", github=lambda url, token: GitHub(
        "https://github.com/me/demo", token, httpx.MockTransport(lambda r: httpx.Response(200, json=[] if r.method == "GET" else answer))))
    remote = tmp_path / "remote.git"
    git(tmp_path, "clone", "-q", "--bare", str(k.repo), str(remote))
    k.set_project(repo_url=str(remote))
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_" + "a" * 36)
    t = k.wait(k.ask())
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]), "completed", "failed")
    git(tmp_path, "clone", "-q", "-b", t["branch"], str(remote), "colleague")
    (tmp_path / "colleague/README.md").write_text("# mine\n")
    git(tmp_path / "colleague", "commit", "-qam", "a colleague's work")
    git(tmp_path / "colleague", "push", "-q")
    k.eng.follow_up(k.who["chat"], t["id"], "Make it 70")
    t = k.wait(k.eng._task(t["id"]), "waiting_approval", "failed")
    k.decide(t)
    t = k.wait(k.eng._task(t["id"]), "completed", "failed")
    assert t["status"] == "failed" and "Somebody else has added commits" in t["error"]
    assert "a colleague's work" in git(remote, "log", "-1", "--format=%s", t["branch"])


def test_rights_for_the_new_buttons(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Done.")
    t = k.wait(k.ask())
    k.set_project(access={"office": "manage", "chat": "view"})
    for call in (lambda: k.eng.bring_up_to_date(k.who["chat"], t["id"]), lambda: k.eng.fix_checks(k.who["chat"], t["id"]), lambda: k.eng.scan_libraries(k.who["chat"], "demo"),
                 lambda: k.eng.projects.note(k.who["chat"], "demo", "bug", "x y z"), lambda: k.eng.is_it_up(k.who["chat"], "demo")):
        with pytest.raises(EngineeringError, match="may not"):
            call()
    with pytest.raises(EngineeringError, match="secret"):
        k.eng.projects.note(k.who["office"], "demo", "bug", 'the password = "hunter2hunter2"')
