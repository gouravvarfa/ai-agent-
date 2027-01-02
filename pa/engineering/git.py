"""Git, called so that nothing inside a repository can make it run anything: no hooks, no filters, no user settings."""
from __future__ import annotations

import base64
import os
import re
import shutil
from pathlib import Path

from .errors import EngineeringError
from .process import WINDOWS, basic_env, run
from .redact import redact

AUTHOR = {"GIT_AUTHOR_NAME": "Isha (AI Developer)", "GIT_AUTHOR_EMAIL": "isha@agent-office.invalid",
          "GIT_COMMITTER_NAME": "Isha (AI Developer)", "GIT_COMMITTER_EMAIL": "isha@agent-office.invalid"}
BRANCH = re.compile(r"(?!.*(?:\.\.|//|@\{|\.lock(?:/|$)))[A-Za-z0-9_][A-Za-z0-9_./+-]{0,150}(?<![./])")
IGNORED = ["__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", "node_modules", ".venv", ".vite", ".coverage",
           "*.pyc", "*.tsbuildinfo.tmp"]


def good_branch(name: str) -> bool:
    return bool(BRANCH.fullmatch(name))


class Git:
    """One repository. git_dir and the files are kept apart, and the files never contain a .git that could be altered."""

    def __init__(self, git_dir: Path, home: Path, work: Path | None = None):
        self.git_dir, self.home, self.work = git_dir, home, work

    def __call__(self, *args: str, timeout: float = 60, token: str = "", stdin: bytes | None = None,
                 ok_codes: tuple[int, ...] = (0,), work: bool = True) -> str:
        program = shutil.which("git")
        if not program:
            raise EngineeringError("Git isn't installed on this computer.")
        nothing = self.home / "nothing"
        nothing.mkdir(parents=True, exist_ok=True)
        ignore = self.home / "ignore"
        if not ignore.exists():
            ignore.write_bytes("\n".join([*IGNORED, ""]).encode())
        settings = {
            "core.hooksPath": str(nothing), "core.fsmonitor": "false", "core.symlinks": "false", "core.longpaths": "true",
            "core.autocrlf": "false", "core.quotePath": "false", "core.excludesFile": str(ignore), "gc.auto": "0",
            "maintenance.auto": "false", "commit.gpgSign": "false", "diff.external": "", "credential.helper": "",
            "submodule.recurse": "false", "diff.ignoreSubmodules": "all", "protocol.allow": "never",
            "protocol.https.allow": "always", "protocol.file.allow": "always"}
        if WINDOWS:
            settings["http.sslBackend"] = "schannel"   # Windows' own list of certificates, as browsers use
        if token:   # through the environment: a command line can be read by other programs
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            settings["http.https://github.com/.extraHeader"] = f"Authorization: Basic {basic}"
        env = basic_env(self.home, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                        GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat", GIT_CONFIG_COUNT=str(len(settings)), **AUTHOR)
        for i, (key, value) in enumerate(settings.items()):
            env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
        argv = [program, f"--git-dir={self.git_dir}"]
        cwd = self.home
        if self.work and work:
            argv.append(f"--work-tree={self.work}")
            cwd = self.work
        result = run([*argv, *args], cwd, env, timeout, stdin=stdin)
        if result.stopped or result.exit_code not in ok_codes:
            why = "took too long" if result.stopped else redact(result.output.strip()[-400:]) or "failed"
            raise EngineeringError(f"git {args[0]}: {why}")
        return result.output

    def has(self, ref: str) -> bool:
        return bool(self("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", ok_codes=(0, 1, 128)).strip()[:40].isalnum())

    def sha(self, ref: str) -> str:
        return self("rev-parse", "--verify", f"{ref}^{{commit}}").strip()

    def contains(self, older: str, newer: str) -> bool:
        """Is `older` part of `newer`'s history?"""
        return self("merge-base", older, newer, ok_codes=(0, 1)).strip() == (older if re.fullmatch(r"[0-9a-f]{40}", older) else self.sha(older))
