"""What the CEO should look at twice. Worked out from the files and the real test results, not by the AI."""
from __future__ import annotations

import re

from .tools import MANIFEST, Context, component_of

AREAS = (
    (r"(^|/)(\.github/|deploy|docker|Dockerfile|render\.ya?ml|vercel\.json|nginx|systemd)", "changes how the project is built or deployed"),
    (r"(^|/)(alembic|migrations?)/", "changes the database's structure"),
    (r"(?i)(order|trade|trading|broker|execution|position|margin|portfolio|strateg|signal|engine|risk)", "touches trading logic"),
    (r"(?i)(auth|login|password|security|permission|session|token)", "touches login or security"),
)
PUSH_TO_DEPLOY = re.compile(r"(?ms)^on:.*?^\s+push:.*?branches:.*?\b(main|master)\b")


def find_risks(c: Context, validation: dict, not_run: str, moved: bool) -> list[dict]:
    out: list[dict] = []
    add = lambda level, text: out.append({"level": level, "text": text})  # noqa: E731
    latest: dict[tuple, dict] = {}
    for t in c.tests:
        if t["edits"] == c.edits:
            latest[t["component"], t["kind"], t["scope"]] = t
    for t in latest.values():
        if not t["ok"]:
            old = t.get("failed_before")
            add("medium" if old else "high", f"{t['component']}: {t['kind']} isn't green" + (
                " (the same tests fail without this change)" if old else ""))
    touched = {k["name"] for f in validation["files"] if (k := component_of(c.project.components, f["path"]))}
    for name in sorted(touched - {t["component"] for t in latest.values() if t["kind"] == "test"}):
        add("high", f"{name}: no tests were run for this change" + (f" ({not_run})" if not_run else ""))
    for e in validation["errors"]:
        add("high", e)
    for pattern, text in AREAS:
        files = [f["path"] for f in validation["files"] if re.search(pattern, f["path"])]
        if files:
            add("high", f"{text[0].upper()}{text[1:]}: {', '.join(files[:5])}")
    manifests = [f["path"] for f in validation["files"] if MANIFEST.search(f["path"]) or f["path"].endswith(("lock", "lock.json"))]
    if manifests:
        add("medium", f"Changes the libraries the project uses: {', '.join(manifests[:5])}")
    for w in validation["warnings"]:
        add("low", w)
    if moved:
        add("medium", f"{c.project.default_branch} has moved on since this work started; the merge may need attention")
    for f in c.ws.files():
        if f.startswith(".github/workflows/") and PUSH_TO_DEPLOY.search(c.ws.read(f)):
            add("medium", f"Merging into {c.project.default_branch} starts {f.rsplit('/', 1)[-1]} by itself")
    return out
