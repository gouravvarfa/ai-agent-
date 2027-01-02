"""Isha's engineering tools. Each works on the copy of one task (Context.ws), never on the CEO's folders."""
from __future__ import annotations

import ast
import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from .errors import Denied, EngineeringError, Stopped
from .projects import NOTE_KINDS, Projects, folder_overview
from .index import TEST_FILE, View
from .redact import HIDDEN, has_secret
from .reports import one_line, read_tests
from .toolkit import Param, Registry
from .workspace import Workspace, secret_file

registry = Registry()
S = Param
PATH = S("string", "Path of the file, from the project's root", max_length=400)
CONFIG_FILE = re.compile(r"(^|/)(pytest\.ini|pyproject\.toml|setup\.cfg|tox\.ini|alembic\.ini|package\.json|tsconfig[^/]*\.json|"
                         r"[a-z.]*\.config\.[cm]?[jt]s|Dockerfile[^/]*|docker-compose[^/]*\.ya?ml|render\.yaml|vercel\.json|"
                         r"\.env\.example|Makefile|\.github/workflows/[^/]+)$")
MANIFEST = re.compile(r"(^|/)(requirements[^/]*\.(txt|in)|pyproject\.toml|package\.json)$")


@dataclass
class Context:
    project: Any                                  # the row from the registry
    ws: Workspace
    base: str                                     # the commit the work started from
    projects: Projects
    role: str
    cancelled: Callable[[], bool] = lambda: False
    plan: dict | None = None
    save_plan: Callable[[dict], None] = lambda plan: None
    save_tests: Callable[[list], None] = lambda tests: None
    tests: list[dict] = field(default_factory=list)
    seen: dict[str, str] = field(default_factory=dict)   # file -> fingerprint when she last read or wrote it
    edits: int = 0
    tested_at: int = -1                                  # the number of edits when tests last ran
    task_id: int | None = None
    look: Callable[[], View] | None = None               # the index of her copy as it is now
    only: re.Pattern | None = None                       # a colleague may write only files like these
    ask_plan: bool = False                               # the CEO wants to see the plan before anything changes
    may_split: bool = False
    halt: str = ""                                       # a tool has ended this round: plan / split / findings
    parts: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    report: str = ""
    answers: dict[str, dict] = field(default_factory=dict)

    @property
    def view(self) -> View:
        if self.look is None:
            raise EngineeringError("The index of this project isn't available. Use search_code.")
        return self.look()

    # ---- helpers for the tools that change files ----------------------------------------------
    def before_change(self, path: str, exists: bool) -> str:
        """The file's present text. Refuses to change what wasn't planned for or wasn't read."""
        if self.plan is None:
            raise EngineeringError("Make a plan first (submit_plan): what you will change, in which files, and why.")
        full = self.ws.path(path, write=True)
        name = self.ws.name(full)
        self.allowed(name)
        if not exists:
            if full.exists():
                raise EngineeringError(f"'{name}' exists already. Use replace_code or edit_file.")
            return ""
        text = self.ws.read(name)
        if name not in self.seen:
            raise EngineeringError(f"Read '{name}' first, so that you change what is really there.")
        if self.seen[name] != self.ws.fingerprint(name):
            raise EngineeringError(f"'{name}' has changed since you read it. Read it again first.")
        return text

    def allowed(self, name: str) -> None:
        if self.only is not None and not self.only.search(name):
            raise Denied(f"'{name}' isn't yours to change in this step. Report what you found instead.")

    def save(self, path: str, text: str) -> str:
        if HIDDEN in text:
            raise Denied(f"The new text contains '{HIDDEN}', which would overwrite a real value. Leave that line out of your change.")
        self.ws.write(path, text)
        return self.changed(path)

    def changed(self, path: str) -> str:
        name = self.ws.name(self.ws.path(path))
        self.seen[name] = self.ws.fingerprint(name)
        self.edits += 1
        if self.only is not None and self.plan and name not in self.plan["files"]:   # a colleague's file belongs to the plan as well
            self.plan = {**self.plan, "files": [*self.plan["files"], name]}
        problem = syntax_problem(name, self.ws)
        return f"\nWarning, the file now has an error: {problem}" if problem else ""

    def component(self, name: str) -> dict:
        found = [c for c in self.project.components if not name or c["name"] == name]
        if not found:
            names = ", ".join(c["name"] for c in self.project.components) or "none is set up"
            raise EngineeringError(f"There's no component '{name}'. Components: {names}.")
        return found[0]


def component_of(components: list[dict], path: str) -> dict | None:
    """The component a file belongs to: the one with the longest matching folder."""
    fits = [c for c in components if c["dir"] == "." or path.startswith(c["dir"].rstrip("/") + "/")]
    return max(fits, key=lambda c: 0 if c["dir"] == "." else len(c["dir"]), default=None)


def syntax_problem(path: str, ws: Workspace) -> str:
    """For the kinds of files that can be checked without starting anything."""
    kind = PurePosixPath(path).suffix
    if kind not in (".py", ".json", ".toml") or not ws.path(path).is_file():
        return ""
    try:
        text = ws.read(path)
        if kind == ".py":
            ast.parse(text.lstrip("\ufeff"))
        elif kind == ".toml":
            tomllib.loads(text)
        elif not PurePosixPath(path).name.startswith("tsconfig"):   # those may have comments
            json.loads(text)
    except SyntaxError as exc:
        return f"{path}, line {exc.lineno}: {exc.msg}"
    except (ValueError, RecursionError, MemoryError) as exc:
        return f"{path}: {str(exc)[:200]}"
    return ""


def numbered(text: str, start: int = 1) -> str:
    return "\n".join(f"{i}| {line}" for i, line in enumerate(text.split("\n"), start))


# ---- looking at projects -------------------------------------------------------------------
@registry.tool("list_projects", "All software projects you may see, with their ids.")
def list_projects(c: Context) -> str:
    return "\n".join(f"- {p.id}: {p.name} ({p.status}). {p.description}" for p in c.projects.all(c.role))


@registry.tool("get_project_info", "This project's technology, components, test and build commands, and what is remembered about it.")
def get_project_info(c: Context) -> str:
    p = c.project
    return json.dumps({
        "id": p.id, "name": p.name, "description": p.description, "type": p.type, "repository": p.repo_url,
        "default_branch": p.default_branch, "backend": p.backend, "frontend": p.frontend, "database": p.database,
        "components": [{"name": k["name"], "folder": k["dir"], "commands": k["commands"]} for k in p.components],
        "deployment_targets": [d["name"] for d in p.deployments],
        "notes": [f"[{n.kind}{', may be outdated' if n.outdated else ''}] {n.text[:400]}" for n in c.projects.notes(p.id) if n.kind != "overview"][:30]}, ensure_ascii=False, indent=1)


@registry.tool("list_files", "Files in a folder (with everything below it).", phase="Analysing the codebase",
               folder=S("string", "Folder from the project's root; leave out for the whole project", False, max_length=400),
               contains=S("string", "Only paths that contain this text", False, max_length=100))
def list_files(c: Context, folder: str = ".", contains: str = "") -> str:
    files = [f for f in c.ws.files(folder) if contains.lower() in f.lower()]
    more = f"\n… and {len(files) - 300} more; name a folder or use contains" if len(files) > 300 else ""
    return "\n".join(files[:300]) + more if files else "No files found."


@registry.tool("read_file", "A text file with line numbers. Long files come in parts of 400 lines.", phase="Analysing the codebase",
               path=PATH, start_line=S("integer", "First line (default 1)", False), end_line=S("integer", "Last line", False))
def read_file(c: Context, path: str, start_line: int = 1, end_line: int = 0) -> str:
    lines = c.ws.read(path).replace("\r\n", "\n").split("\n")
    c.seen[c.ws.name(c.ws.path(path))] = c.ws.fingerprint(path)
    start = max(1, start_line)
    end = min(len(lines), end_line or start + 399, start + 399)
    more = f"\n(lines {start}-{end} of {len(lines)})" if start > 1 or end < len(lines) else ""
    return numbered("\n".join(lines[start - 1:end]), start) + more


@registry.tool("search_code", "Finds text in all files of the project. Gives path:line:text.", phase="Searching the code",
               text=S("string", "What to look for", max_length=300),
               regex=S("boolean", "The text is a regular expression (POSIX extended)", False),
               folder=S("string", "Only in this folder or file", False, max_length=400))
def search_code(c: Context, text: str, regex: bool = False, folder: str = ".") -> str:
    c.ws.path(folder)
    out = c.ws.git("grep", "-n", "-I", "-i", "--untracked", "--max-count=30", "-E" if regex else "-F", "-e", text, "--", folder,
                   ok_codes=(0, 1), timeout=30)
    lines = [line[:260] for line in out.splitlines() if not secret_file(line.split(":", 1)[0])]
    if not lines:
        return "Nothing found."
    return "\n".join(lines[:100]) + (f"\n… {len(lines) - 100} more matches; search more precisely" if len(lines) > 100 else "")


@registry.tool("find_code", "Finds the code that fits a question in everyday words, best first. The quickest way to the right place: start with it.",
               phase="Searching the code", question=S("string", "What you are looking for, in English words or names", max_length=500),
               folder=S("string", "Only in this folder", False, max_length=400), count=S("integer", "How many places (default 6, at most 12)", False))
def find_code(c: Context, question: str, folder: str = "", count: int = 6) -> str:
    view = c.view
    hits = view.search(question, max(1, min(count, 12)), folder)
    return view.show(hits, c.ws) or "Nothing fits. Try other words, or search_code for an exact text."


@registry.tool("inspect_code", "About a function, class or file: where it is, who uses it, what it uses, its API routes and its tests. Look here before changing something.",
               phase="Analysing the codebase", name=S("string", "Path of a file, or the name of a function or class", max_length=400))
def inspect_code(c: Context, name: str) -> str:
    view, out = c.view, []
    if name in view.facts:
        f, show = view.facts[name], lambda paths: ", ".join(sorted(paths)[:25]) + (f" and {len(paths) - 25} more" if len(paths) > 25 else "") or "none"
        out.append(f"{name}: {f.lines} lines\nDefines: " + ("; ".join(f"{s['name']} ({s['kind']}, {s['first']}-{s['last']})" + (f" {s['about']}" if s["about"] else "")
                                                                 for s in f.symbols[:60]) or "nothing"))
        out.append(f"Uses: {show(view.uses[name])}\nUsed by: {show(view.used_by[name])}")
        indirect = {p for p, level in view.dependents([name]).items() if level > 1}
        out.append(f"Used by others through these: {show(indirect)}")
        routes = [r for r in view.api_map() if r["file"] == name]
        if routes:
            out.append("API routes:\n" + "\n".join(f"- {r['method']} {r['path']} -> {r['handler']} (line {r['line']}), asked for in: {', '.join(r['called_from'][:5]) or 'no place found'}" for r in routes))
        out.append("Tests: " + ("; ".join(f"{t} ({why})" for t, why in sorted(view.tests_for([name]).items())[:20]) or "none found"))
        return "\n\n".join(out)
    found = view.find(name)
    if not found:
        raise EngineeringError(f"'{name}' isn't defined in this project. Try find_code or search_code.")
    for s in found[:8]:
        out.append(f"{s['name']} ({s['kind']}) in {s['path']}:{s['first']}-{s['last']}" + (f": {s['about']}" if s["about"] else ""))
    short = found[0]["name"].rsplit(".", 1)[-1]
    used = [line[:200] for line in c.ws.git("grep", "-n", "-I", "-w", "--untracked", "--max-count=8", "-F", "-e", short, "--", ".", ok_codes=(0, 1), timeout=30).splitlines()
            if line.split(":", 1)[0] in view.facts]
    return "\n".join(out) + f"\n\nWhere '{short}' appears:\n" + "\n".join(used[:50])


ROUTES = r"@[A-Za-z_]+\.(get|post|put|patch|delete|websocket)\("
TABLES = r"(__tablename__ *=|class [A-Za-z_]+\((Base|SQLModel|db\.Model|models\.Model)[,)])"


@registry.tool("get_project_structure", "Overview of the project: a summary, its folders, API routes, the API with its callers in the website, database models or test files.",
               phase="Analysing the codebase",
               part=S("string", "What to show (default folders)", False, ("summary", "folders", "routes", "api", "models", "tests")))
def get_project_structure(c: Context, part: str = "folders") -> str:
    if part == "folders":
        return folder_overview(c.ws.files())
    if part == "summary":
        return c.view.summary()
    if part == "api":
        return "\n".join(f"{r['method']} {r['path']} ({r['file']}:{r['line']}) <- {', '.join(r['called_from'][:3]) or 'no caller found'}" for r in c.view.api_map()) or "No API routes found."
    if part == "tests":
        return "\n".join(f for f in c.ws.files() if TEST_FILE.search(f)) or "There are no test files."
    return search_code(c, ROUTES if part == "routes" else TABLES, True)


@registry.tool("inspect_dependencies", "The libraries this project uses, from its requirements and package files.")
def inspect_dependencies(c: Context) -> str:
    out = []
    for f in (f for f in c.ws.files() if MANIFEST.search(f)):
        text = c.ws.read(f)
        if f.endswith("package.json"):
            try:
                data = json.loads(text)
                text = json.dumps({k: data[k] for k in ("scripts", "dependencies", "devDependencies") if k in data}, indent=1)
            except ValueError:
                pass
        out.append(f"## {f}\n{text[:3000]}")
    return "\n\n".join(out) or "No dependency files found."


@registry.tool("inspect_project_config", "Which configuration files exist and which commands are set up for tests and builds.")
def inspect_project_config(c: Context) -> str:
    files = [f for f in c.ws.files() if CONFIG_FILE.search(f)]
    commands = {k["name"]: {n: " ".join(v) for n, v in k["commands"].items() if v} for k in c.project.components}
    return "Configuration files (read_file shows one):\n" + "\n".join(files) + "\n\nCommands:\n" + json.dumps(commands, indent=1)


@registry.tool("inspect_git_status", "Your branch, where it started, and the files you have changed so far.")
def inspect_git_status(c: Context) -> str:
    branch = c.ws.git("symbolic-ref", "--short", "HEAD").strip()
    changes = c.ws.changes(c.base)
    listed = "\n".join(f"- {f['change']}: {f['path']} (+{f['added']} -{f['removed']})" for f in changes) or "- nothing changed"
    return f"Branch {branch}, started from {c.project.default_branch} at {c.base[:10]}\n{listed}"


@registry.tool("inspect_recent_commits", "The latest commits, of the whole project or of one file.",
               path=S("string", "Only commits that touched this file", False, max_length=400),
               count=S("integer", "How many (at most 50)", False))
def inspect_recent_commits(c: Context, path: str = "", count: int = 15) -> str:
    only = ["--", c.ws.name(c.ws.path(path))] if path else []
    return c.ws.git("log", f"--max-count={min(max(count, 1), 50)}", "--date=short", "--format=%h %ad %an: %s", "HEAD", *only) or "No commits."


@registry.tool("inspect_branches", "The repository's branches, and its open pull requests when GitHub is connected.")
def inspect_branches(c: Context) -> str:
    out = "Branches:\n" + "\n".join(c.projects.store.branches(c.project.id))
    if c.projects.view(c.project, c.role)["token_set"]:
        pulls = c.projects.github(c.project).pulls()
        out += "\n\nOpen pull requests:\n" + ("\n".join(f"#{p['number']} {p['title']} ({p['branch']})" for p in pulls) or "none")
    return out


# ---- planning and remembering ------------------------------------------------------------------
@registry.tool("submit_plan", "Your plan, before you change anything. Call it again when the plan changes.", level="run", phase="Preparing the plan",
               summary=S("string", "What will be different afterwards, in one or two sentences", max_length=1000),
               steps=S("array", "The steps, in order"),
               files=S("array", "The files you expect to change or create"))
def submit_plan(c: Context, summary: str, steps: list[str], files: list[str]) -> str:
    c.plan = {"summary": summary, "steps": steps, "files": [c.ws.name(c.ws.path(f, write=True)) for f in files]}
    c.save_plan(c.plan)
    if c.ask_plan:
        c.halt = "plan"
        return "The plan goes to the CEO now. You go on after the decision."
    return "The plan is saved. Go on."


PART = {"title": ("string", "A short title", True), "instructions": ("string", "Exactly what to do in this part, understandable on its own", True),
        "files": ("[string]", "Files this part will change or create", True), "depends_on": ("[integer]", "Numbers of parts that must be done before (the first part is 1)", False),
        "priority": ("integer", "Higher goes first among parts that are ready", False)}


@registry.tool("split_task", "Only for LARGE work (several modules, or many files): divides it into 2 to 8 parts that are done one after the other, each with a fresh mind. "
               "Call it instead of submit_plan, after looking around and before changing anything. The CEO sees and approves the parts first.",
               level="run", phase="Preparing the plan", summary=S("string", "What will be different afterwards, in one to three sentences", max_length=1500),
               risks=S("array", "What could break, and how it is prevented"), parts=S("array", "The parts", items=PART))
def split_task(c: Context, summary: str, risks: list[str], parts: list[dict]) -> str:
    if not c.may_split:
        raise EngineeringError("This work is divided already, or too far along to be. Use submit_plan.")
    if c.ws.changes(c.base):
        raise EngineeringError("Something is changed already; dividing comes first.")
    c.parts = check_parts(c, parts)
    c.plan = {"summary": summary, "steps": [p["title"] for p in c.parts], "files": sorted({f for p in c.parts for f in p["files"]}), "risks": risks}
    c.save_plan(c.plan)
    c.halt = "split"
    return "The parts go to the CEO now."


def check_parts(c: Context, parts: list[dict]) -> list[dict]:
    if not 2 <= len(parts) <= 8:
        raise EngineeringError("Divide it into 2 to 8 parts; smaller work doesn't need to be divided.")
    out = []
    for number, p in enumerate(parts, 1):
        needs = sorted(set(p.get("depends_on") or []))
        if any(n < 1 or n >= number for n in needs):   # only earlier ones: so there can't be a circle
            raise EngineeringError(f"Part {number} can only depend on parts before it. Put them into a fitting order.")
        out.append({"number": number, "title": p["title"].strip()[:200], "instructions": p["instructions"].strip()[:6000], "depends_on": needs,
                    "files": [c.ws.name(c.ws.path(f, write=True)) for f in p["files"]], "priority": max(-9, min(p.get("priority") or 0, 9))})
    return out


# ---- what colleagues say about a change, and her answers (team.py) ---------------------------------------------------
FINDING = {"severity": ("string", "high: wrong or dangerous; medium: should be fixed; low: a hint", True), "file": ("string", "Path of the file", True),
           "line": ("integer", "Line in the new version", False), "problem": ("string", "What is wrong and when it shows", True),
           "suggestion": ("string", "How to put it right", False)}


@registry.tool("submit_findings", "Ends your review. An empty list means: you looked and found nothing that needs a change.", phase="Writing down the findings",
               summary=S("string", "What you looked at and the result, in one or two sentences", max_length=1000), findings=S("array", "Real problems of this change only", items=FINDING))
def submit_findings(c: Context, summary: str, findings: list[dict]) -> str:
    known = set(c.ws.files()) | {f["path"] for f in c.ws.changes(c.base)}
    for f in findings:
        f["severity"] = f["severity"].strip().lower()
        if f["severity"] not in ("high", "medium", "low"):
            raise EngineeringError("The severity is high, medium or low.")
        if f["file"] not in known:
            raise EngineeringError(f"There's no file '{f['file']}'. Report only what you have seen in the code.")
    if len(findings) > 12:
        raise EngineeringError("At most 12 findings: choose those that matter.")
    c.findings, c.report, c.halt = findings, summary, "findings"
    return "Thank you."


@registry.tool("answer_finding", "Your answer to a colleague's finding, after checking it in the real code and, if it is right, putting it right.", level="run", phase="Answering the findings",
               id=S("string", "The finding's number, e.g. F2", max_length=10), answer=S("string", "fixed: it was right and is put right now; not_valid: it is wrong or doesn't belong here", enum=("fixed", "not_valid")),
               reason=S("string", "What you changed, or why it isn't a problem", max_length=800))
def answer_finding(c: Context, id: str, answer: str, reason: str) -> str:  # noqa: A002
    if id not in {f["id"] for f in c.findings}:
        raise EngineeringError(f"There's no finding {id}. Known: {', '.join(f['id'] for f in c.findings) or 'none'}.")
    c.answers[id] = {"answer": answer, "reason": reason, "edits": c.edits}
    return "Noted."


@registry.tool("remember", "Keeps a lasting fact about this project for later tasks. Never secrets, never guesses.", level="run",
               kind=S("string", "What kind of fact", enum=NOTE_KINDS), text=S("string", "The fact, in one or two sentences", max_length=600))
def remember(c: Context, kind: str, text: str) -> str:
    about = [f for f in c.ws.files() if f in text or ("/" in f and len(f.rsplit("/", 1)[-1]) > 7 and f.rsplit("/", 1)[-1] in text)][:10]
    c.projects.remember(c.project.id, kind, text, c.task_id, c.base, about)
    return "Noted."


# ---- changing her copy ----------------------------------------------------------------------------
@registry.tool("create_file", "Makes a new file.", level="run", phase="Editing the code", path=PATH,
               content=S("string", "The whole content", max_length=100_000))
def create_file(c: Context, path: str, content: str) -> str:
    c.before_change(path, exists=False)
    return f"Created {path}." + c.save(path, content)


@registry.tool("replace_code", "Replaces an exact piece of a file. The best way to make a small change.", level="run", phase="Editing the code",
               path=PATH, old=S("string", "The exact present text, without line numbers, long enough to be unique"),
               new=S("string", "The text to put there"),
               count=S("integer", "How many places must match (default 1)", False))
def replace_code(c: Context, path: str, old: str, new: str, count: int = 1) -> str:
    text = c.before_change(path, exists=True).replace("\r\n", "\n")
    old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    if HIDDEN in old:
        raise EngineeringError("That piece contains a hidden secret. Choose a piece without it.")
    found = text.count(old) if old else 0
    if found != count:
        raise EngineeringError(f"The old text was found {found} times in {path}, not {count}. Nothing was changed. "
                               "Copy it exactly (spaces too), or make it longer so that it is unique.")
    if old == new:
        raise EngineeringError("Old and new text are the same.")
    return f"Changed {path} in {count} place{'s' if count > 1 else ''}." + c.save(path, text.replace(old, new))


@registry.tool("edit_file", "Replaces whole lines of a file you have just read, by their numbers.", level="run", phase="Editing the code",
               path=PATH, start_line=S("integer", "First line to replace"), end_line=S("integer", "Last line to replace; start_line - 1 inserts before start_line"),
               new=S("string", "The new lines, without numbers; empty deletes them"))
def edit_file(c: Context, path: str, start_line: int, end_line: int, new: str) -> str:
    lines = c.before_change(path, exists=True).replace("\r\n", "\n").split("\n")
    if not (1 <= start_line <= len(lines) + 1 and start_line - 1 <= end_line <= len(lines)):
        raise EngineeringError(f"{path} has {len(lines)} lines; these numbers don't fit.")
    fresh = new.replace("\r\n", "\n").removesuffix("\n").split("\n") if new else []
    warning = c.save(path, "\n".join(lines[:start_line - 1] + fresh + lines[end_line:]))
    after = c.ws.read(path).replace("\r\n", "\n").split("\n")
    low = max(0, start_line - 4)
    return f"Changed {path}. It now reads:\n{numbered(chr(10).join(after[low:start_line + len(fresh) + 3]), low + 1)}{warning}"


@registry.tool("delete_file", "Deletes a file you have read.", level="run", phase="Editing the code", path=PATH)
def delete_file(c: Context, path: str) -> str:
    c.before_change(path, exists=True)
    if TEST_FILE.search(path) and path not in (c.plan or {}).get("files", []):
        raise Denied("A test file can be deleted only when the plan names it.")
    c.ws.path(path, write=True).unlink()
    c.edits += 1
    return f"Deleted {path}."


@registry.tool("apply_patch", "Applies a unified diff (git format). It is checked first; when it doesn't fit, nothing changes.", level="run",
               phase="Editing the code", patch=S("string", "The diff", max_length=100_000))
def apply_patch(c: Context, patch: str) -> str:
    if c.plan is None:
        raise EngineeringError("Make a plan first (submit_plan).")
    if HIDDEN in patch:
        raise Denied(f"The patch contains '{HIDDEN}'.")
    for touched in re.findall(r"(?m)^(?:---|\+\+\+) (?:[ab]/)?([^\t\n]+)", patch):
        if touched != "/dev/null":
            c.allowed(touched)
    names = c.ws.apply_patch(patch)
    return f"Changed {', '.join(names)}." + "".join([c.changed(n) for n in names])


@registry.tool("undo_file", "Puts a file back as it was before this task.", level="run", phase="Editing the code", path=PATH)
def undo_file(c: Context, path: str) -> str:
    c.allowed(c.ws.name(c.ws.path(path)))
    c.ws.undo(path, c.base)
    c.changed(path)
    return f"{path} is as it was."


# ---- checking ---------------------------------------------------------------------------------------
@registry.tool("generate_diff", "The exact difference between the original and your copy.", phase="Generating the diff",
               path=S("string", "Only this file", False, max_length=400))
def generate_diff(c: Context, path: str = "") -> str:
    return c.ws.diff(c.base, path) or "Nothing is changed."


LEFTOVER = re.compile(r"\bbreakpoint\(\)|\bpdb\.set_trace|^\+\s*debugger;?\s*$|\bconsole\.(log|debug)\(|^\+\s*except\s*:|\b(TODO|FIXME|XXX)\b")


def validate(c: Context) -> dict:
    """What can be said about the changes without running them."""
    changes, errors, warnings = c.ws.changes(c.base), [], []
    planned = set((c.plan or {}).get("files", []))
    for f in changes:
        path = f["path"]
        if secret_file(path):
            errors.append(f"{path}: files for secrets must not be part of a change")
        if path not in planned:
            warnings.append(f"{path} was changed but isn't in the plan")
        if f["change"] == "deleted":
            warnings.append(f"{path} is deleted")
            continue
        if problem := syntax_problem(path, c.ws):
            errors.append(problem)
        if f["removed"] > 60 and f["removed"] > 3 * f["added"]:
            warnings.append(f"{path} loses {f['removed']} lines")
    path = ""
    for line in c.ws.diff(c.base).splitlines():
        if line.startswith("+++ "):
            path = line[4:].removeprefix("b/")
        elif line.startswith("+"):
            if re.match(r"\+(<{7} |>{7} |={7}$)", line):
                errors.append(f"{path}: a merge marker was left in")
            if has_secret(line[1:]):
                warnings.append(f"{path}: a new line looks like it contains a secret")
            if LEFTOVER.search(line) and not TEST_FILE.search(path) and not path.endswith((".md", ".txt")):
                warnings.append(f"{path}: looks like a leftover of trying things out: {line[1:].strip()[:80]}")
    return {"files": changes, "errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings))}


@registry.tool("validate_changes", "Checks your changes: syntax, files outside of the plan, leftovers, secrets.", phase="Checking the changes")
def validate_changes(c: Context) -> str:
    v = validate(c)
    if not v["files"]:
        return "Nothing is changed."
    return "\n".join([f"{len(v['files'])} files changed.", *[f"ERROR: {e}" for e in v["errors"]], *[f"Note: {w}" for w in v["warnings"]]]
                     + ([] if v["errors"] else ["No errors found (this doesn't replace the tests)."]))


def relevant_tests(c: Context, component: dict) -> list[str]:
    """Test files that fit the changes: by who uses whom when the index is there, otherwise by the names they mention."""
    python = component["language"] == "python"
    if c.look is not None:
        fits = c.view.tests_for([f["path"] for f in c.ws.changes(c.base)])
        found = sorted(t for t in fits if t.endswith(".py") == python and component_of(c.project.components, t) == component and (c.ws.root / t).is_file())
        if found:
            return found if len(found) <= 40 else []   # nearly everything uses it: then run everything
    tests = [f for f in c.ws.files() if TEST_FILE.search(f) and component_of(c.project.components, f) == component]
    tests = [f for f in tests if f.endswith(".py") == python]
    chosen: set[str] = set()
    for change in c.ws.changes(c.base):
        path = change["path"]
        if path in tests:
            chosen.add(path)
            continue
        stem = PurePosixPath(path).name.split(".")[0]
        if stem in ("__init__", "index") or len(stem) < 3:
            continue
        chosen |= {t for t in tests if re.search(rf"\b{re.escape(stem)}\b", c.ws.read(t))}
    return sorted(chosen)


def run_kind(c: Context, component: dict, kind: str, paths: list[str] | None = None) -> dict:
    """Runs one of the project's own commands and keeps the real result."""
    argv = list(component["commands"].get(kind) or [])
    if not argv:
        raise EngineeringError(f"No {kind} command is set for {component['name']}.")
    prefix = "" if component["dir"] == "." else component["dir"].rstrip("/") + "/"
    inside = []
    for p in paths or []:
        name = c.ws.name(c.ws.path(p.split("::")[0]))
        if not (c.ws.root / name).exists() or not name.startswith(prefix):
            raise EngineeringError(f"'{p}' isn't in the component {component['name']}.")
        inside.append(name.removeprefix(prefix) + p[len(p.split("::")[0]):])
    if inside:
        argv += (["--"] if argv[0] == "npm" else []) + inside
    result = c.projects.runner.execute(c.project.id, component, argv, c.ws, c.cancelled)
    if result.stopped == "cancelled":
        raise Stopped("Cancelled.")
    report = read_tests(result, component["name"], kind)
    report["scope"] = "chosen" if inside else "all"
    report["edits"] = c.edits
    c.tests.append(report)
    if kind == "test":
        c.tested_at = c.edits
    c.save_tests(c.tests)
    return report


def told(report: dict) -> str:
    """For the model: the numbers, and the output only when it helps."""
    return one_line(report) + ("" if report["ok"] and report["kind"] == "test" else "\n" + report["output"])


COMPONENT = S("string", "Name of the component, e.g. backend (default: the first one)", False, max_length=40)


@registry.tool("run_tests", "Runs the project's real tests in the sandbox. Without paths: those that fit your changes, or all.", level="run",
               phase="Running tests", component=COMPONENT, all=S("boolean", "Run the whole test suite", False),
               paths=S("array", "Only these test files", False))
def run_tests(c: Context, component: str = "", all: bool = False, paths: list[str] | None = None) -> str:  # noqa: A002
    k = c.component(component)
    return told(run_kind(c, k, "test", None if all else paths or relevant_tests(c, k)))


@registry.tool("run_check", "Runs the project's build, lint or typecheck command in the sandbox.", level="run", phase="Running checks",
               kind=S("string", "Which one", enum=("build", "lint", "typecheck")), component=COMPONENT)
def run_check(c: Context, kind: str, component: str = "") -> str:
    return told(run_kind(c, c.component(component), kind))


@registry.tool("run_command", "Runs another allowed command in the sandbox, without a shell. Example: [\"python\", \"-m\", \"pytest\", \"tests/test_a.py\", \"-x\"].",
               level="run", phase="Running a command", command=S("array", "Program and arguments"), component=COMPONENT)
def run_command(c: Context, command: list[str], component: str = "") -> str:
    k = c.component(component)
    result = c.projects.runner.execute(c.project.id, k, command, c.ws, c.cancelled)
    if result.stopped == "cancelled":
        raise Stopped("Cancelled.")
    how = f"stopped ({result.stopped})" if result.stopped else f"exit code {result.exit_code}"
    return f"{how}, {result.seconds}s\n{result.output[-10_000:]}"
