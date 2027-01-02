"""The chat: Isha starts and continues tasks, the progress goes over the live connection, and the model sees the work in its own form."""
import json

import pytest
from fastapi.testclient import TestClient

from pa.brain import PABrain
from pa.config import Settings
from pa.llm.claude import Claude
from pa.llm.gateway import Gateway, Route, as_text, shorten, work_conversation
from pa.llm.openai_compat import Gemini, Groq
from pa.llm.types import Step, ToolCall, ToolResult, Turn
from pa.memory import Memory
from pa.office import Office
from pa.web import create_app

from eng_kit import EDIT, PLAN, READ, Script, demo_project, make_repo
from test_auth_roles import NO_INTERNET
from test_chat_agents import NS, OK_SNAP, answers, until
from test_chat_api import direct, send
from test_chat_ws import live
from test_llm import error, gateway, provider, says, sse


@pytest.fixture
def office_app(tmp_path):
    def make(*script):
        ai = Script(*script)
        gw = Gateway([Route(ai, "m")], sleep=lambda s: None)
        settings = Settings(session_secret="s", database_url=f"sqlite:///{(tmp_path / 'c.db').as_posix()}", engineering_enabled=True,
                            engineering_dir=tmp_path / "eng", engineering_runner="local")
        memory, scanner = Memory(":memory:"), NS(snapshot=lambda: OK_SNAP)
        office = Office(settings, scanner, memory, lambda p, team, agent: PABrain(scanner, memory, gw, p, team, agent), http=NO_INTERNET)
        app = create_app(settings=settings, office=office, start_agents=False, gateway=gw)
        app.state.engineering.projects.seed([demo_project(make_repo(tmp_path / "demo"))])
        app.state.chat.responder.wait = 0.05
        return app, ai
    return make


def start(title="Raise RSI"):
    return [("start_engineering_task", {"project": "demo", "title": title, "request": "Change the RSI threshold to 65"})]


def test_a_request_in_the_chat_becomes_a_task_with_live_progress(office_app):
    order = {"chat": [start(), "I have started on it."], "work": [[READ], [PLAN], [EDIT], "Raised it to 65."]}

    def script(conversation):   # the chat and the task ask the same AI at the same time
        mine = order["work" if "Project: Demo Scanner" in str(conversation[0]["content"]) else "chat"]
        return mine.pop(0)
    app, ai = office_app(*[script] * 6)
    with TestClient(app) as client:
        conv = direct(client)
        with live(client, conv["id"]) as ws:
            sent = send(client, conv, "Demo scanner me RSI entry 60 se 65 karo").json()
            events = []
            while not (events and events[-1]["type"] == "task" and events[-1]["task"]["status"] == "waiting_approval"):
                events.append(ws.receive_json())
        tasks = [e["task"] for e in events if e["type"] == "task"]
        phases = list(dict.fromkeys(t["phase"] for t in tasks))
        assert phases[:3] == ["Waiting for its turn", "Project identified: Demo Scanner", "Repository access verified (local clone)"]
        assert "Running tests" in phases and phases[-1] == "Waiting for your approval" and tasks[0]["message_id"] == sent["id"]
        said = until(lambda: (a := answers(client, conv, 2)) and a)
        assert any("waiting for your approval" in m["body"] and "2 passed, 0 failed" in m["body"] for m in said)
        full = client.get(f"/api/eng/tasks/{tasks[0]['id']}").json()
        assert "60 se 65 karo" in full["request"] and client.get(f"/api/eng/tasks?conversation_id={conv['id']}").json()[0]["id"] == full["id"]
        assert "+RSI_ENTRY = 65" in client.get(f"/api/eng/tasks/{full['id']}/diff").text
        # approving by writing is impossible: there is no such tool
        assert not [n for n in app.state.engineering.__class__.__dict__ if n == "approve"] and "decide" not in " ".join(ai.tools)
        r = client.post(f"/api/eng/tasks/{full['id']}/decision", json={"decision": "approve", "fingerprint": full["approvals"][-1]["fingerprint"]})
        assert r.status_code == 200
        assert until(lambda: (t := client.get(f"/api/eng/tasks/{full['id']}").json())["status"] == "completed" and t)["commit"]


def test_other_agents_get_no_engineering_tools(office_app):
    app, ai = office_app("Hello", "Hello")
    with TestClient(app) as client:
        conv = direct(client, "watchman")
        send(client, conv, "Change the code of the scanner")
        answers(client, conv, 1)
        assert "start_engineering_task" not in ai.tools and "get_scanner_status" in ai.tools
        conv = direct(client)
        send(client, conv, "Hi")
        answers(client, conv, 1)
        assert "start_engineering_task" in ai.tools


def test_an_unclear_project_starts_nothing(office_app):
    app, ai = office_app([("start_engineering_task", {"project": "the app", "title": "x", "request": "y"})], "Which project do you mean?",
                         [("list_projects", {}), ("get_engineering_tasks", {}), ("continue_engineering_task", {"task": 77, "instruction": "x"}),
                          ("prepare_deployment", {"project": "demo"})], "ok")
    with TestClient(app) as client:
        conv = direct(client)
        send(client, conv, "Fix the bug")
        answers(client, conv, 1)
        assert "Which project" in ai.results[0].content and client.get("/api/eng/tasks").json() == []
        send(client, conv, "what is there in demo?")
        answers(client, conv, 2)
        assert ["sahi" in r.content for r in ai.results[1:2]] == [True] and "no such task" in ai.results[3].content and "no deployment target" in ai.results[4].content


# ---------------------------------------------------------------- long jobs and the different AIs
def tool_step(n, route="gemini/m", text="result"):
    call = {"id": f"c{n}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
    return Step(Turn(calls=[ToolCall(f"c{n}", "read_file", "{}")], raw={"role": "assistant", "content": None, "tool_calls": [call]}), route,
                [ToolResult(ToolCall(f"c{n}", "read_file", "{}"), text)])


def test_arguments_arrive_whole():
    pieces = [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c", "function": {"name": "read_file", "arguments": '{"pa'}}]}}]},
              {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'th": "a.py"}'}}]}}]}, {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}]
    g, _ = gateway((provider(Gemini, sse(*pieces))[0], "m"))
    turn, route = g.step("s", "job", [], [{"name": "read_file", "description": "", "input_schema": {}}])
    assert json.loads(turn.calls[0].arguments) == {"path": "a.py"} and route == "gemini/m"
    block = NS(type="tool_use", id="t", name="x", input={"a": 1})
    stream = NS(text_stream=[], get_final_message=lambda: NS(stop_reason="tool_use", content=[block]))
    fake = NS(beta=NS(messages=NS(stream=lambda **k: type("S", (), {"__enter__": lambda s: stream, "__exit__": lambda s, *a: None})())))
    assert json.loads(Claude(client=fake).ask("m", "s", [], [], lambda t: None).calls[0].arguments) == {"a": 1}


def test_another_ai_takes_over_in_the_middle_without_repeating_work():
    p, _ = provider(Gemini, error(429, "quota", {"retry-after": "500"}))
    q, server = provider(Groq, says("Finished."))
    g, _ = gateway((p, "m"), (q, "n"))
    turn, route = g.step("s", "the job", [tool_step(1)], [])
    assert turn.text == "Finished." and route == "groq/n"
    sent = server.seen[0]["messages"]
    assert len(sent) == 2 and "the job" in sent[1]["content"] and "read_file({}) returned" in sent[1]["content"]
    assert all("tool_calls" not in m for m in sent)
    own = work_conversation(q, "groq/n", "job", [tool_step(1, "gemini/m"), tool_step(2, "groq/n")])
    assert [m["role"] for m in own] == ["user", "assistant", "tool"] and "already" in own[0]["content"]


def test_long_work_is_cut_from_the_old_end():
    steps = [tool_step(i, text=f"{i}:" + "x" * 1000) for i in range(10)]
    short = shorten(steps, 3000)
    assert "call the tool again" in short[0].results[0].content and short[-1].results[0].content == steps[-1].results[0].content
    assert steps[0].results[0].content.startswith("0:xxx") and len(steps[0].results[0].content) > 1000   # the original stays
    assert "earlier steps are left out" in as_text(steps, 2500) and "9:" in as_text(steps, 2500)
    small = provider(Groq)[0]
    conversation = work_conversation(small, "gemini/m", "job", [tool_step(i, text="y" * 9000) for i in range(6)])
    assert sum(len(str(m)) for m in conversation) < small.work_chars * 2
    noted = [Step(Turn(text="I am done"), "groq/n", note="Not yet: fix the error")]
    assert [m["role"] for m in work_conversation(small, "groq/n", "job", noted)] == ["user", "assistant", "user"]
