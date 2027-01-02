"""The tool machinery and every single tool, on a real little repository."""
import json
import os

import pytest

from pa.engineering.workspace import Store, remove_tree
from pa.engineering.errors import Denied, EngineeringError, Stopped
from pa.engineering.redact import HIDDEN, redact
from pa.engineering.toolkit import Executor, Param, Registry
from pa.engineering.tools import Context, registry, validate

from eng_kit import git, kit, make_repo  # noqa: F401


@pytest.fixture
def work(kit):  # noqa: F811
    k = kit()
    project = k.eng.projects.get("demo")
    base, _ = k.eng.projects.refresh(project)
    ws = k.eng.store.workspace("demo", 1)
    ws.create("agent/1-x", base)
    c = Context(project, ws, base, k.eng.projects, "chat", plan={"summary": "", "steps": [], "files": ["backend/strategy.py"]})
    log = []
    ex = Executor(registry, c, {"view", "run"}, lambda *a: log.append(a))

    def use(name, **args):
        return ex.use(name, json.dumps(args))
    use.c, use.ex, use.log, use.kit = c, ex, log, k
    return use


def good(answer):
    assert answer[1] is False, answer[0]
    return answer[0]


def bad(answer):
    assert answer[1] is True, answer[0]
    return answer[0]


def test_looking(work):
    assert "demo: Demo Scanner (active)" in good(work("list_projects"))
    assert json.loads(good(work("get_project_info")))["components"][0]["name"] == "backend"
    assert "backend/strategy.py" in good(work("list_files", folder="backend")) and ".env" not in good(work("list_files")).split()
    assert good(work("read_file", path="backend/strategy.py")).startswith("1| RSI_ENTRY = 60")
    assert good(work("search_code", text="rsi_entry", folder="backend")).splitlines()[0] == "backend/strategy.py:1:RSI_ENTRY = 60"
    assert "def should_buy" in good(work("search_code", text="def [a-z]+_buy", regex=True)) and good(work("search_code", text="nowhere")) == "Nothing found."
    assert "backend/ (3 files)" in good(work("get_project_structure")) and "tests/test_other.py" in good(work("get_project_structure", part="tests"))
    assert "pytest" in good(work("inspect_dependencies")) and "pytest.ini" in good(work("inspect_project_config"))
    assert "nothing changed" in good(work("inspect_git_status")) and "CEO: first" in good(work("inspect_recent_commits"))
    assert "main" in good(work("inspect_branches"))


def test_changing(work):
    work.c.plan = None
    assert "plan first" in bad(work("create_file", path="a.py", content="x = 1\n"))
    good(work("submit_plan", summary="s", steps=["1"], files=["a.py"]))
    good(work("create_file", path="a.py", content="x = 1\n"))
    assert "exists already" in bad(work("create_file", path="a.py", content=""))
    strategy = "backend/strategy.py"
    assert "Read 'backend/strategy.py' first" in bad(work("replace_code", path=strategy, old="60", new="65"))
    good(work("read_file", path=strategy))
    assert "found 0 times" in bad(work("replace_code", path=strategy, old="nope", new="x"))
    assert "found 2 times" in bad(work("replace_code", path=strategy, old="rsi", new="x"))
    good(work("replace_code", path=strategy, old="= 60", new="= 65"))
    assert "1| RSI_ENTRY = 65\n2| EXIT = 40\n" in good(work("edit_file", path=strategy, start_line=2, end_line=1, new="EXIT = 40"))
    (work.c.ws.root / strategy).write_text("changed = 'by someone else'\n")
    assert "has changed since you read it" in bad(work("edit_file", path=strategy, start_line=1, end_line=1, new="x"))
    good(work("undo_file", path=strategy))
    assert "now has an error" in good(work("edit_file", path=strategy, start_line=1, end_line=1, new="def ("))
    assert any("strategy.py, line 1" in e for e in validate(work.c)["errors"])
    good(work("undo_file", path=strategy))
    good(work("read_file", path="README.md"))
    good(work("delete_file", path="README.md"))
    v = validate(work.c)
    assert {f["path"]: f["change"] for f in v["files"]} == {"a.py": "added", "README.md": "deleted"}
    assert any("isn't in the plan" in w for w in v["warnings"])
    assert "deleted file" in good(work("generate_diff"))


def test_patches(work):
    patch = "--- a/backend/strategy.py\n+++ b/backend/strategy.py\n@@ -1,3 +1,3 @@\n-RSI_ENTRY = 60\n+RSI_ENTRY = 65\n \n \n"
    assert "Changed backend/strategy.py" in good(work("apply_patch", patch=patch))
    bad(work("apply_patch", patch=patch))   # it doesn't fit any more
    assert (work.c.ws.root / "backend/strategy.py").read_text().startswith("RSI_ENTRY = 65")
    for target in ("../evil.py", ".git/hooks/x", ".env"):
        bad(work("apply_patch", patch=f"--- /dev/null\n+++ b/{target}\n@@ -0,0 +1 @@\n+x\n"))
    link = "diff --git a/l b/l\nnew file mode 120000\n--- /dev/null\n+++ b/l\n@@ -0,0 +1 @@\n+/etc/passwd\n"
    bad(work("apply_patch", patch=link))
    assert not (work.kit.eng.store.root / "tasks/1/evil.py").exists()


def test_line_ends_are_kept(work):
    path = work.c.ws.root / "backend/other.py"
    path.write_bytes(b"a = 1\r\nb = 2\r\n")
    good(work("read_file", path="backend/other.py"))
    good(work("replace_code", path="backend/other.py", old="a = 1\nb", new="a = 3\nb"))
    assert path.read_bytes() == b"a = 3\r\nb = 2\r\n"


def test_no_way_out_of_the_copy(work, tmp_path):
    (tmp_path / "outside.txt").write_text("private")
    for path in ("../../../outside.txt", str(tmp_path / "outside.txt"), "/etc/passwd", "backend/../../x", ".git/config", "a/.GIT/x", ".env", "x/.env.production",
                 "id_rsa", "deep/server.pem", "data/app.sqlite3", "a\u0000b", "con:stream"):
        for tool, more in (("read_file", {}), ("create_file", {"content": "x"}), ("delete_file", {})):
            bad(work(tool, path=path, **more))
    bad(work("search_code", text="x", folder="../.."))
    bad(work("create_file", path="node_modules/a/index.js", content="x"))
    try:
        os.symlink(tmp_path, work.c.ws.root / "link", target_is_directory=True)
    except OSError:
        import _winapi
        _winapi.CreateJunction(str(tmp_path), str(work.c.ws.root / "link"))
    assert "leads out" in bad(work("read_file", path="link/outside.txt"))
    os.unlink(work.c.ws.root / "link")


def test_a_git_folder_among_the_files_stops_everything(work):
    (work.c.ws.root / "sub/.git").mkdir(parents=True)
    assert "isn't allowed" in bad(work("generate_diff"))


def test_secrets_are_hidden_and_can_not_be_overwritten(work, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "abcdefgh-12345")
    assert HIDDEN in good(work("read_file", path="backend/config.py")) and "supersecret" not in str(work.log)
    work.c.plan["files"] = ["backend/config.py"]
    assert "overwrite a real value" in bad(work("replace_code", path="backend/config.py", old="LIMIT = 5", new=f'K = "{HIDDEN}"\nLIMIT = 6'))
    good(work("replace_code", path="backend/config.py", old="LIMIT = 5", new="LIMIT = 6"))
    assert "supersecretvalue123" in (work.c.ws.root / "backend/config.py").read_text()
    for text in ("ghp_" + "a" * 36, "postgres://u:geheim99@h/db", "AKIA" + "B" * 16, "x abcdefgh-12345 y", "SECRET_KEY=abcdefghijk",
                 "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----"):
        assert HIDDEN in redact(text), text
    for text in ("token = get_token(request)", "password: str = Field(max_length=64)", "RSI_KEY = 5", 'name="password"'):
        assert redact(text) == text


def test_the_model_s_mistakes_are_explained_to_it(work):
    assert "no tool named" in bad(work("deploy_now"))
    assert "'path' is missing" in bad(work("read_file"))
    assert "Unknown argument: file" in bad(work("read_file", file="x"))
    assert "must be of type integer" in bad(work("read_file", path="README.md", start_line="abc"))
    good(work("read_file", path="README.md", start_line="1"))
    assert "one of: summary, folders" in bad(work("get_project_structure", part="all"))
    assert "not valid JSON" in bad(work.ex.use("read_file", '{"path": "READ'))
    for _ in range(3):
        work("search_code", text="same")
    assert "several times" in bad(work("search_code", text="same"))
    work.ex.max_calls = work.ex.calls
    assert "limit of tool calls" in bad(work("list_projects"))
    work.ex.cancelled = lambda: True
    with pytest.raises(Stopped):
        work("list_projects")


def test_a_new_tool_is_one_function_and_breaks_alone():
    r, tries = Registry(), []

    @r.tool("flaky", "d", n=Param("integer", "x"))
    def flaky(c, n):
        tries.append(n)
        if len(tries) == 1:
            raise OSError("once")
        return f"{c}{n}"

    @r.tool("change", "d", level="run")
    def change(c):
        tries.append("change")
        raise OSError("boom")
    ex = Executor(r, "ctx", {"view", "run"}, lambda *a: None)
    assert ex.use("flaky", '{"n": 2}') == ("ctx2", False) and tries == [2, 2]
    text, failed = ex.use("change", "{}")
    assert failed and "boom" not in text and tries.count("change") == 1   # never repeated: it may have half worked
    assert "only look" in Executor(r, "", {"view"}, lambda *a: None).use("change", "{}")[0]
    with pytest.raises(ValueError):
        r.tool("flaky", "again")(flaky)


def test_running(work):
    good(work("read_file", path="backend/strategy.py"))
    good(work("replace_code", path="backend/strategy.py", old="= 60", new="= 65"))
    assert good(work("run_tests")).startswith("backend test: 1 passed, 0 failed")    # only the test that fits the change
    assert "1 passed" in good(work("run_tests", paths=["tests/test_other.py"])) and "succeeded" in good(work("run_check", kind="build"))
    assert "exit code 0" in good(work("run_command", command=["python", "-m", "pytest", "tests/test_other.py", "-v"]))
    assert "No lint command" in bad(work("run_check", kind="lint")) and "no component" in bad(work("run_tests", component="x"))
    for command in (["rm", "-rf", "."], ["python", "-c", "print(1)"], ["python", "backend/other.py"], ["git", "push"], ["powershell", "x"], ["npm", "run", "deploy"],
                    ["python", "-m", "pip", "install", "x"], ["python", "-m", "pytest", "--basetemp=C:/x"], ["python", "-m", "pytest", "../../x"], ["python", "-m", "pytest", "a & b"], []):
        bad(work("run_command", command=command))
    assert [t["scope"] for t in work.c.tests] == ["chosen", "chosen", "all"]


def test_tests_never_judge_old_compiled_code(work):
    good(work("read_file", path="backend/strategy.py"))
    file = work.c.ws.root / "backend/strategy.py"
    good(work("run_check", kind="build"))
    before = file.stat()
    good(work("replace_code", path="backend/strategy.py", old="rsi > RSI", new="rsi < RSI"))
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))   # the same size and the same second: what a fast computer does
    assert "1 failed" in work("run_tests", paths=["tests/test_strategy.py"])[0]


def test_code_under_test_gets_no_secrets(work, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_" + "z" * 30)
    monkeypatch.setenv("BROKER_PASSWORD", "hunter2hunter2")
    good(work("create_file", path="tests/test_env.py", content=(
        "import os\n\ndef test_env():\n    assert not [k for k in os.environ if 'KEY' in k or 'PASSWORD' in k or 'SECRET' in k], dict(os.environ)\n")))
    assert "1 passed" in good(work("run_tests", paths=["tests/test_env.py"]))


def test_notes_are_kept_apart_and_without_secrets(work):
    good(work("remember", kind="convention", text="RSI limits live in backend/strategy.py; token=ghp_" + "b" * 36))
    p = work.kit.eng.projects
    assert HIDDEN in p.notes("demo")[0].text and "strategy.py" in p.context("demo", "change the rsi") and "one of" in bad(work("remember", kind="x", text="y"))
    p.remember("demo", "bug", "The export button is broken")
    assert "export" not in p.context("demo", "change the rsi") and "export" in p.context("demo", "why is the export wrong")


def test_denied_is_an_engineering_error():
    assert issubclass(Denied, EngineeringError) and Denied("x").status == 403


def test_very_long_paths_can_be_removed_and_what_a_link_points_to_stays(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "keep.txt").write_text("needed by other tasks")
    top = tmp_path / "copy"
    long = "\\\\?\\" * (os.name == "nt") + os.path.join(str(top), *["a" * 90] * 4)
    os.makedirs(long)
    with open(os.path.join(long, "b" * 90), "w") as f:
        f.write("x")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(shared), str(top / "node_modules"))
    else:
        (top / "node_modules").symlink_to(shared, target_is_directory=True)
    remove_tree(top)
    assert not top.exists() and (shared / "keep.txt").exists()


def test_programs_stay_programs_and_a_disguised_change_is_found(tmp_path):
    repo = make_repo(tmp_path / "repo", {"run.sh": "echo 1\n", "a.py": "x = 1\n"})
    git(repo, "update-index", "--chmod=+x", "run.sh")
    git(repo, "commit", "-qm", "may be run")
    store = Store(tmp_path / "eng")
    commit, _ = store.refresh("demo", "", str(repo), "", "main")
    ws = store.workspace("demo", 1)
    ws.create("agent/x", commit)
    (ws.root / "a.py").write_bytes(b"x = 2\n")
    shown = ws.stage()
    file, before = ws.root / "a.py", (ws.root / "a.py").stat()
    file.write_bytes(b"x = 3\n")
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))   # same size, same time: looks untouched
    with pytest.raises(EngineeringError, match="changed after you saw"):
        ws.commit("no", shown)
    file.write_bytes(b"x = 2\n")
    done = ws.commit("yes", shown)
    assert ws.git("ls-tree", done, "run.sh").startswith("100755") and ws.changes(commit) == [{"path": "a.py", "change": "changed", "added": 1, "removed": 1}]
