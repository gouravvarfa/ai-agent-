"""A pretend AI that follows a script, a real little Git repository, and the real engineering service between them."""
import atexit
import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pa import registry as agents
from pa.auth import Identity
from pa.config import Settings
from pa.db import database_url, make_engine, open_database
from pa.engineering.github import GitHub
from pa.engineering.runner import Runner, make_runner
from pa.engineering.service import Engineering
from pa.llm.gateway import Gateway, Route
from pa.llm.types import ToolCall, Turn
from pa.models import AccessRole, Project, User

POSTGRES = os.environ.get("TEST_DATABASE_URL", "")   # an empty database only for tests: everything in it is deleted

FILES = {
    "README.md": "# Demo\n",
    ".gitignore": "__pycache__/\n.env\n",
    "backend/strategy.py": "RSI_ENTRY = 60\n\n\ndef should_buy(rsi):\n    return rsi > RSI_ENTRY\n",
    "backend/other.py": "def twice(x):\n    return 2 * x\n",
    "backend/config.py": 'API_KEY = "supersecretvalue123"\nLIMIT = 5\n',
    "tests/test_strategy.py": "from backend.strategy import RSI_ENTRY, should_buy\n\n\ndef test_buy():\n    assert should_buy(RSI_ENTRY + 1)\n"
                              "    assert not should_buy(RSI_ENTRY)\n",
    "tests/test_other.py": "from backend.other import twice\n\n\ndef test_twice():\n    assert twice(2) == 4\n",
    "pytest.ini": "[pytest]\npythonpath = .\n",
    "requirements.txt": "pytest\n",
}


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=CEO", "-c", "user.email=c@x.invalid", "-c", "core.autocrlf=false", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


def make_repo(folder, files=FILES):
    folder.mkdir(parents=True)
    git(folder, "init", "-q", "-b", "main")
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(text.encode())
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "first")
    (folder / ".env").write_text("SECRET_KEY=topsecret\n")   # not committed: must never be seen
    return folder


class Script:
    """Each entry is one answer: text, or a list of (tool, arguments). A function gets the conversation so far."""
    name, label, context_chars, work_chars = "pretend", "Pretend AI", 24_000, 50_000

    def __init__(self, *answers):
        self.answers, self.jobs, self.results, self.tools, self.n = list(answers), [], [], [], 0

    def begin(self, messages):
        self.jobs.append(messages[-1]["content"])
        return list(messages)

    def ask(self, model, system, conversation, tools, on_text):
        self.tools = [t["name"] for t in tools]
        self.conversation = conversation
        answer = self.answers.pop(0) if self.answers else "Nothing more to say."
        if callable(answer):
            answer = answer(conversation)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, str):
            return Turn(text=answer)
        self.n += 1
        return Turn(calls=[ToolCall(f"c{self.n}-{i}", name, args if isinstance(args, str) else json.dumps(args)) for i, (name, args) in enumerate(answer)], raw={})

    def extend(self, conversation, turn, results):
        conversation.append({"role": "assistant", "content": "(tools)"})
        conversation.append({"role": "user", "content": "\n".join(r.content for r in results)})
        self.results += [r for r in results if r.call.id not in {x.call.id for x in self.results}]

    def models(self):
        return {"m"}


def demo_project(repo, **more):
    return {"id": "demo", "name": "Demo Scanner", "aliases": ["demo"], "local_path": str(repo), "components": [
        {"name": "backend", "dir": ".", "language": "python", "image": "python:3.13-slim", "manifests": ["requirements.txt"], "local_python": sys.executable,
         "commands": {"test": ["python", "-m", "pytest", "-q"], "build": ["python", "-m", "compileall", "-q", "backend"]}}], **more}


@functools.cache
def migrated():
    """An empty database with all tables, made once for each run of the tests."""
    folder = tempfile.mkdtemp(prefix="eng-kit-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    db = open_database(Settings(database_url=f"sqlite:///{Path(folder, 'empty.sqlite3').as_posix()}"))
    db.kw["bind"].dispose()
    return Path(folder, "empty.sqlite3")


class Kit:
    def __init__(self, tmp, *answers, runner="local", github=GitHub, adapters=None, **project):
        self.tmp, self.repo = tmp, make_repo(tmp / "ceo" / "demo")
        self.ai = Script(*answers)
        self.settings = Settings(database_url=f"sqlite:///{(tmp / 'db.sqlite3').as_posix()}", engineering_dir=tmp / "eng", engineering_runner=runner)
        if POSTGRES:   # the same tests on the other database (see .github/workflows/tests.yml)
            self.settings = replace(self.settings, database_url=POSTGRES)
            engine = make_engine(database_url(self.settings))
            with engine.begin() as connection:
                connection.exec_driver_sql("DROP SCHEMA public CASCADE")
                connection.exec_driver_sql("CREATE SCHEMA public")
            engine.dispose()
        else:
            shutil.copyfile(migrated(), tmp / "db.sqlite3")
        self.db = open_database(self.settings)
        with self.db.begin() as s:
            agents.sync(s, "Owner")
        with self.db() as s:
            self.who = {code: Identity(code, s.query(User).join(AccessRole).filter(AccessRole.code == code).one().id) for code in ("office", "chat")}
        self.events, self.said = [], []
        chat = NS(publish=lambda c, e: self.events.append(e), agent_says=lambda c, a, text: self.said.append(text))
        self.gateway = Gateway([Route(self.ai, "m")], sleep=lambda s: None)
        self.github, self.adapters, self.chat = github, adapters, chat
        self.eng = self.service()
        self.eng.projects.seed([demo_project(self.repo, **project)])

    def service(self):
        return Engineering(self.db, self.gateway, self.settings, self.chat, NS(set_busy=lambda *a: None), github=self.github, adapters=self.adapters,
                           pauses=(0.01,))

    def ask(self, text="Change the RSI entry threshold from 60 to 65", role="chat", **more):
        return self.eng.create(self.who[role], "demo", text, **more)

    def wait(self, task, *states, seconds=120):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            t = self.eng._task(task.id)   # only the one row: reading everything again and again slows down what is being waited for
            if t.status in (states or ("waiting_approval", "completed", "failed", "cancelled")):
                return self.eng.task(self.who["office"], task.id)
            time.sleep(0.05)
        pytest.fail(f"still {t.status}: {t.phase}")

    def decide(self, t, decision="approve", note="", role="chat"):
        return self.eng.decide(self.who[role], t["id"], decision, t["approvals"][-1]["fingerprint"], note)

    def set_project(self, **values):
        with self.db.begin() as s:
            p = s.get(Project, "demo")
            for k, v in values.items():
                setattr(p, k, v)


PLAN = ("submit_plan", {"summary": "Raise the RSI entry threshold to 65", "steps": ["Change the constant"], "files": ["backend/strategy.py"]})
READ = ("read_file", {"path": "backend/strategy.py"})
EDIT = ("replace_code", {"path": "backend/strategy.py", "old": "RSI_ENTRY = 60", "new": "RSI_ENTRY = 65"})
TESTS = ("run_tests", {"all": True})


class NoRunner(Runner):
    pass


__all__ = ["make_runner", "NoRunner"]


@pytest.fixture
def kit(tmp_path):
    made = []

    def make(*answers, **options):
        made.append(Kit(tmp_path, *answers, **options))
        return made[-1]
    yield make
    for k in made:
        k.eng.close()
        k.db.kw["bind"].dispose()
