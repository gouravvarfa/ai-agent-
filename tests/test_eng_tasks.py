"""A whole engineering task: request, plan, change, real tests and diff."""
from eng_kit import EDIT, PLAN, READ, TESTS, git, kit  # noqa: F401


def test_from_the_request_to_the_commit(kit):  # noqa: F811
    k = kit([("search_code", {"text": "RSI_ENTRY"})], [READ], [PLAN], [EDIT], [TESTS], "Raised the threshold to 65 in backend/strategy.py.")
    t = k.wait(k.ask(conversation_id=None))
    assert t["status"] == "waiting_approval", t["error"]
    assert t["file_list"] == [{"path": "backend/strategy.py", "change": "changed", "added": 1, "removed": 1}]
    assert "-RSI_ENTRY = 60" in t["diff"] and "+RSI_ENTRY = 65" in t["diff"]
    ran = [x for x in t["tests"] if x["kind"] == "test"]
    assert ran[-1]["passed"] == 2 and ran[-1]["ok"] and ran[-1]["scope"] == "all"
    assert [x["ok"] for x in t["tests"] if x["kind"] == "build"] == [True]   # the app runs the project's build by itself as well
    assert t["test_report"]["state"] == "green" and t["test_report"]["passed"] == 2
    assert [e["text"] for e in t["events"]][:5] == ["Task created", "Project identified: Demo Scanner", "Repository access verified (local clone)",
                                                     "Understanding the request", "Searching the code"]
    assert any("trading logic" in r["text"] for r in t["risks"])
    # nothing of it has reached the CEO's folder, not even a branch
    assert "RSI_ENTRY = 60" in (k.repo / "backend/strategy.py").read_text() and git(k.repo, "branch", "--list").split() == ["*", "main"]
    assert git(k.repo, "status", "--porcelain") == ""
    k.decide(t)
    t = k.wait(t and k.eng._task(t["id"]), "completed", "failed")
    assert t["status"] == "completed" and t["commit"] and not t["pr_url"], t["error"]
    store = k.eng.store.git("demo")
    assert "RSI_ENTRY = 65" in store("show", f"{t['branch']}:backend/strategy.py")
    assert "approved by the CEO" in store("log", "-1", "--format=%B", t["branch"])
    assert [a["status"] for a in t["approvals"]] == ["approved"]
    assert any(n.kind == "change" and "RSI" in n.text for n in k.eng.projects.notes("demo"))
    assert {"task created", "changes: approved"} <= {a["action"] for a in k.eng.audit_log(k.who["office"])}


def test_a_question_changes_nothing(kit):  # noqa: F811
    k = kit([READ], "The entry is above 60: backend/strategy.py line 1.")
    t = k.wait(k.ask("Where is the RSI strategy?"))
    assert t["status"] == "completed" and t["approvals"] == [] and t["diff"] == "" and "line 1" in t["report"]


def test_failing_tests_send_her_back_and_the_fix_is_tested_again(kit):  # noqa: F811
    broken = ("replace_code", {"path": "backend/strategy.py", "old": "rsi > RSI_ENTRY", "new": "rsi < RSI_ENTRY"})
    fixed = ("replace_code", {"path": "backend/strategy.py", "old": "rsi < RSI_ENTRY", "new": "rsi > RSI_ENTRY"})
    k = kit([READ], [PLAN], [EDIT, broken], "All done, all tests pass!", [fixed], "Now it is right.")
    t = k.wait(k.ask())
    assert t["status"] == "waiting_approval" and [x["ok"] for x in t["tests"] if x["scope"] == "all" and x["kind"] == "test"] == [False, True]
    told = k.ai.conversation[-3]["content"] if len(k.ai.conversation) > 3 else str(k.ai.conversation)
    assert "1 failed" in str(k.ai.conversation) or "1 failed" in told
    assert t["report"] == "Now it is right."


def test_red_tests_are_shown_as_red_whatever_she_says(kit):  # noqa: F811
    broken = ("replace_code", {"path": "backend/strategy.py", "old": "rsi > RSI_ENTRY", "new": "rsi < RSI_ENTRY"})
    k = kit([READ], [PLAN], [broken], "All tests pass!", "Really, all tests pass!")
    t = k.wait(k.ask())
    assert t["tests"][-1]["failed"] == 1 and not t["tests"][-1].get("failed_before")
    assert any(r["level"] == "high" and "isn't green" in r["text"] for r in t["risks"])


def test_tests_that_failed_before_are_recognised(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], "Done.", "Done; test_twice failed before as well.")
    (k.repo / "backend/other.py").write_text("def twice(x):\n    return 3 * x\n")
    git(k.repo, "commit", "-qam", "break something else")
    t = k.wait(k.ask())
    report = [x for x in t["tests"] if x["scope"] == "all"][-1]
    assert report["failed"] == 1 and report["failed_before"] is True
    assert any("without this change" in r["text"] and r["level"] == "medium" for r in t["risks"])


def test_without_a_sandbox_nothing_is_claimed(kit):  # noqa: F811
    k = kit([READ], [PLAN], [EDIT], [TESTS], "Changed it. Tests couldn't run.", runner="off")
    t = k.wait(k.ask())
    assert t["status"] == "waiting_approval" and t["tests"] == []
    assert any("no tests were run" in r["text"] for r in t["risks"])
    assert k.ai.results[-1].failed and "switched off" in k.ai.results[-1].content
