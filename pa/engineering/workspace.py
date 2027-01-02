"""Her own copies of the code.

repos/<project>.git   everything known about a project's repository, fetched from GitHub and / or the CEO's own clone
tasks/<id>/work       the files of one task, on a branch of its own
tasks/<id>/git        that branch's Git data, kept outside of the files, so code under test can't touch it

The CEO's own folders are only ever read from, and only what is committed there.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import threading
from pathlib import Path, PurePosixPath

from .errors import Denied, EngineeringError
from .git import Git, good_branch

MAX_FILE = 1_000_000
MAX_DIFF = 400_000
SECRET_FILES = re.compile(r"(?i)^(\.env(\..+)?|.+\.(pem|key|p12|pfx|jks|keystore|sqlite3?|db)|id_(rsa|ed25519|ecdsa|dsa).*|"
                          r"\.?(netrc|npmrc|pypirc|htpasswd)|credentials(\.json)?|secrets?\.(json|ya?ml|toml|ini|env))$")
EXAMPLES = re.compile(r"(?i)\.(example|sample|template|dist)$")
DEPENDENCY_DIRS = {"node_modules", ".venv"}


def secret_file(path: str) -> bool:
    return any(SECRET_FILES.match(part) and not EXAMPLES.search(part) for part in PurePosixPath(path).parts)


def _writable(function, path, _exc) -> None:
    os.chmod(path, stat.S_IWRITE)   # Git's own files are read-only, which Windows won't delete
    function(path)


def remove_tree(path: Path) -> None:
    if os.name == "nt" and not str(path).startswith("\\\\?\\"):
        path = Path(f"\\\\?\\{path.resolve()}")   # npm makes paths longer than the 260 characters Windows allows otherwise
    if not path.exists():
        return
    # a link to shared dependencies goes first: what it points to belongs to other tasks as well
    for folder, names, _ in os.walk(path):
        for name in list(names):
            entry = Path(folder, name)
            if entry.is_symlink() or os.path.isjunction(entry):
                os.unlink(entry)
                names.remove(name)
    shutil.rmtree(path, onexc=_writable)


class Store:
    """The repositories of all projects."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.home = self.root / "home"
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._busy: dict[str, threading.RLock] = {}

    def busy(self, folder: Path) -> threading.RLock:
        """Git's index of one copy may be written by one at a time, also when two colleagues look at the same copy."""
        with self._guard:
            return self._busy.setdefault(str(folder), threading.RLock())

    def lock(self, project_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(project_id, threading.Lock())

    def git(self, project_id: str) -> Git:
        return Git(self.root / "repos" / f"{project_id}.git", self.home)

    def refresh(self, project_id: str, repo_url: str, local_path: str, token: str, branch: str) -> tuple[str, list[str]]:
        """Fetches what is new. Returns the newest commit of the branch and where the code came from."""
        if not good_branch(branch):
            raise EngineeringError(f"'{branch}' isn't a valid branch name.")
        git, sources, problems = self.git(project_id), [], []
        with self.lock(project_id):
            if not (git.git_dir / "HEAD").exists():
                git.git_dir.mkdir(parents=True, exist_ok=True)
                git("init", "--bare", "--quiet")
            if local_path:
                here = Path(local_path)
                if not (here / ".git").exists() and not (here / "HEAD").exists():
                    problems.append(f"There's no Git repository at {local_path}.")
                else:
                    for what, to in (("refs/heads", "local"), ("refs/remotes/origin", "local-origin")):
                        git("fetch", "--quiet", "--no-tags", "--prune", "--no-write-fetch-head", str(here),
                            f"+{what}/*:refs/src/{to}/*", timeout=300)
                    sources.append("local clone")
            if repo_url and (token or not sources):   # without a token only a public repository answers
                try:
                    git("fetch", "--quiet", "--no-tags", "--prune", "--no-write-fetch-head", repo_url,
                        "+refs/heads/*:refs/src/github/*", timeout=300, token=token)
                    sources.insert(0, "GitHub")
                except EngineeringError as exc:
                    problems.append(str(exc) if token else f"GitHub didn't give access to {repo_url} without a token.")
            if not sources:
                raise EngineeringError(" ".join(problems) or "This project has neither a repository address nor a local path yet.")
            found, there = "", dict(reversed(line.split(" ", 1)) for line in git("for-each-ref", "--format=%(objectname) %(refname)", "refs/src").splitlines())
            for commit in (there.get(f"refs/src/{s}/{branch}") for s in ("github", "local-origin", "local")):
                # a later source counts only if it has simply gone further, e.g. commits that aren't pushed yet
                if commit and commit != found and (not found or git.contains(found, commit)):
                    found = commit
            if not found:
                raise EngineeringError(f"The repository has no branch '{branch}'.")
            return found, sources + [f"(problem: {p})" for p in problems]

    def branches(self, project_id: str) -> list[str]:
        out = self.git(project_id)("for-each-ref", "--format=%(refname)", "refs/src", "refs/heads")
        names = {re.sub(r"^refs/(src/[^/]+|heads)/", "", line) for line in out.split()}
        return sorted(names - {"HEAD"})

    def heads(self, project_id: str) -> dict[str, str]:
        """branch -> commit, as the source that counts most has it. Her own branches are left out."""
        lines = self.git(project_id)("for-each-ref", "--format=%(objectname) %(refname)", "refs/src").splitlines()
        out: dict[str, str] = {}
        for source in ("local", "local-origin", "github"):
            for commit, _, ref in (line.partition(" ") for line in lines):
                name = ref.removeprefix(f"refs/src/{source}/")
                if name not in (ref, "HEAD"):
                    out[name] = commit
        return out

    def compare(self, project_id: str, old: str, new: str) -> dict:
        """What others did between two commits."""
        git = self.git(project_id)
        log_lines = git("log", "--max-count=30", "--no-merges", "--format=%h%x09%an%x09%s", f"{old}..{new}").splitlines()
        return {"commits": [dict(zip(("commit", "author", "message"), line.split("\t", 2))) for line in log_lines],
                "count": int(git("rev-list", "--count", f"{old}..{new}").strip() or 0), "rewritten": not git.contains(old, new),
                "files": [f for f in git("diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", old, new).split("\0") if f]}

    def main_copy(self, project_id: str, commit: str) -> Workspace:
        """The main branch to look at, search and index: one copy for each project, moved along with the branch."""
        ws = self.workspace(project_id, f"main-{project_id}")
        with self.busy(ws.folder):
            if not ws.exists:
                ws.create("main", commit)
            elif (ws.folder / "ready").read_text(encoding="utf-8") != commit:
                ws.git("update-ref", "HEAD", commit)
                ws.git("reset", "--hard", "--quiet", timeout=300)
                (ws.folder / "ready").write_text(commit, encoding="utf-8")
        return ws

    # ---- tasks ---------------------------------------------------------------------------
    def task_dir(self, name: int | str) -> Path:
        """A task's number, or a name for a passing copy (12-before, deploy-3)."""
        if not re.fullmatch(r"[a-z0-9-]{1,60}", str(name)):
            raise EngineeringError("This isn't a valid name for a workspace.")
        return self.root / "tasks" / str(name)

    def workspace(self, project_id: str, task_id: int | str) -> Workspace:
        return Workspace(self, project_id, self.task_dir(task_id))

    def discard(self, task_id: int | str) -> None:
        remove_tree(self.task_dir(task_id))


class Workspace:
    def __init__(self, store: Store, project_id: str, folder: Path):
        self.store, self.project_id, self.folder = store, project_id, folder
        self.root = folder / "work"
        self.git = Git(folder / "git", store.home, self.root)
        self._looked: tuple[str, str] | None = None
        self._seen: dict[tuple, object] = {}   # a comparison of two fixed states never changes, and starting Git is slow on Windows

    @property
    def exists(self) -> bool:
        return (self.folder / "ready").exists()

    def create(self, branch: str, base: str) -> None:
        remove_tree(self.folder)
        self.root.mkdir(parents=True)
        self.git.git_dir.mkdir()
        self.git("init", "--quiet")
        objects = self.store.git(self.project_id).git_dir / "objects"
        (self.git.git_dir / "objects" / "info" / "alternates").write_bytes(f"{objects.as_posix()}\n".encode())
        self.git("update-ref", f"refs/heads/{branch}", base)
        self.git("symbolic-ref", "HEAD", f"refs/heads/{branch}")
        self.git("reset", "--hard", "--quiet", timeout=300)
        (self.folder / "ready").write_text(base, encoding="utf-8")

    # ---- paths and files ---------------------------------------------------------------------
    def path(self, name: str, write: bool = False) -> Path:
        """A path inside the workspace, or an error. Checked again after links are followed."""
        name = (name or ".").replace("\\", "/").strip()
        parts = PurePosixPath(name).parts
        if name.startswith("/") or ":" in name or ".." in parts or any(ord(c) < 32 for c in name):
            raise Denied(f"'{name}' is outside of the project.")
        if any(p.rstrip(". ").lower() == ".git" or (p != "." and p != p.rstrip(". ")) for p in parts):
            raise Denied(f"'{name}' can't be used.")
        if secret_file(name):
            raise Denied(f"'{name}' can hold secrets, so it is off limits.")
        if write and DEPENDENCY_DIRS & set(parts):
            raise Denied("Installed dependencies can't be changed.")
        full = self.root.joinpath(*parts)
        if not full.resolve().is_relative_to(self.root.resolve()):
            raise Denied(f"'{name}' leads out of the project.")
        return full

    def name(self, full: Path) -> str:
        return full.relative_to(self.root).as_posix()

    def read(self, name: str) -> str:
        full = self.path(name)
        if not full.is_file():
            raise EngineeringError(f"There's no file '{name}'.", 404)
        if full.stat().st_size > MAX_FILE:
            raise EngineeringError(f"'{name}' is too big to read ({full.stat().st_size // 1024} KB). Use search_code.")
        data = full.read_bytes()
        if b"\0" in data[:8000]:
            raise EngineeringError(f"'{name}' isn't a text file.")
        return data.decode("utf-8", "replace")

    def write(self, name: str, text: str) -> None:
        full = self.path(name, write=True)
        if full.is_file():
            old = full.read_bytes()
            try:
                old.decode("utf-8")
            except UnicodeDecodeError:
                raise EngineeringError(f"'{name}' isn't UTF-8 text; changing it would damage it.") from None
            text = text.replace("\r\n", "\n")
            if b"\r\n" in old:
                text = text.replace("\n", "\r\n")
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(text.encode("utf-8"))

    def fingerprint(self, name: str) -> str:
        full = self.path(name)
        return hashlib.sha256(full.read_bytes()).hexdigest() if full.is_file() else ""

    def files(self, folder: str = ".") -> list[str]:
        """Everything Git knows here or would take, without secrets."""
        self.path(folder)
        out = self.git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--deduplicate", "--", folder)
        return [f for f in sorted(filter(None, out.split("\0"))) if not secret_file(f) and (self.root / f).is_file()]

    # ---- changes --------------------------------------------------------------------------------
    def _no_git_inside(self) -> str:
        """Looks at every file, and returns how they all look from outside: names, sizes and times."""
        look, todo = hashlib.sha256(), [str(self.root)]
        while todo:
            with os.scandir(todo.pop()) as entries:
                for e in sorted(entries, key=lambda e: e.name):
                    if e.name.lower() == ".git":
                        raise EngineeringError("A .git appeared inside the project's files. That isn't allowed; the task can't go on.")
                    if e.is_dir(follow_symlinks=False):
                        if e.name not in DEPENDENCY_DIRS and not e.is_junction():
                            look.update(f"{e.path}\0".encode("utf-8", "surrogatepass"))
                            todo.append(e.path)
                    else:
                        s = os.stat(e.path, follow_symlinks=False)   # not e.stat(): on Windows that may be out of date
                        look.update(f"{e.path}\0{s.st_size}\0{s.st_mtime_ns}\0{s.st_ctime_ns}\0{s.st_mode}\0".encode("utf-8", "surrogatepass"))
        return look.hexdigest()

    def stage(self, sure: bool = False) -> str:
        """Takes in all changes and returns the fingerprint of the result (Git's tree id). Git is asked only when a file looks
        different from last time; sure=True always asks it, and lets it read every file again."""
        with self.store.busy(self.folder):
            look = self._no_git_inside()
            if sure:
                self.git("read-tree", self.git("write-tree").strip())   # forgets sizes and times, which Git would trust too, but not who may be run
            elif self._looked and self._looked[0] == look:
                return self._looked[1]
            self.git("add", "--all", "--", ".", timeout=120)
            tree = self.git("write-tree").strip()
            self._looked = (look, tree)
            return tree

    def restore(self, tree: str) -> None:
        """Puts all files back to a state that stage() returned earlier."""
        with self.store.busy(self.folder):
            self.stage()   # so that Git knows the new files too and takes them away
            self._looked = None
            self.git("read-tree", "--reset", "-u", tree, timeout=120)

    def original(self, base: str, name: str) -> str:
        """A file's text at a commit, or nothing if it wasn't there."""
        self.path(name)
        if not self.git("ls-tree", "--name-only", base, "--", name).strip():
            return ""
        return self.git("show", f"{base}:{name}")

    # ---- other people's changes ------------------------------------------------------------------
    def _mine(self) -> str:
        taken = self.folder / "merge"
        both = ["-p", taken.read_text(encoding="utf-8")] if taken.exists() else []
        return self.git("commit-tree", self.stage(), "-p", "HEAD", *both, "-m", "work in progress").strip()

    def conflicts(self, newest: str) -> list[str]:
        """The files that can't be put together with this commit by themselves. Changes nothing."""
        out = self.git("merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", self._mine(), newest, ok_codes=(0, 1))
        return [f for f in out.split("\0")[1:] if f]

    def take_in(self, newest: str, base: str) -> list[str]:
        """Puts the newest state of the main branch under her work. Returns the files where both changed the same place:
        they have Git's marks in them now and have to be put right."""
        with self.store.busy(self.folder):
            out = self.git("merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", self._mine(), newest, ok_codes=(0, 1)).split("\0")
            if self.git.sha("HEAD") == base:   # nothing committed yet: simply start from the newer commit
                self.git("update-ref", "HEAD", newest)
            else:
                (self.folder / "merge").write_text(newest, encoding="utf-8")   # the next commit joins both histories
            self._looked = None
            self.git("read-tree", "--reset", "-u", out[0], timeout=120)
            return [f for f in out[1:] if f]

    def _once(self, key: tuple, work) -> object:
        if key not in self._seen:
            if len(self._seen) > 20:
                self._seen.clear()
            self._seen[key] = work()
        return self._seen[key]

    def changes(self, base: str) -> list[dict]:
        return [dict(f) for f in self._once(("changes", self.stage(), base), lambda: self._changes(base))]

    def _changes(self, base: str) -> list[dict]:
        numbers = {}
        for line in self.git("diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames", "--numstat", "-z", base).split("\0"):
            if line:
                added, removed, name = line.split("\t", 2)
                numbers[name] = (int(added) if added != "-" else 0, int(removed) if removed != "-" else 0)
        kinds = {"A": "added", "M": "changed", "D": "deleted", "T": "changed"}
        parts = self.git("diff", "--cached", "--no-ext-diff", "--no-renames", "--name-status", "-z", base).split("\0")
        return [{"path": name, "change": kinds.get(kind[:1], "changed"), "added": numbers.get(name, (0, 0))[0],
                 "removed": numbers.get(name, (0, 0))[1]} for kind, name in zip(parts[::2], parts[1::2]) if name]

    def diff(self, base: str, path: str = "") -> str:
        only = ["--", self.name(self.path(path))] if path else []
        text = self._once(("diff", self.stage(), base, path), lambda: self.git(
            "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color", base, *only))
        return text if len(text) <= MAX_DIFF else text[:MAX_DIFF] + "\n… (the diff is longer than can be shown)\n"

    def undo(self, name: str, base: str) -> None:
        """Puts one file back as it was."""
        full = self.path(name, write=True)
        if self.git("ls-tree", "--name-only", base, "--", self.name(full)).strip():
            self._looked = None
            self.git("checkout", "--quiet", base, "--", self.name(full))
        elif full.is_file():
            full.unlink()

    def apply_patch(self, patch: str) -> list[str]:
        data = (patch.replace("\r\n", "\n").rstrip("\n") + "\n").encode()
        listed = self.git("apply", "--numstat", "-z", "-", stdin=data).split("\0")
        names = [line.split("\t", 2)[2] for line in listed if line.count("\t") >= 2]
        if not names:
            raise EngineeringError("The patch doesn't change any file.")
        for name in names:
            self.path(name, write=True)
        if re.search(rb"(?m)^(new file mode|new mode) 1[26]0000|^(rename|copy) (from|to) ", data):
            raise Denied("Links, submodules and renames can't be made with a patch.")
        self.git("apply", "--check", "--whitespace=nowarn", "-", stdin=data)   # conflicts are found before anything changes
        self.git("apply", "--whitespace=nowarn", "-", stdin=data)
        return names

    def commit(self, message: str, expected: str) -> str:
        """Commits exactly the state with this fingerprint, and puts the branch into the project's store as well."""
        if self.stage(sure=True) != expected:
            raise EngineeringError("The files changed after you saw them, so nothing was committed. Please review again.", 409)
        merged = self.folder / "merge"
        if merged.exists():
            commit = self.git("commit-tree", expected, "-p", "HEAD", "-p", merged.read_text(encoding="utf-8"), "-F", "-", stdin=message.encode()).strip()
            self.git("update-ref", "HEAD", commit)
            merged.unlink()
        elif self.git("rev-parse", "HEAD^{tree}").strip() != expected:
            self.git("commit", "--quiet", "--no-verify", "-F", "-", stdin=message.encode())
        branch = self.git("symbolic-ref", "--short", "HEAD").strip()
        store = self.store.git(self.project_id)
        with self.store.lock(self.project_id):
            store("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", str(self.git.git_dir),
                  f"refs/heads/{branch}:refs/heads/{branch}")
        return self.git.sha("HEAD")
