"""Which programs may be started, and with what. Everything that isn't listed here is refused."""
from __future__ import annotations

import re

from .errors import Denied

SAFE = re.compile(r"[\w@./:=,+\-\[\]* ]{1,300}")     # nothing a shell would understand
PYTHON_MODULES = {"pytest", "unittest", "compileall", "ruff", "mypy", "pyright", "json.tool"}
NODE_TOOLS = {"tsc", "vitest", "jest", "eslint", "oxlint", "prettier", "vite"}
SCRIPTS = re.compile(r"(?i)(test|build|lint|type|check|format)")   # of package.json: never deploy, migrate, release …
BLOCKED_SCRIPTS = re.compile(r"(?i)(deploy|publish|release|migrat|seed|prod|push)")
ALLOWED = ("python -m " + "/".join(sorted(PYTHON_MODULES)) + ", python <script.py> (only in Docker), pip check/list, "
           "npm test, npm run <test/build/lint/typecheck script>, npx " + "/".join(sorted(NODE_TOOLS)) + ", node --check <file>")


def check_arguments(args: list[str]) -> None:
    for a in args:
        value = a.split("=", 1)[-1]
        if not SAFE.fullmatch(a) or ".." in re.split(r"[/=:]", a) or value.startswith("/") or re.match(r"[A-Za-z]:", value):
            raise Denied(f"The argument '{a[:80]}' isn't allowed.")


def normal(argv: list[str]) -> list[str]:
    """The same command in the one form the rest of the code knows."""
    if argv and argv[0] in PYTHON_MODULES:
        return ["python", "-m", *argv]
    if argv and argv[0] == "pip":
        return ["python", "-m", *argv]
    if argv and argv[0] == "python3":
        return ["python", *argv[1:]]
    if argv and argv[0] in NODE_TOOLS:
        return ["npx", "--no-install", *argv]
    if argv and argv[0] == "npx" and argv[1:2] not in (["--no-install"], ["--no"]):
        return ["npx", "--no-install", *argv[1:]]
    return list(argv)


def check_command(argv: list[str], scripts: bool = False) -> list[str]:
    """The command, ready to run, or Denied. scripts: may a .py file be started (only where the sandbox is real)?"""
    argv = normal([str(a) for a in argv])
    if not argv:
        raise Denied("There's no command.")
    check_arguments(argv[1:])
    program, rest = argv[0], argv[1:]
    good = False
    if program == "python" and rest[:1] == ["-m"]:
        good = rest[1:2] != [] and (rest[1] in PYTHON_MODULES or rest[1:3] in (["pip", "check"], ["pip", "list"]))
    elif program == "python" and rest and rest[0].endswith(".py"):
        if not scripts:
            raise Denied("Scripts can be started only inside Docker.")
        good = not BLOCKED_SCRIPTS.search(rest[0])
    elif program == "node":
        good = len(rest) == 2 and rest[0] == "--check"
    elif program == "npm":
        good = rest[:1] == ["test"] or rest == ["ls"] or (
            len(rest) >= 2 and rest[0] == "run" and bool(SCRIPTS.search(rest[1])) and not BLOCKED_SCRIPTS.search(rest[1]))
    elif program == "npx":
        tool, more = rest[1:2], rest[2:3]
        good = bool(tool) and tool[0] in NODE_TOOLS and (tool[0] != "vite" or more == ["build"])
    if not good:
        raise Denied(f"'{' '.join(argv)[:120]}' isn't on the list of allowed commands: {ALLOWED}.")
    return argv


def check_install(argv: list[str]) -> list[str]:
    argv = [str(a) for a in argv]
    check_arguments(argv[1:])
    if argv[:2] not in (["pip", "install"], ["npm", "ci"], ["npm", "install"]):
        raise Denied("Dependencies are installed with 'pip install …', 'npm ci' or 'npm install'.")
    return argv
