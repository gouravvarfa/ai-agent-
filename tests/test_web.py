"""The web app: login, security headers, office state, chat, meeting room, voice upload."""
import base64
from types import SimpleNamespace as NS

import httpx
import pytest
from fastapi.testclient import TestClient

from pa.config import Settings
from pa.llm.gateway import NOT_CONFIGURED
from pa.llm.types import NotConfigured
from pa.memory import Memory
from pa.office import Office
from pa.web import create_app

from test_office import FakeBrain, OK_SNAP

PIN = "24681357"


def make_client(pin=PIN, on_render=False, brain_cls=FakeBrain, voice=None):
    settings = Settings(app_pin=pin, session_secret="s", on_render=on_render, database_url="sqlite://")

    def factory(system_prompt, team_activity, agent):
        return brain_cls(system_prompt)

    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    office = Office(settings, NS(snapshot=lambda: OK_SNAP), Memory(":memory:"), factory, http=http)
    app = create_app(settings=settings, office=office, voice=voice, start_agents=False)
    return TestClient(app), office


def login(client):
    r = client.post("/api/login", json={"password": PIN})
    assert r.status_code == 200, r.text


def test_pages_are_served_with_security_headers():
    client, _ = make_client()
    r = client.get("/")
    assert r.status_code == 200 and "Agent Office" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/manifest.webmanifest").status_code == 200
    assert client.get("/api/health").json() == {"status": "ok"}


def test_everything_needs_the_pin():
    client, _ = make_client()
    assert client.get("/api/state").status_code == 401
    assert client.post("/api/agents/pa/chat", json={"text": "hi"}).status_code == 401
    bad = client.post("/api/login", json={"password": "1111"})
    assert bad.status_code == 401 and "Wrong password" in bad.json()["detail"]
    login(client)
    state = client.get("/api/state").json()
    assert {a["id"] for a in state["agents"]} >= {"pa", "watchman", "incident", "tester", "developer", "support"}
    assert client.get("/api/session").json()["logged_in"] is True
    client.post("/api/logout")
    client.cookies.clear()
    assert client.get("/api/state").status_code == 401


def test_render_without_pin_stays_closed():
    client, _ = make_client(pin="", on_render=True)
    assert client.get("/api/state").status_code == 503
    assert client.post("/api/login", json={"password": ""}).status_code == 503
    assert client.get("/api/session").json()["misconfigured"] is True


def test_local_without_pin_opens_on_this_computer():
    client, _ = make_client(pin="")
    assert client.get("/api/state").status_code == 200


def test_chat_with_an_agent_and_an_inactive_one():
    client, office = make_client()
    login(client)
    r = client.post("/api/agents/watchman/chat", json={"text": "sab theek?"})
    assert r.status_code == 200 and r.json()["reply"].startswith("jawab:")
    off = client.post("/api/agents/sales/chat", json={"text": "hi"})
    assert off.status_code == 400 and "isn't on duty" in off.json()["detail"]


def test_missing_ai_key_gives_a_clear_message():
    class NoKey(FakeBrain):
        def reply(self, history, text, voice=False):
            raise NotConfigured(NOT_CONFIGURED)
    client, _ = make_client(brain_cls=NoKey)
    login(client)
    r = client.post("/api/agents/pa/chat", json={"text": "hi"})
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"]


def test_meeting_room_round_trip_with_tasks():
    voice = NS(speak=lambda text: b"MP3", transcribe=lambda audio, name, ctype: "scanner kaisa hai")
    client, office = make_client(voice=voice)
    login(client)
    start = client.post("/api/meeting/start", json={"voice": True}).json()
    assert start["text"].startswith("jawab: The meeting has started") and base64.b64decode(start["audio"]) == b"MP3"
    assert client.get("/api/state").json()["meeting"]["active"] is True
    said = client.post("/api/meeting/say", json={"text": "memory dekho", "voice": False}).json()
    assert said["reply"] == "jawab: memory dekho" and said["audio"] is None
    heard = client.post("/api/meeting/voice", files={"audio": ("speech.wav", b"RIFF" + b"\0" * 100, "audio/wav")}).json()
    assert heard["heard"] == "scanner kaisa hai" and heard["audio"]
    end = client.post("/api/meeting/end").json()
    assert end["tasks"][0]["text"] == "Check the memory"
    assert client.get("/api/state").json()["tasks"] == []
    assert client.post("/api/meeting/confirm", json={"save": True}).json() == {"saved": 1}
    tasks = client.get("/api/state").json()["tasks"]
    assert [t["text"] for t in tasks] == ["Check the memory"]
    assert client.post(f"/api/tasks/{tasks[0]['id']}/done").status_code == 200
    assert client.get("/api/state").json()["tasks"] == []
    assert client.get("/api/meetings").json()[0]["summary"] == "The scanner is fine."


def test_voice_upload_limits():
    voice = NS(speak=lambda text: b"", transcribe=lambda audio, name, ctype: pytest.fail("should not transcribe"))
    client, _ = make_client(voice=voice)
    login(client)
    client.post("/api/meeting/start", json={"voice": False})
    big = b"\0" * (16000 * 2 * 40)
    r = client.post("/api/meeting/voice", files={"audio": ("speech.wav", big, "audio/wav")})
    assert r.status_code == 413

    no_voice, _ = make_client(voice=None)
    login(no_voice)
    assert no_voice.post("/api/meeting/voice", files={"audio": ("s.wav", b"x", "audio/wav")}).status_code == 400
