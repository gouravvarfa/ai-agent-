"""Where tests, builds and checks run.

docker  the real sandbox: no network, no access to this computer's files except the task's own copy, limits on memory,
        processors and processes, no privileges. Dependencies are installed beforehand into an image.
local   directly on this computer, for a laptop without Docker. The program gets none of this server's keys and is ended
        with all its children at the time limit, but it is NOT shut in: it could read files and use the network.
        So it has to be switched on by hand, and it never works on a public server.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from .commands import check_command, check_install
from .errors import EngineeringError
from .process import WINDOWS, Result, basic_env, run
from .workspace import Store, Workspace, remove_tree

COMMAND_SECONDS, INSTALL_SECONDS = 600, 1200
MEMORY_MB, CPUS, PROCESSES = 2048, "2", 256
QUIET = {"CI": "1", "NO_COLOR": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1",
         "npm_config_update_notifier": "false", "npm_config_fund": "false", "npm_config_audit": "false"}
DOCKER_MISSING = ("Docker isn't running on this computer, so tests and builds can't run. Install and start Docker Desktop, or "
                  "set ENGINEERING_RUNNER=local in .env to run them directly on this computer (without a real sandbox).")
Cancelled = Callable[[], bool]


def _recipe(component: dict, folder: Path) -> tuple[str, list[str]]:
    """Identifies a set of dependencies: the same files and commands give the same image or folder."""
    h, found = hashlib.sha256(json.dumps([component.get("image"), component.get("install")]).encode()), []
    for name in component.get("manifests", []):
        file = folder / name
        if file.is_file():
            h.update(name.encode() + b"\0" + file.read_bytes() + b"\0")
            found.append(name)
    return h.hexdigest()[:16], found


class Runner:
    name = "off"
    isolated = False

    def problem(self) -> str:
        """Empty: ready to run."""
        return "Running code is switched off on this server (ENGINEERING_RUNNER=off)."

    def execute(self, project_id: str, component: dict, argv: list[str], ws: Workspace, cancelled: Cancelled = lambda: False,
                timeout: float = COMMAND_SECONDS) -> Result:
        problem = self.problem()
        if problem:
            raise EngineeringError(problem)
        argv = check_command(argv, scripts=self.isolated)
        if argv[1:3] == ["-m", "compileall"] and not any(a.startswith("--invalidation-mode") for a in argv):
            # Otherwise Python takes old compiled code for new when a file was changed within the same second and kept its
            # size, and the tests after this build would judge code that isn't there any more.
            argv = [*argv[:3], "--invalidation-mode", "checked-hash", *argv[3:]]
        folder = ws.path(component.get("dir") or ".")
        if not folder.is_dir():
            raise EngineeringError(f"The folder '{component.get('dir')}' doesn't exist in this project.")
        return self._execute(project_id, component, argv, ws, folder, cancelled, timeout)

    def _execute(self, project_id, component, argv, ws, folder, cancelled, timeout) -> Result:
        raise NotImplementedError


class DockerRunner(Runner):
    name, isolated = "docker", True

    def __init__(self, store: Store, start=run):
        self.store, self.start = store, start
        self._checked: tuple[float, str] = (0, "")
        self._lock = threading.Lock()

    def _docker(self, *args: str, timeout: float = 60, **more) -> Result:
        program = shutil.which("docker") or "docker"
        env = basic_env(self.store.home)
        for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "DOCKER_HOST", "DOCKER_CONTEXT"):
            env.pop(name, None)
            if name in os.environ:
                env[name] = os.environ[name]   # the docker program itself needs its own settings; the container gets none
        return self.start([program, *args], self.store.home, env, timeout, **more)

    def problem(self) -> str:
        at, text = self._checked
        if time.monotonic() - at > 30 or not at:
            try:
                text = "" if self._docker("version", "--format", "{{.Server.Version}}", timeout=10).ok else DOCKER_MISSING
            except EngineeringError:
                text = DOCKER_MISSING
            self._checked = (time.monotonic(), text)
        return text

    def image(self, project_id: str, component: dict, folder: Path, cancelled: Cancelled) -> str:
        key, manifests = _recipe(component, folder)
        tag = f"agent-office/{project_id}-{component['name']}:{key}"
        with self._lock:   # one build at a time
            if self._docker("image", "inspect", tag).ok:
                return tag
            where = self.inside(component)
            lines = [f"FROM {component['image']}", "ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1", f"WORKDIR {where}"]
            lines += [f"COPY {json.dumps([name, f'{where}/{name}'])}" for name in manifests]
            lines += [f"RUN {json.dumps(check_install(step))}" for step in component.get("install", [])]
            lines += [f"RUN chmod -R a+rwX {where}"]
            with tempfile.TemporaryDirectory(dir=self.store.home) as context:
                for name in manifests:
                    target = Path(context, name)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(folder / name, target)
                Path(context, "Dockerfile").write_bytes(("\n".join(lines) + "\n").encode())
                built = self._docker("build", "--tag", tag, context, timeout=INSTALL_SECONDS, cancelled=cancelled)
            if not built.ok:
                raise EngineeringError(f"Installing the dependencies of {component['name']} failed:\n{built.output[-2500:]}")
        return tag

    @staticmethod
    def inside(component: dict) -> str:
        folder = (component.get("dir") or ".").strip("./")
        return f"/work/{folder}" if folder else "/work"

    def arguments(self, name: str, tag: str, component: dict, argv: list[str], ws: Workspace) -> list[str]:
        out = ["run", "--rm", "--name", name, "--network", "none", "--memory", f"{MEMORY_MB}m", "--memory-swap",
               f"{MEMORY_MB}m", "--cpus", CPUS, "--pids-limit", str(PROCESSES), "--read-only", "--tmpfs", "/tmp:size=512m",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user",
               "1000:1000" if WINDOWS else f"{os.getuid()}:{os.getgid()}",
               "--mount", f"type=bind,source={ws.root},target=/work", "--workdir", self.inside(component)]
        if component.get("language") == "node":
            out += ["--volume", f"{self.inside(component)}/node_modules"]   # filled from the image, gone afterwards
        for key, value in {"HOME": "/tmp", **QUIET, **component.get("env", {})}.items():
            out += ["--env", f"{key}={value}"]
        return [*out, tag, *argv]

    def _execute(self, project_id, component, argv, ws, folder, cancelled, timeout) -> Result:
        tag = self.image(project_id, component, folder, cancelled)
        name = f"agent-office-{uuid.uuid4().hex[:12]}"
        return self._docker(*self.arguments(name, tag, component, argv, ws), timeout=timeout, cancelled=cancelled,
                            on_stop=lambda: self._docker("kill", name, timeout=20))


class LocalRunner(Runner):
    name = "local"

    def __init__(self, store: Store):
        self.store = store
        self._lock = threading.Lock()

    def problem(self) -> str:
        return ""

    def _env(self, component: dict, *programs: str) -> dict[str, str]:
        system = os.environ.get("SYSTEMROOT", r"C:\Windows")
        usual = [rf"{system}\System32", system] if WINDOWS else ["/usr/local/bin", "/usr/bin", "/bin"]
        folders = [str(Path(p).parent) for p in programs if p]
        return basic_env(self.store.home, os.pathsep.join(dict.fromkeys(folders + usual)), **QUIET, **component.get("env", {}))

    def _python(self, project_id: str, component: dict, folder: Path, cancelled: Cancelled) -> str:
        given = component.get("local_python")
        if given:
            if not Path(given).is_file():
                raise EngineeringError(f"The Python program {given} doesn't exist.")
            return given
        base = getattr(sys, "_base_executable", sys.executable)
        if not component.get("install"):
            return base
        home = self._ready(project_id, component, folder)
        python = home / (r"venv\Scripts\python.exe" if WINDOWS else "venv/bin/python")
        with self._lock:
            if not (home / "ready").exists():
                self._prepare(home, component, folder)
                self._must(run([base, "-m", "venv", str(home / "venv")], home, self._env(component, base), 300, cancelled))
                for step in component["install"]:
                    argv = [str(python), "-m", *check_install(step)]
                    self._must(run(argv, home, self._env(component, str(python)), INSTALL_SECONDS, cancelled))
                (home / "ready").touch()
        return str(python)

    def _node_modules(self, project_id: str, component: dict, folder: Path, npm: str, cancelled: Cancelled) -> None:
        link = folder / "node_modules"
        if link.exists() or not component.get("install"):
            return
        home, node = self._ready(project_id, component, folder), shutil.which("node")
        with self._lock:
            if not (home / "ready").exists():
                self._prepare(home, component, folder)
                env = self._env(component, npm, node)
                # Trust what this computer trusts, like the app itself (net.py): virus scanners put their own certificate
                # in between. Node 22.15 and later can do it; an older one would refuse to start with this option.
                if run([node, "--use-system-ca", "-e", "0"], home, env, 30).ok:
                    env["NODE_OPTIONS"] = "--use-system-ca"
                for step in component["install"]:
                    self._must(run([npm, *check_install(step)[1:]], home, env, INSTALL_SECONDS, cancelled))
                (home / "ready").touch()
        if WINDOWS:
            import _winapi
            _winapi.CreateJunction(str(home / "node_modules"), str(link))
        else:
            link.symlink_to(home / "node_modules", target_is_directory=True)

    def _ready(self, project_id: str, component: dict, folder: Path) -> Path:
        return self.store.root / "env" / f"{project_id}-{component['name']}-{_recipe(component, folder)[0]}"

    @staticmethod
    def _prepare(home: Path, component: dict, folder: Path) -> None:
        remove_tree(home)   # a half-finished installation
        home.mkdir(parents=True)
        for name in _recipe(component, folder)[1]:
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / name, home / name)

    @staticmethod
    def _must(result: Result) -> None:
        if not result.ok:
            raise EngineeringError(f"Installing the dependencies failed ({result.stopped or result.exit_code}):\n{result.output[-2500:]}")

    def _execute(self, project_id, component, argv, ws, folder, cancelled, timeout) -> Result:
        if argv[0] == "python":
            program = self._python(project_id, component, folder, cancelled)
            env = self._env(component, program)
        else:
            program, node = shutil.which(argv[0]), shutil.which("node")
            if not program or not node:
                raise EngineeringError("Node.js isn't installed on this computer.")
            if argv[0] != "node":
                self._node_modules(project_id, component, folder, shutil.which("npm"), cancelled)
            env = self._env(component, program, node)
        return run([program, *argv[1:]], folder, env, timeout, cancelled, memory_mb=MEMORY_MB * 2)


def make_runner(kind: str, store: Store, on_render: bool = False) -> Runner:
    if kind == "docker":
        return DockerRunner(store)
    if kind == "local" and not on_render:
        return LocalRunner(store)
    return Runner()
