"""Knows a project's code without reading all of it every time.

One small SQLite file per project, so two projects can never mix. Each version of a file is read once, known by Git's own
id of its content: after a change only the changed files are read again. It holds the functions and classes, imports, API
routes and calls, database models and settings of every file, and its text in pieces for searching.

Searching puts three rankings together: words (SQLite's own full-text search), names, and, only when a local model for it is
set up (embed.py), meaning. A server for vectors isn't needed: a project has some thousand pieces, and comparing a question
with all of them takes a fraction of a second.
"""
from __future__ import annotations

import ast
import json
import logging
import re
import sqlite3
import threading
import warnings
from array import array
from collections import Counter, OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field
from math import sumprod
from pathlib import Path, PurePosixPath
from typing import Any

from .redact import redact
from .workspace import Workspace, secret_file

log = logging.getLogger(__name__)
FORMAT = "3"                      # another number: everything is read again after an update of the app
PIECE, MAX_BYTES = 70, 400_000    # lines in a piece; bigger files are data, not code
CODE = {".py": "python", ".ts": "script", ".tsx": "script", ".js": "script", ".jsx": "script", ".mjs": "script", ".cjs": "script"}
TEXT = {".md", ".css", ".html", ".sql", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".sh", ".service", ".timer", ".conf", ".txt"}
SETTINGS_JSON = re.compile(r"^(package|tsconfig[\w.]*|vercel|components)\.json$")
SKIP = re.compile(r"(?i)(^|/)(node_modules|dist|build|vendor|coverage)/|\.min\.(js|css)$|(^|[.-])lock(\.|$)|lock\.json$|\.lock$")
TEST_FILE = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.py|[^/]+\.(test|spec)\.[jt]sx?)$")
VERBS = {"get", "post", "put", "patch", "delete", "websocket", "head", "options", "api_route"}
STOP = set("""a an and are as at be been but by can could do does for from had has have how i if in into is it its me my of on or our
please should so some such tell that the their them then there these they this to us used uses using was we were what when where
which who why will with would you your code file files function project show explain find change add make work works""".split())

TABLES = """
CREATE TABLE IF NOT EXISTS about(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT, blob TEXT, facts TEXT, UNIQUE(path, blob));
CREATE TABLE IF NOT EXISTS pieces(id INTEGER PRIMARY KEY, file INTEGER, first INTEGER, last INTEGER, name TEXT);
CREATE INDEX IF NOT EXISTS pieces_file ON pieces(file);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(name, path, body, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS vectors(piece INTEGER, model TEXT, v BLOB, PRIMARY KEY(piece, model));
"""


def split_words(text: str) -> list[str]:
    """scanJobManager and scan_job_manager are both: scan job manager."""
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", text)]


def readable(text: str) -> str:
    """The text, with the parts of camelCase names added, so that plain words find them."""
    camel = set(re.findall(r"\b[A-Za-z]*[a-z][A-Z][A-Za-z]*\b", text))
    return text + ("\n" + " ".join(" ".join(split_words(n)) for n in sorted(camel)) if camel else "")


def wanted(path: str) -> bool:
    name, kind = PurePosixPath(path).name, PurePosixPath(path).suffix.lower()
    if SKIP.search(path) or secret_file(path):
        return False
    return kind in CODE or kind in TEXT or bool(SETTINGS_JSON.match(name)) or name in ("Dockerfile", "Makefile", ".env.example")


# ---- reading one file ------------------------------------------------------------------------------------------
@dataclass
class Facts:
    language: str = ""
    lines: int = 0
    symbols: list[dict] = field(default_factory=list)   # name, kind, first, last, about
    imports: list[str] = field(default_factory=list)
    routes: list[dict] = field(default_factory=list)    # method, path, handler, line
    calls: list[dict] = field(default_factory=list)     # path, line: requests to the project's own API
    includes: list[list[str]] = field(default_factory=list)   # [router, prefix] of include_router
    models: list[str] = field(default_factory=list)
    settings: list[str] = field(default_factory=list)   # names of environment variables, never values


def _text(node: ast.AST | None) -> str:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _name(node: ast.AST | None) -> str:
    return f"{_name(node.value)}.{node.attr}" if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def read_python(text: str) -> Facts:
    f = Facts("python")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # e.g. a wrong escape in the project's own code
        tree = ast.parse(text.lstrip("\ufeff"))
    prefixes: dict[str, str] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            f.imports += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            base = "." * n.level + (n.module or "")
            f.imports += [base + ("" if base.endswith(".") else ".") + a.name for a in n.names]
        elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and _name(n.value.func).rsplit(".", 1)[-1] in ("APIRouter", "Blueprint"):
            prefix = next((_text(k.value) for k in n.value.keywords if k.arg in ("prefix", "url_prefix")), "")
            prefixes |= {_name(t): prefix for t in n.targets}
        elif isinstance(n, ast.Call):
            called = _name(n.func)
            if called.endswith("include_router") and n.args:
                f.includes.append([_name(n.args[0]), next((_text(k.value) for k in n.keywords if k.arg == "prefix"), "")])
            elif called in ("os.getenv", "getenv", "os.environ.get", "environ.get") and n.args and _text(n.args[0]):
                f.settings.append(_text(n.args[0]))
        elif isinstance(n, ast.Subscript) and _name(n.value) in ("os.environ", "environ") and _text(n.slice):
            f.settings.append(_text(n.slice))

    def visit(body: list[ast.stmt], owner: str = "") -> None:
        for n in body:
            if isinstance(n, ast.ClassDef):
                bases = [_name(b).rsplit(".", 1)[-1] for b in n.bases]
                table = next((_text(s.value) for s in n.body if isinstance(s, ast.Assign) and any(_name(t) == "__tablename__" for t in s.targets)), "")
                if table or {"SQLModel", "Model"} & set(bases):
                    f.models.append(f"{n.name} ({table})" if table else n.name)
                if "BaseSettings" in bases:
                    f.settings += [_name(s.target).upper() for s in n.body if isinstance(s, ast.AnnAssign) and _name(s.target)]
                add(n, "class", owner)
                visit(n.body, f"{owner}{n.name}.")
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                add(n, "method" if owner else "function", owner)
                for d in n.decorator_list:
                    if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in VERBS and d.args and isinstance(d.args[0], ast.Constant):
                        f.routes.append({"method": d.func.attr.upper(), "path": prefixes.get(_name(d.func.value), "") + _text(d.args[0]),
                                         "router": _name(d.func.value), "handler": f"{owner}{n.name}", "line": n.lineno})
                if n.name in ("create_app", "install", "make_app"):   # routes are often made inside such a function
                    visit(n.body, f"{owner}{n.name}.")
            elif isinstance(n, (ast.Assign, ast.AnnAssign)) and not owner:
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    if _name(t).isupper():
                        f.symbols.append({"name": _name(t), "kind": "constant", "first": n.lineno, "last": n.end_lineno or n.lineno, "about": ""})

    def add(n: Any, kind: str, owner: str) -> None:
        first = min([n.lineno, *(d.lineno for d in n.decorator_list)])
        about = (ast.get_docstring(n) or "").strip().split("\n")[0][:160]
        f.symbols.append({"name": owner + n.name, "kind": kind, "first": first, "last": n.end_lineno or n.lineno, "about": about})

    visit(tree.body)
    return f


SCRIPT_SYMBOL = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:(async\s+)?function\*?\s+(?P<function>[\w$]+)|class\s+(?P<class>[\w$]+)|"
    r"(?:interface|type|enum)\s+(?P<type>[\w$]+)|(?:const|let|var)\s+(?P<value>[\w$]+)(?P<rest>.*))")
SCRIPT_IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)["']([^"'\n]+)["']""")
SCRIPT_CALL = re.compile(r"""[`"'](?:\$\{[\w.]+\})?((?:/v\d+)?/(?:api|ws)(?:/[^`"'\s]*)?)[`"']""")
SCRIPT_ENV = re.compile(r"(?:import\.meta\.env|process\.env)\.([A-Z][A-Z0-9_]+)")


def read_script(text: str) -> Facts:
    """TypeScript and JavaScript, by their usual form: names at the left edge. A real parser would need Node for every file."""
    f, lines = Facts("script"), text.split("\n")
    for i, row in enumerate(lines, 1):
        if m := SCRIPT_SYMBOL.match(row):
            kind = next(k for k in ("function", "class", "type", "value") if m[k])
            name = m[kind]
            if kind == "value":
                kind = "function" if re.search(r"=>|\bfunction\b|forwardRef|memo\(|useCallback", " ".join([m["rest"], *lines[i:i + 3]])) else "constant"
            f.symbols.append({"name": name, "kind": kind, "first": i, "last": len(lines), "about": ""})
        stripped = row.lstrip()
        if not stripped.startswith(("//", "*", "/*")):
            f.calls += [{"path": p, "line": i} for p in SCRIPT_CALL.findall(row)]
    for one, following in zip(f.symbols, f.symbols[1:]):
        one["last"] = max(one["first"], following["first"] - 1)
    for s in f.symbols:   # not the blank lines and comments that belong to what comes next
        while s["last"] > s["first"] and (not lines[s["last"] - 1].strip() or lines[s["last"] - 1].startswith(("//", "/*", " *"))):
            s["last"] -= 1
    f.imports, f.settings = SCRIPT_IMPORT.findall(text), SCRIPT_ENV.findall(text)
    return f


def read_file(path: str, text: str) -> Facts:
    kind = PurePosixPath(path).suffix.lower()
    try:
        f = read_python(text) if kind == ".py" else read_script(text) if kind in CODE else Facts()
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        f = Facts(CODE.get(kind, ""))   # still found by its text
    if PurePosixPath(path).name.startswith(".env"):
        f.settings = re.findall(r"(?m)^\s*#?\s*([A-Z][A-Z0-9_]+)=", text)
    f.lines = text.count("\n") + 1
    f.imports, f.settings = sorted(set(f.imports)), sorted(set(f.settings))
    return f


def pieces(f: Facts, text: str) -> list[tuple[int, int, str]]:
    """(first line, last line, name): whole functions and classes where possible, so that a hit makes sense on its own."""
    total = f.lines
    marks: list[tuple[int, int, str]] = []
    long = {s["name"] for s in f.symbols if s["kind"] == "class" and s["last"] - s["first"] >= PIECE}
    for s in f.symbols:
        owner = s["name"].rpartition(".")[0]
        if s["kind"] == "constant" or s["name"] in long or (owner and owner not in long and s["kind"] == "method"):
            continue
        marks.append((s["first"], s["last"], s["name"]))
    if not f.symbols:   # a document: by its headings
        heads = [(i, m[1]) for i, row in enumerate(text.split("\n"), 1) if (m := re.match(r"#{1,4} +(.+)", row))] if f.language == "" else []
        marks = [(at, (heads[n + 1][0] - 1 if n + 1 < len(heads) else total), name) for n, (at, name) in enumerate(heads)]
    out, at = [], 1
    for first, last, name in sorted(marks):
        if first > at:
            out.append((at, first - 1, ""))
        if last >= at:
            out.append((max(first, at), last, name))
        at = max(at, last + 1)
    if at <= total:
        out.append((at, total, ""))
    cut = []
    for first, last, name in out:
        while last - first >= PIECE + 20:
            cut.append((first, first + PIECE - 1, name))
            first += PIECE - 8   # a little of it twice, so that nothing is torn apart
        cut.append((first, last, name))
    return cut


# ---- the index of all versions ------------------------------------------------------------------------------------
class CodeIndex:
    def __init__(self, root: Path, embedder: Any = None):
        self.root, self.embedder = Path(root), embedder
        self._dbs: dict[str, sqlite3.Connection] = {}
        self._views: OrderedDict[tuple[str, str], View] = OrderedDict()
        self.lock = threading.RLock()

    def db(self, project_id: str) -> sqlite3.Connection:
        with self.lock:
            if project_id not in self._dbs:
                self.root.mkdir(parents=True, exist_ok=True)
                db = sqlite3.connect(self.root / f"{project_id}.sqlite3", check_same_thread=False, timeout=30)
                db.executescript(TABLES)
                known = db.execute("SELECT value FROM about WHERE key='format'").fetchone()
                if known and known[0] != FORMAT:   # everything here can be made again from the repository
                    for table in ("files", "pieces", "words", "vectors"):
                        db.execute(f"DELETE FROM {table}")
                db.execute("INSERT OR REPLACE INTO about VALUES('format', ?)", (FORMAT,))
                db.commit()
                self._dbs[project_id] = db
            return self._dbs[project_id]

    def close(self) -> None:
        with self.lock:
            for db in self._dbs.values():
                db.close()
            self._dbs.clear()
            self._views.clear()

    def view(self, project_id: str, ws: Workspace) -> View:
        """The project as it is in this copy, with the changes made there. Reads only what it hasn't seen before."""
        with self.lock:
            tree = ws.stage()
            if (project_id, tree) in self._views:
                self._views.move_to_end((project_id, tree))
                return self._views[project_id, tree]
            db, files, read = self.db(project_id), {}, 0
            for entry in filter(None, ws.git("ls-files", "-s", "-z").split("\0")):
                about, path = entry.split("\t", 1)
                mode, blob, _ = about.split(" ")
                if mode not in ("100644", "100755") or not wanted(path):
                    continue
                row = db.execute("SELECT id, facts FROM files WHERE path=? AND blob=?", (path, blob)).fetchone()
                if row is None:
                    row = self._read(db, path, blob, ws)
                    read += 1
                if row:
                    files[path] = (row[0], Facts(**json.loads(row[1])))
            total = db.execute("SELECT count(*) FROM files").fetchone()[0]
            if total > 3 * len(files) + 500:
                self._tidy(db, {i for i, _ in files.values()})
            db.commit()
            view = self._views[project_id, tree] = View(self, project_id, tree, files, read)
            while len(self._views) > 6:
                self._views.popitem(last=False)
            return view

    @staticmethod
    def _read(db: sqlite3.Connection, path: str, blob: str, ws: Workspace) -> tuple[int, str] | None:
        full = ws.root / path
        if not full.is_file() or full.stat().st_size > MAX_BYTES:
            return None
        data = full.read_bytes()
        if b"\0" in data[:8000]:
            return None
        text = data.decode("utf-8", "replace").replace("\r\n", "\n")
        facts = read_file(path, text)
        kept = json.dumps(vars(facts))
        file_id = db.execute("INSERT INTO files(path, blob, facts) VALUES(?,?,?)", (path, blob, kept)).lastrowid
        rows = text.split("\n")
        for first, last, name in pieces(facts, text):
            body = "\n".join(rows[first - 1:last]).strip()
            if body:
                piece = db.execute("INSERT INTO pieces(file, first, last, name) VALUES(?,?,?,?)", (file_id, first, last, name)).lastrowid
                db.execute("INSERT INTO words(rowid, name, path, body) VALUES(?,?,?,?)",
                           (piece, readable(name), " ".join([path, *split_words(path)]), readable(redact(body))))
        return file_id, kept

    @staticmethod
    def _tidy(db: sqlite3.Connection, keep: set[int]) -> None:
        for (file_id,) in db.execute("SELECT id FROM files").fetchall():
            if file_id not in keep:
                for (piece,) in db.execute("SELECT id FROM pieces WHERE file=?", (file_id,)).fetchall():
                    db.execute("DELETE FROM words WHERE rowid=?", (piece,))
                    db.execute("DELETE FROM vectors WHERE piece=?", (piece,))
                db.execute("DELETE FROM pieces WHERE file=?", (file_id,))
                db.execute("DELETE FROM files WHERE id=?", (file_id,))


@dataclass(frozen=True)
class Hit:
    path: str
    first: int
    last: int
    name: str
    score: float
    why: str
    piece: int


class View:
    """One state of one project's code."""

    def __init__(self, index: CodeIndex, project_id: str, tree: str, files: dict[str, tuple[int, Facts]], read: int):
        self.index, self.project_id, self.tree, self.read = index, project_id, tree, read
        self.ids = {path: i for path, (i, _) in files.items()}
        self.facts = {path: f for path, (_, f) in files.items()}
        self.paths = {i: path for path, i in self.ids.items()}
        self.uses, self.used_by = self._graph()

    # ---- who uses whom ------------------------------------------------------------------------
    def _graph(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        modules: dict[str, list[str]] = {}
        for path in self.facts:
            if path.endswith(".py"):
                parts = path[:-3].removesuffix("/__init__").split("/")
                for i in range(len(parts)):   # backend/app/core/db.py is app.core.db for a program started in backend/
                    modules.setdefault(".".join(parts[i:]), []).append(path)
        uses: dict[str, set[str]] = {p: set() for p in self.facts}
        for path, f in self.facts.items():
            for name in f.imports:
                target = self._python(path, name, modules) if f.language == "python" else self._script(path, name) if f.language else None
                if target and target != path:
                    uses[path].add(target)
        used_by: dict[str, set[str]] = {p: set() for p in self.facts}
        for path, targets in uses.items():
            for t in targets:
                used_by[t].add(path)
        return uses, used_by

    @staticmethod
    def _python(path: str, name: str, modules: dict[str, list[str]]) -> str | None:
        dots = len(name) - len(name.lstrip("."))
        if dots:
            folder = path.split("/")[:-1]
            folder = folder[:len(folder) - dots + 1]
            name = ".".join([*folder, name[dots:]])
        for candidate in (name, name.rpartition(".")[0]):
            found = modules.get(candidate)
            if found:   # several folders have a module of this name: the nearest one is meant
                near = lambda p: len([1 for a, b in zip(p.split("/"), path.split("/")) if a == b])  # noqa: E731
                best = max(found, key=lambda p: (near(p), -p.count("/")))
                if dots or candidate.count(".") or best.count("/") <= 1 or best.rsplit("/", 1)[0] == path.rpartition("/")[0]:
                    return best
        return None

    def _script(self, path: str, name: str) -> str | None:
        if name.startswith("."):
            parts: list[str] = path.split("/")[:-1]
            for p in name.split("/"):
                if p == "..":
                    parts = parts[:-1]
                elif p != ".":
                    parts.append(p)
            bases = ["/".join(parts)]
        elif name.startswith(("@/", "~/", "src/")) and "/src/" in f"/{path}":
            root = f"/{path}".split("/src/")[0].strip("/")
            bases = ["/".join(filter(None, [root, "src", name.split("/", 1)[1]]))]
        else:
            return None
        for base in bases:
            for end in ("", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx", "/index.js"):
                if base + end in self.facts:
                    return base + end
        return None

    def dependents(self, paths: Iterable[str], depth: int = 3) -> dict[str, int]:
        """Files that use these ones, directly (1) or through others (2, 3)."""
        found: dict[str, int] = {}
        edge = set(paths)
        for level in range(1, depth + 1):
            edge = {u for p in edge for u in self.used_by.get(p, ())} - set(found) - set(paths)
            found |= dict.fromkeys(edge, level)
        return found

    def tests_for(self, paths: Iterable[str]) -> dict[str, str]:
        """test file -> why it fits. Through the API as well: a test of a route uses the file that holds it."""
        paths = list(paths)
        out = {p: "changed itself" for p in paths if TEST_FILE.search(p)}
        for path, level in self.dependents(paths).items():
            if TEST_FILE.search(path) and path not in out:
                out[path] = "uses a changed file" if level == 1 else f"uses a changed file through {level - 1} other{'s' if level > 2 else ''}"
        routes = [(r["path"].split("{")[0].rstrip("/"), p) for p in paths for r in self.facts.get(p, Facts()).routes]
        routes = [(r, p) for r, p in routes if r.count("/") >= 2]
        for test in (t for t in self.facts if routes and TEST_FILE.search(t) and t not in out):
            body = self.text_of(test)
            hit = next((r for r, _ in routes if r in body), "")
            if hit:
                out[test] = f"calls {hit}"
        return out

    def text_of(self, path: str) -> str:
        with self.index.lock:
            return "\n".join(r[0] for r in self.index.db(self.project_id).execute(
                "SELECT body FROM words JOIN pieces ON pieces.id = words.rowid WHERE file=? ORDER BY first", (self.ids[path],)))

    # ---- maps ---------------------------------------------------------------------------------------
    def routes(self) -> list[dict]:
        prefixes: dict[str, str] = {}
        for path, f in self.facts.items():
            for router, prefix in f.includes:
                if prefix:
                    stem = router.split(".")[0]
                    for target in self.uses[path]:
                        if target.rsplit("/", 1)[-1] == f"{stem}.py" or f"{target}".endswith(f"/{stem}/__init__.py"):
                            prefixes[target] = prefix
        out = [{**r, "file": p, "path": prefixes.get(p, "") + r["path"] or "/"} for p, f in self.facts.items() if not TEST_FILE.search(p) for r in f.routes]
        return sorted(out, key=lambda r: (r["path"], r["method"]))

    def api_map(self) -> list[dict]:
        """Every route with the places in the website that ask for it."""
        plain = lambda p: re.sub(r"\$?\{[^}]*\}", "*", p.split("?")[0]).rstrip("/")  # noqa: E731
        calls: dict[str, list[str]] = {}
        for path, f in self.facts.items():
            if not TEST_FILE.search(path):
                for c in f.calls:
                    calls.setdefault(plain(c["path"]), []).append(f"{path}:{c['line']}")
        out = []
        for r in self.routes():
            want = plain(r["path"])
            pattern = re.compile("/".join("[^/]+" if s == "*" else re.escape(s).replace(r"\*", "[^/]+") for s in want.split("/")))
            used = [w for call, where in calls.items() if call == want or (pattern.fullmatch(call) and ("*" in want or "*" in call)) for w in where]
            out.append({**r, "called_from": sorted(set(used))})
        return out

    def find(self, name: str) -> list[dict]:
        """Where something is defined: the exact name first, then names that contain it."""
        low = name.lower().strip().rstrip("()")
        every = [{**s, "path": p} for p, f in self.facts.items() for s in f.symbols]
        last = lambda s: s["name"].rsplit(".", 1)[-1].lower()  # noqa: E731
        exact = [s for s in every if low in (s["name"].lower(), last(s))]
        return exact or sorted((s for s in every if low in s["name"].lower()), key=lambda s: (len(s["name"]), s["path"]))

    def summary(self) -> str:
        """A project in one page, worked out from its files."""
        code = {p: f for p, f in self.facts.items() if f.language}
        tests = [p for p in code if TEST_FILE.search(p)]
        folders = Counter("/".join(p.split("/")[:-1][:3]) or "." for p in code if p not in tests)
        central = sorted((p for p in code if p not in tests), key=lambda p: -len(self.used_by[p]))[:10]
        models = [f"{m} in {p}" for p, f in code.items() if p not in tests for m in f.models]
        routes = self.routes()
        deploy = [p for p in self.facts if p.startswith((".github/workflows/", "deploy/")) or PurePosixPath(p).name in ("Dockerfile", "render.yaml", "vercel.json")]
        names = sorted({s for p, f in self.facts.items() if p not in tests for s in f.settings})
        lines = [f"{len(code)} code files ({sum(f.lines for f in code.values())} lines), {len(tests)} test files, {len(routes)} API routes, {len(models)} database models.",
                 "Modules: " + ", ".join(f"{k} ({n})" for k, n in folders.most_common(14)),
                 "Used by most other files: " + ", ".join(f"{p} ({len(self.used_by[p])})" for p in central if self.used_by[p])]
        if models:
            lines.append("Database models: " + ", ".join(models[:25]))
        if routes:
            groups = Counter("/".join(r["path"].split("/")[:3]) for r in routes)
            lines.append("API: " + ", ".join(f"{k} ({n})" for k, n in groups.most_common(20)))
        if names:
            lines.append("Settings (environment variables): " + ", ".join(names[:40]))
        if deploy:
            lines.append("Build and deployment: " + ", ".join(deploy[:15]))
        return "\n".join(lines)

    # ---- searching ----------------------------------------------------------------------------------------
    def search(self, question: str, count: int = 8, folder: str = "", meaning: bool = True) -> list[Hit]:
        names = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", question)
        words = list(dict.fromkeys(w for n in names for w in [n.lower(), *split_words(n)] if len(w) > 1 and w not in STOP))[:40]
        ranks: list[tuple[str, list[int], float]] = []
        db, mine = self.index.db(self.project_id), set(self.paths)
        with self.index.lock:
            if words:
                ask = " OR ".join(f'"{w}"' for w in words)
                found = db.execute("SELECT words.rowid, pieces.file FROM words JOIN pieces ON pieces.id = words.rowid WHERE words MATCH ? "
                                   "ORDER BY bm25(words, 5.0, 3.0, 1.0) LIMIT 400", (ask,)).fetchall()
                ranks.append(("words", [p for p, f in found if f in mine][:80], 1.0))
            special = [n for n in names if "_" in n or re.search(r"[a-z][A-Z]", n) or n.isupper() and len(n) > 3]
            named = []
            for s in (s for n in special for s in self.find(n)[:6]):
                named += [r[0] for r in db.execute("SELECT id FROM pieces WHERE file=? AND first<=? AND last>=?", (self.ids[s["path"]], s["first"], s["first"]))]
            if named:
                ranks.append(("name", list(dict.fromkeys(named)), 1.5))
            if meaning and (near := self._near(db, question)):
                ranks.append(("meaning", near, 1.0))
            score: Counter = Counter()
            why: dict[int, set[str]] = {}
            for label, order, weight in ranks:   # "reciprocal rank fusion": places count, so unlike scores can be put together
                for place, piece in enumerate(order):
                    score[piece] += weight / (20 + place)
                    why.setdefault(piece, set()).add(label)
            about_tests, about_docs = bool({"test", "tests"} & set(words)), bool({"docs", "documentation", "readme", "guide"} & set(words))
            out: list[Hit] = []
            per_file: Counter = Counter()
            rows = {r[0]: r for p in score for r in db.execute("SELECT id, file, first, last, name FROM pieces WHERE id=?", (p,))}
            for piece in score:
                path = self.paths[rows[piece][1]]
                if TEST_FILE.search(path) and not about_tests:
                    score[piece] *= 0.6
                if not self.facts[path].language and not about_docs:
                    score[piece] *= 0.75
            for piece, value in score.most_common():
                _, file_id, first, last, name = rows[piece]
                path = self.paths[file_id]
                if (folder and folder != "." and not path.startswith(folder.rstrip("/") + "/") and path != folder) or per_file[path] >= 2:
                    continue
                per_file[path] += 1
                out.append(Hit(path, first, last, name, round(value, 4), " and ".join(sorted(why[piece])), piece))
                if len(out) >= count:
                    break
        return out

    def _near(self, db: sqlite3.Connection, question: str) -> list[int]:
        embedder = self.index.embedder
        if embedder is None:
            return []
        known = db.execute("SELECT piece, v, file FROM vectors JOIN pieces ON pieces.id = piece WHERE model=?", (embedder.model,)).fetchall()
        known = [(p, v) for p, v, f in known if f in self.paths]
        asked = embedder.vectors([question], query=True) if known else None
        if not asked:
            return []
        near = [(sumprod(asked[0], array("f", v)), p) for p, v in known]
        return [p for _, p in sorted(near, reverse=True)[:60]]

    def learn(self, limit: int = 400, stopped=lambda: False) -> int:
        """Works out the meaning of pieces that don't have one yet. Slow, so it is done in the background, a part at a time."""
        embedder, done = self.index.embedder, 0
        if embedder is None:
            return 0
        db = self.index.db(self.project_id)
        with self.index.lock:
            todo = [(p, f"{self.paths[f]} {name}\n{body}"[:4000]) for p, f, name, body in db.execute(
                "SELECT pieces.id, file, pieces.name, body FROM pieces JOIN words ON words.rowid = pieces.id WHERE pieces.id NOT IN "
                "(SELECT piece FROM vectors WHERE model=?)", (embedder.model,)) if f in self.paths][:limit]
        for i in range(0, len(todo), 16):
            batch = todo[i:i + 16]
            made = None if stopped() else embedder.vectors([t for _, t in batch])
            if not made:
                break
            with self.index.lock:
                db.executemany("INSERT OR REPLACE INTO vectors VALUES(?,?,?)", [(p, embedder.model, v.tobytes()) for (p, _), v in zip(batch, made)])
                db.commit()
            done += len(batch)
        return done

    def show(self, hits: list[Hit], ws: Workspace, lines: int = 24) -> str:
        out = []
        for h in hits:
            rows = ws.read(h.path).replace("\r\n", "\n").split("\n")[h.first - 1:min(h.last, h.first + lines - 1)]
            cut = f"\n… up to line {h.last}" if h.last - h.first >= lines else ""
            out.append(f"## {h.path}:{h.first}-{h.last} {h.name}\n" + "\n".join(f"{i}| {row[:200]}" for i, row in enumerate(rows, h.first)) + cut)
        return "\n\n".join(out)
