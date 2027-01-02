"""What the agent knows about a project's code: reading it, who uses whom, finding things, and staying up to date."""
import json

import httpx
import pytest

from pa.engineering.embed import Ollama
from pa.engineering.index import CodeIndex, pieces, read_file, split_words
from pa.engineering.workspace import Store

from eng_kit import git, make_repo

FILES = {
    "backend/app/__init__.py": "",
    "backend/app/main.py": "from fastapi import FastAPI\nfrom app.api import orders\n\napp = FastAPI()\napp.include_router(orders.router, prefix='/v2')\n",
    "backend/app/api/__init__.py": "",
    "backend/app/api/orders.py": "import os\nfrom fastapi import APIRouter\nfrom ..core.margin import needed_margin\n\nrouter = APIRouter(prefix='/api/orders')\nKEY = os.environ.get('BROKER_KEY')\n\n\n"
                                 "@router.get('/{order_id}')\ndef read_order(order_id: int):\n    \"\"\"One order.\"\"\"\n    return needed_margin(order_id)\n",
    "backend/app/core/__init__.py": "",
    "backend/app/core/margin.py": "class Account:\n    __tablename__ = 'accounts'\n\n    def free(self):\n        return 1\n\n\ndef needed_margin(quantity):\n    \"\"\"How much money an order blocks.\"\"\"\n"
                                  "    return quantity * 0.2\n",
    "backend/tests/test_margin.py": "from app.core.margin import needed_margin\n\n\ndef test_margin():\n    assert needed_margin(10) == 2\n",
    "backend/tests/test_api.py": "def test_order(client):\n    assert client.get('/v2/api/orders/5').status_code == 200\n",
    "frontend/src/services/api.ts": "export const getOrder = (id: number) => request<Order>(`/v2/api/orders/${id}`);\nexport interface Order { id: number }\n",
    "frontend/src/pages/OrderPage.tsx": "import { getOrder } from '@/services/api';\nimport React from 'react';\n\nexport default function OrderPage() {\n  return <b>{String(getOrder(1))}</b>;\n}\n",
    "frontend/package-lock.json": '{"packages": {}}', "data/big.json": '{"margin": 1}',
    "docs/GUIDE.md": "# Guide\n\nHello.\n\n## Going back to an older release\n\nRun the rollback script.\n",
    "broken.py": "def oops(:\n    margin\n",
}


@pytest.fixture
def code(tmp_path):
    repo = make_repo(tmp_path / "repo", FILES)
    store = Store(tmp_path / "eng")
    commit, _ = store.refresh("demo", "", str(repo), "", "main")
    index = CodeIndex(tmp_path / "eng/index")
    yield index, store, store.main_copy("demo", commit), repo
    index.close()


def test_who_uses_whom(code):
    index, _, ws, _ = code
    v = index.view("demo", ws)
    assert "data/big.json" not in v.facts and "frontend/package-lock.json" not in v.facts and "broken.py" in v.facts
    assert v.uses["backend/app/api/orders.py"] == {"backend/app/core/margin.py"}
    assert v.used_by["frontend/src/services/api.ts"] == {"frontend/src/pages/OrderPage.tsx"}   # through the @/ shortcut
    assert v.dependents(["backend/app/core/margin.py"])["backend/app/main.py"] == 2
    fits = v.tests_for(["backend/app/core/margin.py"])
    assert fits == {"backend/tests/test_margin.py": "uses a changed file"}
    assert "calls" in v.tests_for(["backend/app/api/orders.py"])["backend/tests/test_api.py"]   # by the address it asks for


def test_the_api_and_who_asks_for_it(code):
    index, _, ws, _ = code
    v = index.view("demo", ws)
    (route,) = v.api_map()
    assert (route["method"], route["path"], route["handler"]) == ("GET", "/v2/api/orders/{order_id}", "read_order")
    assert route["called_from"] == ["frontend/src/services/api.ts:1"]
    text = v.summary()
    for part in ("1 API routes", "Account (accounts) in backend/app/core/margin.py", "BROKER_KEY", "2 test files"):
        assert part in text
    assert [s["path"] for s in v.find("needed_margin")] == ["backend/app/core/margin.py"] and v.find("free")[0]["name"] == "Account.free"


def test_finding_in_everyday_words(code):
    index, _, ws, _ = code
    v = index.view("demo", ws)
    assert v.search("how much money does an order block?")[0].path == "backend/app/core/margin.py"
    assert v.search("neededMargin")[0].path == "backend/app/core/margin.py"
    assert v.search("go back to an older release")[0].name == "Going back to an older release"
    assert {h.path for h in v.search("order", folder="frontend")} <= {"frontend/src/services/api.ts", "frontend/src/pages/OrderPage.tsx"}
    assert v.search("the and of") == [] and v.search('"; DROP TABLE files; --') is not None
    assert "needed_margin" in v.show(v.search("needed_margin", 1), ws)


def test_only_what_changed_is_read_again_and_projects_stay_apart(code):
    index, store, ws, repo = code
    first = index.view("demo", ws)
    assert first.read == len(first.facts) and index.view("demo", ws) is first
    (ws.root / "backend/app/core/margin.py").write_text("def blocked_cash(x):\n    return x\n")
    second = index.view("demo", ws)   # her own change is seen at once
    assert second.read == 1 and second.find("blocked_cash") and not second.find("needed_margin")
    assert first.find("needed_margin")   # the earlier state is still what it was
    git(repo, "rm", "-q", "broken.py")
    git(repo, "commit", "-qm", "less")
    commit, _ = store.refresh("demo", "", str(repo), "", "main")
    third = index.view("demo", store.main_copy("demo", commit))
    assert third.read == 0 and "broken.py" not in third.facts and third.find("needed_margin")
    other = make_repo(repo.parent / "other", {"a.py": "def only_here():\n    pass\n"})
    c, _ = store.refresh("other", "", str(other), "", "main")
    v = index.view("other", store.main_copy("other", c))
    assert v.search("needed_margin") == [] and third.search("only_here") == []


def test_secrets_are_not_kept_in_the_index(tmp_path):
    repo = make_repo(tmp_path / "repo", {"conf.py": 'API_KEY = "abcdefgh12345678"\n', "x.pem": "-----BEGIN PRIVATE KEY-----\nabc\n"})
    store, index = Store(tmp_path / "eng"), CodeIndex(tmp_path / "eng/index")
    commit, _ = store.refresh("demo", "", str(repo), "", "main")
    v = index.view("demo", store.main_copy("demo", commit))
    assert "x.pem" not in v.facts and "abcdefgh12345678" not in v.text_of("conf.py")
    index.close()
    assert b"abcdefgh12345678" not in b"".join(p.read_bytes() for p in (tmp_path / "eng/index").iterdir())


def test_pieces_cover_every_line_once_or_overlap():
    text = "import x\n\n\nclass Big:\n" + "".join(f"    def m{i}(self):\n" + "        a = 1\n" * 30 for i in range(6)) + "\n\ndef last():\n    return 1\n"
    f = read_file("a.py", text)
    cut = pieces(f, text)
    assert {n for _, _, n in cut} >= {"Big.m0", "Big.m5", "last"} and set().union(*(range(a, b + 1) for a, b, _ in cut)) == set(range(1, f.lines + 1))
    assert split_words("scanJobManager_v2HTTPServer") == ["scan", "job", "manager", "v", "2", "http", "server"]


def test_meaning_is_an_extra_that_may_fail(code):
    index, _, ws, _ = code
    asked = []

    def answer(request):
        body = json.loads(request.content)
        asked.append(body)
        near = lambda t: [1.0, 0.1] if "collateral" in t or "blocks" in t else [0.1, 1.0]  # noqa: E731
        return httpx.Response(200, json={"embeddings": [near(t) for t in body["input"]]})
    index.embedder = Ollama("http://localhost:11434/v1", "tiny", httpx.MockTransport(answer))
    v = index.view("demo", ws)
    assert v.search("collateral") == []   # no such word anywhere, and nothing is learned yet
    assert v.learn() > 5 and v.learn() == 0
    hit = v.search("collateral")[0]
    assert hit.path == "backend/app/core/margin.py" and hit.why == "meaning"
    index.embedder = Ollama("http://localhost:11434/v1", "tiny", httpx.MockTransport(lambda r: httpx.Response(500)))
    assert v.search("needed_margin")[0].path == "backend/app/core/margin.py" and "didn't answer" in index.embedder.problem
