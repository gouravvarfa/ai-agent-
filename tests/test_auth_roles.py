"""Two passwords, one login page: who gets into what, sessions, lockout, and the shared agent list."""
from types import SimpleNamespace as NS

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import select

from pa import registry
from pa.auth import SESSION_SECONDS, Auth, hash_password, password_matches
from pa.config import Settings
from pa.db import database_url, make_engine, migrate, open_database
from pa.memory import Memory
from pa.models import Agent, Base, LoginSession
from pa.office import AGENTS, Office
from pa.web import create_app

from test_office import FakeBrain, OK_SNAP

OFFICE_PW, CHAT_PW = "office-secret-1", "chat-secret-2"
OFFICE_HASH, CHAT_HASH = hash_password(OFFICE_PW), hash_password(CHAT_PW)
NO_INTERNET = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))


def make_app(**changes):
    values = {"office_password_hash": OFFICE_HASH, "chat_password_hash": CHAT_HASH, "session_secret": "s",
              "database_url": "sqlite://", **changes}
    settings = Settings(**values)
    office = Office(settings, NS(snapshot=lambda: OK_SNAP), Memory(":memory:"),
                    lambda prompt, team, agent: FakeBrain(prompt), http=NO_INTERNET)
    return create_app(settings=settings, office=office, start_agents=False)


def log_in(client, password, **kwargs):
    return client.post("/api/login", json={"password": password}, **kwargs)


def make_auth(**kwargs):
    db = open_database(Settings(database_url="sqlite://"))
    with db.begin() as s:
        registry.sync(s, "Owner")
    return Auth(db, **{"office_hash": OFFICE_HASH, "chat_hash": CHAT_HASH, "secret": "s", **kwargs})


def test_each_password_opens_only_its_own_app():
    client = TestClient(make_app())
    assert client.get("/api/state").status_code == 401 and client.get("/api/chat/agents").status_code == 401

    assert log_in(client, OFFICE_PW).json() == {"ok": True, "role": "office"}
    assert client.get("/api/session").json()["role"] == "office"
    assert client.get("/api/state").status_code == 200
    assert client.get("/api/chat/agents").status_code == 403

    assert log_in(client, CHAT_PW).json() == {"ok": True, "role": "chat"}
    assert client.get("/api/session").json()["role"] == "chat"
    assert client.get("/api/chat/agents").status_code == 200
    for method, path, body in [("GET", "/api/state", None), ("GET", "/api/meetings", None),
                               ("POST", "/api/tasks/1/done", None), ("POST", "/api/agents/pa/chat", {"text": "hi"}),
                               ("POST", "/api/agents/pa/reset", None), ("POST", "/api/meeting/start", {}),
                               ("POST", "/api/meeting/say", {"text": "hi"}), ("POST", "/api/meeting/end", None),
                               ("POST", "/api/meeting/confirm", {"save": True})]:
        assert client.request(method, path, json=body).status_code == 403, path


def test_wrong_password_opens_nothing():
    client = TestClient(make_app())
    r = log_in(client, "nope")
    assert r.status_code == 401 and "Wrong password" in r.json()["detail"] and not r.cookies
    assert client.get("/api/session").json() == {
        "password_required": True, "misconfigured": False, "logged_in": False, "role": None}


def test_logout_ends_the_session_on_the_server():
    client = TestClient(make_app())
    log_in(client, OFFICE_PW)
    stolen = client.cookies["office_session"]
    client.post("/api/logout")
    client.cookies.clear()
    assert client.get("/api/state", headers={"cookie": f"office_session={stolen}"}).status_code == 401


def test_old_pin_works_until_the_office_hash_is_set():
    client = TestClient(make_app(app_pin="24681357", office_password_hash=""))
    assert log_in(client, "24681357").json()["role"] == "office"
    assert log_in(client, CHAT_PW).json()["role"] == "chat"
    assert log_in(TestClient(make_app(app_pin="24681357")), "24681357").status_code == 401


def test_same_password_for_both_never_opens_the_chat():
    client = TestClient(make_app(chat_password_hash=hash_password(OFFICE_PW)))
    assert log_in(client, OFFICE_PW).json()["role"] == "office"


def test_render_needs_an_office_password_even_if_the_chat_has_one():
    client = TestClient(make_app(office_password_hash="", on_render=True))
    assert log_in(client, CHAT_PW).status_code == 503
    assert client.get("/api/chat/agents").status_code == 503


def test_without_any_password_only_this_computer_gets_in():
    app = make_app(office_password_hash="", chat_password_hash="")
    here, elsewhere = TestClient(app), TestClient(app, client=("203.0.113.9", 1))
    assert here.get("/api/state").status_code == 200 and here.get("/api/chat/agents").status_code == 200
    assert elsewhere.get("/api/state").status_code == 401 and elsewhere.get("/api/chat/agents").status_code == 401


def test_on_render_one_visitors_mistakes_dont_lock_out_another():
    client = TestClient(make_app(on_render=True), base_url="https://testserver")
    for _ in range(6):
        last = log_in(client, "nope", headers={"x-forwarded-for": "198.51.100.1, 10.0.0.1"})
    assert "Too many" in last.json()["detail"]
    assert log_in(client, OFFICE_PW, headers={"x-forwarded-for": "198.51.100.1"}).status_code == 401
    ok = log_in(client, OFFICE_PW, headers={"x-forwarded-for": "198.51.100.2"})
    assert ok.status_code == 200
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie


def test_faked_addresses_still_hit_the_total_limit():
    auth = make_auth(pin="24681357", office_hash="", chat_hash="")  # the same counting, without 20 slow hashes
    for i in range(20):
        auth.check_password("nope", f"ip{i}")
    assert "Too many" in auth.check_password("24681357", "fresh")[1]


def test_sessions_expire_and_end_when_the_password_changes():
    now = [1_800_000_000.0]
    auth = make_auth(clock=lambda: now[0])
    token = auth.start_session("chat")
    assert auth.identify(token).role == "chat" and auth.identify("x") is None and auth.identify(None) is None
    changed = Auth(auth.db, office_hash=OFFICE_HASH, chat_hash=hash_password("another-one"), secret="s", clock=auth.clock)
    assert changed.identify(token) is None
    now[0] += SESSION_SECONDS + 1
    assert auth.identify(token) is None
    auth.start_session("chat")
    with auth.db() as db:
        assert len(db.scalars(select(LoginSession)).all()) == 1  # the expired one was cleared away


def test_hashes_hold_no_password_and_a_bad_one_stops_the_start():
    assert OFFICE_PW not in OFFICE_HASH and hash_password(OFFICE_PW) != OFFICE_HASH
    assert password_matches(OFFICE_PW, OFFICE_HASH) and not password_matches(CHAT_PW, OFFICE_HASH)
    for bad in ("plain-password", "scrypt:1:2", "scrypt:3:8:1:AAAA:AAAA", "scrypt:16384:8:1:A:A"):
        with pytest.raises(ValueError, match="CHAT_PASSWORD_HASH"):
            make_auth(chat_hash=bad)


def test_the_three_pages():
    client = TestClient(make_app())
    for path, script in (("/", "login.js"), ("/office", "app.js"), ("/chat", "chat.js")):
        r = client.get(path)
        assert r.status_code == 200 and script in r.text and r.headers["cache-control"] == "no-store"


def test_chat_and_office_show_the_same_agents():
    client = TestClient(make_app())
    log_in(client, OFFICE_PW)
    office = client.get("/api/state").json()["agents"]
    log_in(client, CHAT_PW)
    chat = client.get("/api/chat/agents").json()
    assert [(a["id"], a["person"], a["name"], a["status"]) for a in office] == \
           [(a["id"], a["name"], a["role"], a["status"]) for a in chat]
    assert all(client.get(a["avatar"]).status_code == 200 for a in chat if a["avatar"])


def test_registry_sync_repeats_safely_and_retires_removed_agents(monkeypatch):
    db = open_database(Settings(database_url="sqlite://"))
    for _ in range(2):
        with db.begin() as s:
            registry.sync(s, "Owner")
    monkeypatch.setattr(registry, "AGENTS", [a for a in AGENTS if a.id != "tester"])
    with db.begin() as s:
        registry.sync(s, "Owner")
    with db() as s:
        rows = {a.id: a for a in s.scalars(select(Agent))}
    assert len(rows) == len(AGENTS) and rows["tester"].is_active is False


def test_migrations_match_the_models_and_keep_office_data(tmp_path):
    path = tmp_path / "pa.sqlite3"
    memory = Memory(path)
    memory.add_tasks(None, [{"text": "keep me", "agent": "PA", "priority": "high"}])
    engine = make_engine(database_url(Settings(db_path=path)))
    migrate(engine)
    migrate(engine)  # a second start changes nothing
    with engine.connect() as c:
        context = MigrationContext.configure(
            c, opts={"include_name": lambda n, t, p: t != "table" or n in Base.metadata.tables})
        assert compare_metadata(context, Base.metadata) == []
    assert memory.open_tasks()[0]["text"] == "keep me"
    engine.dispose()


def test_postgres_addresses_use_the_new_driver():
    for url in ("postgres://u:p@h/d", "postgresql://u:p@h/d"):
        assert database_url(Settings(database_url=url)) == "postgresql+psycopg://u:p@h/d"
