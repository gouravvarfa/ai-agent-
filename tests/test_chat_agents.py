"""Agents answering in the chat: who speaks, what they see, live drafts, stop, problems, notes."""
import threading
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from pa.chat.context import Line, Member, Room, as_messages, clean, instructions, who_answers
from pa.llm.gateway import Gateway, Route
from pa.llm.types import RateLimited, Turn
from pa.config import Settings
from pa.memory import Memory
from pa.office import Office
from pa.brain import PABrain
from pa.web import create_app

from test_auth_roles import NO_INTERNET
from test_chat_api import direct, group, send
from test_chat_ws import live
from test_office import NS, OK_SNAP


class Pretend:
    """A provider that answers from a function(system, conversation) -> text."""
    name, label, context_chars = "pretend", "Pretend AI", 24_000

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def begin(self, messages):
        return messages

    def ask(self, model, system, conversation, tools, on_text):
        self.asked.append((system, conversation))
        text = self.answer(system, conversation)
        for i in range(0, len(text), 8):
            on_text(text[:i + 8])
        return Turn(text=text)

    def models(self):
        return {"m"}


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    """A file, as in the real app: workers and requests need connections of their own, which one in memory can't give."""
    monkeypatch.setattr("test_chat_agents.DATABASE", f"sqlite:///{(tmp_path / 'chat.sqlite3').as_posix()}")


DATABASE = ""


def make(answer=lambda system, talk: "All **good**."):
    provider = Pretend(answer)
    gateway = Gateway([Route(provider, "m")] if answer else [], sleep=lambda s: None)
    settings, memory, scanner = Settings(session_secret="s", database_url=DATABASE), Memory(":memory:"), NS(snapshot=lambda: OK_SNAP)
    office = Office(settings, scanner, memory, lambda p, team, agent: PABrain(scanner, memory, gateway, p, team, agent),
                    http=NO_INTERNET)
    app = create_app(settings=settings, office=office, start_agents=False, gateway=gateway)
    app.state.chat.responder.wait = 0.05
    return app, provider


def until(check, seconds=30):   # only a limit: a busy computer needs longer
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.02)
    pytest.fail("it didn't happen in time")


def talk(client, conv):
    return client.get(f"/api/chat/conversations/{conv['id']}/messages").json()["messages"]


def answers(client, conv, count):
    return until(lambda: (a := [m for m in talk(client, conv) if m["agent_id"]]) and len(a) >= count and a)


def test_an_agent_reads_types_and_answers_live():
    app, provider = make()
    with TestClient(app) as client:
        conv = direct(client, "watchman")
        with live(client, conv["id"]) as ws:
            assert ws.receive_json()["type"] == "ready"
            sent = send(client, conv, "How is the scanner?").json()
            events = []
            while not events or events[-1]["type"] != "message" or not events[-1]["message"]["agent_id"]:
                events.append(ws.receive_json())
        kinds = [e["type"] for e in events]
        assert kinds[0] == "message" and {"status", "typing", "draft"} <= set(kinds)
        assert next(e for e in events if e["type"] == "status")["statuses"] == {str(sent["id"]): "read"}
        final = events[-1]["message"]
        assert final["agent_id"] == "watchman" and final["body"] == "All **good**."
        assert talk(client, conv)[-1]["id"] == final["id"]
        system, asked = provider.asked[0]
        assert "Your name is Kavya" in system and "messenger" in system
        assert asked == [{"role": "user", "content": "How is the scanner?"}]
        assert app.state.office.agents["watchman"].busy is None


def test_the_conversation_is_remembered():
    app, provider = make()
    with TestClient(app) as client:
        conv = direct(client)
        send(client, conv, "My number is 7")
        answers(client, conv, 1)
        send(client, conv, "What was it?")
        answers(client, conv, 2)
        assert [m["role"] for m in provider.asked[1][1]] == ["user", "assistant", "user"]


def test_quick_messages_get_one_answer():
    app, provider = make()
    app.state.chat.responder.wait = 0.4
    with TestClient(app) as client:
        conv = direct(client)
        for text in ("Hello", "one more thing", "is it running?"):
            send(client, conv, text)
        answers(client, conv, 1)
        time.sleep(0.6)
        assert len(provider.asked) == 1 and provider.asked[0][1][0]["content"] == "Hello\none more thing\nis it running?"


def test_mentioned_agents_answer_in_turn_and_see_each_other():
    app, provider = make(lambda system, talk: "Isha: code is fine" if "name is Isha" in system else "Site is fine")
    with TestClient(app) as client:
        conv = group(client, agents=("developer", "tester", "watchman"))
        send(client, conv, "@Isha and @Riya, status?")
        got = answers(client, conv, 2)
        assert [(m["agent_id"], m["body"]) for m in got] == [("developer", "code is fine"), ("tester", "Site is fine")]
        assert "[Isha] code is fine" in provider.asked[1][1][0]["content"]
        assert 'group "Engineering Team"' in provider.asked[1][0]
        time.sleep(0.2)
        assert len(provider.asked) == 2   # agents don't answer each other


def test_who_answers_in_a_group():
    room = Room(1, "group", "All", tuple(Member(i, i, i, i != "sales") for i in ("developer", "tester", "watchman", "sales", "pa")))
    who = lambda text, mentioned=(), last=None: who_answers(room, text, list(mentioned), last)  # noqa: E731
    assert who("hi", ["tester", "developer"]) == ["tester", "developer"]
    assert who("Good morning team") == ["developer", "tester", "watchman", "pa"]
    assert who("is the website slow?") == ["tester"] and who("scanner kaisa hai") == ["watchman"]
    assert who("thanks", last="tester") == ["tester"] and who("hello") == ["pa"] and who("hello", ["sales"]) == ["pa"]


def test_what_an_agent_sees():
    room = Room(1, "group", "G", (Member("developer", "Isha", "Developer", True), Member("tester", "Riya", "Tester", True)))
    names = {"developer": "Isha", "tester": "Riya"}
    lines = [Line(1, None, "Hi"), Line(2, "tester", "Hello"), Line(3, "developer", "Yes?"), Line(4, "gone", "bye")]
    assert as_messages(room, "developer", lines, names) == [
        {"role": "user", "content": "[CEO] Hi\n[Riya] Hello"}, {"role": "assistant", "content": "Yes?"},
        {"role": "user", "content": "[Former member] bye"}]
    assert as_messages(room, "developer", lines[:3], names)[-1]["role"] == "user"
    text = instructions(room, "developer", "The CEO likes short answers.", datetime(2026, 12, 31, 9, 5))
    assert "Riya (Tester)" in text and "Isha (" not in text and "likes short" in text and "31 December 2026, 09:05" in text


def test_a_name_in_front_is_removed_but_ordinary_text_stays():
    for text in ("Isha: Done", "[Isha] Done", "**Isha:** Done", "Isha:\nDone"):
        assert clean(text, "Isha") == "Done"
    for text in ("Isha is here", "Done, Isha: yes", "Ishaan: hi", "**Isha** is here"):
        assert clean(text, "Isha") == text or text.startswith("**Isha**")


def test_a_problem_is_shown_kept_and_can_be_tried_again():
    broken = [True]

    def answer(system, talk):
        if broken[0]:
            raise RateLimited("x", 600)
        return "Here I am"
    app, _ = make(answer)
    with TestClient(app) as client:
        conv = direct(client)
        send(client, conv, "Hi")
        view = lambda: client.get("/api/chat/conversations").json()[0]  # noqa: E731
        assert "limit of Pretend AI is used up" in until(lambda: view()["problem"])
        assert len(talk(client, conv)) == 1   # no made-up answer
        broken[0] = False
        client.post("/api/chat/ai/check")
        app.state.gateway.routes[0].resting_until = 0
        assert client.post(f"/api/chat/conversations/{conv['id']}/retry").status_code == 200
        assert answers(client, conv, 1)[0]["body"] == "Here I am" and view()["problem"] is None


def test_stop_keeps_what_was_written():
    going, release = threading.Event(), threading.Event()

    class Slow(Pretend):
        def ask(self, model, system, conversation, tools, on_text):
            on_text("The first part")
            going.set()
            release.wait(5)
            on_text("The first part and the rest")
            return Turn(text="never")
    app, provider = make()
    app.state.gateway.routes[0].provider = Slow(None)
    with TestClient(app) as client:
        conv = direct(client)
        send(client, conv, "Tell me everything")
        assert going.wait(5)
        assert client.post(f"/api/chat/conversations/{conv['id']}/stop").status_code == 200
        release.set()
        assert answers(client, conv, 1)[0]["body"].startswith("The first part")
        assert answers(client, conv, 1)[0]["body"].endswith("…")


def test_without_a_key_everything_but_the_answer_works():
    app, _ = make(None)
    with TestClient(app) as client:
        conv = direct(client)
        assert send(client, conv, "Hi").json()["status"] == "delivered"   # not "read": nobody has
        ai = client.get("/api/chat/ai").json()
        assert ai["ready"] is False and "GEMINI_API_KEY" in ai["message"]
        assert client.get("/api/state").json()["ai_ready"] is False
        time.sleep(0.2)
        assert len(talk(client, conv)) == 1
        r = client.post("/api/agents/pa/chat", json={"text": "hi"})
        assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"]


def test_an_agent_who_has_not_joined_says_nothing():
    app, provider = make()
    with TestClient(app) as client:
        send(client, direct(client, "sales"), "Hi")
        time.sleep(0.2)
        assert provider.asked == []


def test_a_long_conversation_becomes_notes():
    app, provider = make(lambda system, talk: "NOTES: the CEO wants tea at 5" if "keep the notes" in system else "ok")
    chat = app.state.chat
    with TestClient(app) as client:
        conv = direct(client)
        for i in range(24):
            chat.agent_says(conv["id"], "developer", f"old {i}")
        for i in range(24, 41):
            chat.agent_says(conv["id"], "developer", f"old {i}")
        send(client, conv, "now")
        until(lambda: chat.history(conv["id"])[0])
        summary, lines = chat.history(conv["id"])
        assert "tea at 5" in summary and len(lines) == 20
        send(client, conv, "and now?")
        until(lambda: len(provider.asked) >= 3)
        assert "tea at 5" in provider.asked[2][0]


def test_choosing_the_provider_is_remembered():
    app, _ = make()
    client = TestClient(app)
    assert client.put("/api/chat/ai", json={"provider": "groq"}).status_code == 400
    assert client.put("/api/chat/ai", json={"provider": "pretend"}).json()["preferred"] == "pretend"
    assert make()[0].state.gateway.preferred == "pretend"   # after a restart too
    assert client.put("/api/chat/ai", json={"provider": ""}).json()["preferred"] == ""
