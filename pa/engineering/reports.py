"""Reads what a test program really printed. Nothing is counted that isn't in its output."""
from __future__ import annotations

import re

from .process import Result
from .redact import redact

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
PYTEST = re.compile(r"(?m)^=*\s*((?:\d+ (?:passed|failed|skipped|errors?|xfailed|xpassed|deselected|warnings?|rerun|subtests passed)(?:, )?)+)"
                    r" in ([\d.]+)s")
COUNT = re.compile(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|todo|pending)")


def read_tests(result: Result, component: str, kind: str = "test") -> dict:
    text = ANSI.sub("", result.output)
    counts: dict[str, int] = {}
    framework = ""
    if found := PYTEST.findall(text):
        framework, line = "pytest", found[-1][0]
        counts = {k.rstrip("s") if k.startswith("error") else k: int(n) for n, k in COUNT.findall(line)}
    elif found := re.findall(r"(?m)^\s*Tests:?\s+((?:\d+ \w+(?:,? *\|? *)?)+)(?:\((\d+)\)|(\d+) total)?", text):
        framework, counts = "vitest/jest", {k: int(n) for n, k in COUNT.findall(found[-1][0])}
    elif found := re.search(r"(?m)^Ran (\d+) tests? in", text):
        framework = "unittest"
        bad = {k: int(n) for k, n in re.findall(r"(failures|errors|skipped)=(\d+)", text)}
        counts = {"failed": bad.get("failures", 0), "error": bad.get("errors", 0), "skipped": bad.get("skipped", 0)}
        counts["passed"] = int(found[1]) - sum(counts.values())
    passed = counts.get("passed", 0) + counts.get("xpassed", 0)
    failed = counts.get("failed", 0) + counts.get("error", 0)
    skipped = sum(counts.get(k, 0) for k in ("skipped", "xfailed", "todo", "pending"))
    failures = re.findall(r"(?m)^(?:FAILED|ERROR) (.+)$", text) or re.findall(r"(?m)^\s*(?:FAIL|×)\s+(.+)$", text)
    return {
        "component": component, "kind": kind, "command": " ".join(result.argv[0].replace("\\", "/").split("/")[-1:] + list(result.argv[1:])),
        "framework": framework, "counted": bool(framework), "total": passed + failed + skipped, "passed": passed,
        "failed": failed, "skipped": skipped, "exit_code": result.exit_code, "stopped": result.stopped,
        "seconds": result.seconds, "failures": [redact(f)[:300] for f in dict.fromkeys(failures)][:30],
        # green only if the program itself says so, and for tests only if at least one of them passed
        "ok": result.ok and failed == 0 and (kind != "test" or passed > 0),
        "output": redact(text[-6000:]),
    }


def test_report(tests: list[dict]) -> dict:
    """Everything that was run in a task, put together: the state at the end, and what was red on the way there."""
    last = max((t["edits"] for t in tests), default=0)
    final: dict[tuple, dict] = {}
    for t in tests:
        if t["edits"] == last:
            final[t["component"], t["kind"], t["scope"]] = t
    whole = {c for c, kind, scope in final if kind == "test" and scope == "all"}
    shown = [t for (c, kind, scope), t in final.items() if kind != "test" or scope == "all" or c not in whole]
    ran = [t for t in shown if t["kind"] == "test"]
    regressions = [f for t in ran if not t["ok"] for f in (t["new_failures"] if "new_failures" in t else [] if t.get("failed_before") else t["failures"])]
    return {"runs": len(tests), "ok": bool(ran) and all(t["ok"] for t in shown), "state": "none" if not ran else "green" if all(t["ok"] for t in shown) else
            "red before too" if all(t["ok"] or t.get("failed_before") for t in shown) else "red",
            "passed": sum(t["passed"] for t in ran), "failed": sum(t["failed"] for t in ran), "skipped": sum(t["skipped"] for t in ran),
            "checks": [{"name": f"{t['component']} {t['kind']}", "scope": t["scope"], "ok": t["ok"], "before": bool(t.get("failed_before")), "text": one_line(t)} for t in shown],
            "regressions": regressions[:30], "red_on_the_way": sum(not t["ok"] for t in tests if t["edits"] != last), "seconds": round(sum(t["seconds"] for t in tests), 1)}


def one_line(report: dict) -> str:
    name = f"{report['component']} {report['kind']}"
    if report["stopped"]:
        return f"{name}: stopped ({report['stopped']}) after {report['seconds']}s"
    if report["counted"]:
        return (f"{name}: {report['passed']} passed, {report['failed']} failed, {report['skipped']} skipped "
                f"of {report['total']} in {report['seconds']}s" + ("" if report["ok"] else " (NOT OK)"))
    return f"{name}: {'succeeded' if report['ok'] else 'FAILED'} (exit code {report['exit_code']}) in {report['seconds']}s"
