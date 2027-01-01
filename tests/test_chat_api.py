"""Conversations, groups, messages, receipts, unread counts and search."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from pa.chat.service import ChatError, deliver_waiting, find_mentions
from pa.models import AccessRole, Agent, ConversationMember, User

from test_auth_roles import make_app

NO_PASSWORDS = {"office_password_hash": "", "chat_password_hash": ""}  # open on this computer: no slow hashing here


@pytest.fixture
def app():
    return make_app(**NO_PASSWORDS)


@pytest.fixture
def client(app):
    return TestClient(app)


def direct(client, agent="developer"):
    return client.post("/api/chat/conversations", json={"type": "direct", "agent_id": agent}).json()


def group(client, title="Engineering Team", agents=("developer", "tester")):
    r = client.post("/api/chat/conversations", json={"type": "group", "title": title, "agent_ids": list(agents)})
    assert r.status_code == 200, r.text
    return r.json()


def send(client, conv, body, client_id=None):
    send.n += 1
    return client.post(f"/api/chat/conversations/{conv['id']}/messages",
                       json={"body": body, "client_id": client_id or f"client-{send.n:06}"})


send.n = 0


def test_one_direct_chat_per_agent_with_history(client):
    conv = direct(client)
    assert direct(client)["id"] == conv["id"] and direct(client, "tester")["id"] != conv["id"]
    sent = send(client, conv, "  Hello\nIsha  ").json()
    assert sent["body"] == "Hello\nIsha" and sent["status"] == "delivered" and sent["agent_id"] is None
    page = client.get(f"/api/chat/conversations/{conv['id']}/messages").json()
    assert [m["body"] for m in page["messages"]] == ["Hello\nIsha"] and page["more"] is False
    top = client.get("/api/chat/conversations").json()[0]
    assert top["id"] == conv["id"] and top["last_message"]["id"] == sent["id"] and top["unread"] == 0
    assert client.post("/api/chat/conversations", json={"type": "direct", "agent_id": "nobody"}).status_code == 404


def test_pages_of_history(client):
    conv = direct(client)
    ids = [send(client, conv, f"m{i}").json()["id"] for i in range(12)]
    get = lambda q: client.get(f"/api/chat/conversations/{conv['id']}/messages?{q}").json()  # noqa: E731
    last = get("limit=5")
    assert [m["id"] for m in last["messages"]] == ids[7:] and last["more"]
    assert [m["id"] for m in get(f"limit=5&before={ids[7]}")["messages"]] == ids[2:7]
    assert get(f"limit=5&before={ids[2]}")["more"] is False
    newer = get(f"limit=5&after={ids[1]}")
    assert [m["id"] for m in newer["messages"]] == ids[2:7] and newer["more"]


def test_a_repeated_send_is_saved_once(client):
    conv = direct(client)
    first, again = send(client, conv, "once", "same-client-id"), send(client, conv, "once", "same-client-id")
    assert first.json() == again.json()
    assert len(client.get(f"/api/chat/conversations/{conv['id']}/messages").json()["messages"]) == 1


def test_empty_and_too_long_messages_are_refused(client):
    conv = direct(client)
    assert send(client, conv, "   ").status_code == 422 and send(client, conv, "x" * 4001).status_code == 422


def test_groups_rename_members_and_mentions(client):
    conv = group(client)
    url = f"/api/chat/conversations/{conv['id']}"
    assert conv["agent_ids"] == ["developer", "tester"] and conv["title"] == "Engineering Team"
    assert send(client, conv, "@isha please look, @Kavya too. mail@riya.com").json()["mentions"] == ["developer"]
    assert client.patch(url, json={"title": "  Core  "}).json()["title"] == "Core"
    assert client.patch(url, json={"title": "  "}).status_code == 422
    for _ in range(2):   # adding twice is harmless
        assert client.post(url + "/members", json={"agent_id": "watchman"}).json()["agent_ids"][-1] == "watchman"
    assert client.delete(url + "/members/tester").json()["agent_ids"] == ["developer", "watchman"]
    assert client.delete(url + "/members/tester").status_code == 404
    assert "tester" in client.post(url + "/members", json={"agent_id": "tester"}).json()["agent_ids"]
    for agent in ("tester", "watchman"):
        client.delete(f"{url}/members/{agent}")
    assert client.delete(url + "/members/developer").status_code == 400
    assert client.post("/api/chat/conversations", json={"type": "group", "title": "x", "agent_ids": []}).status_code == 422
    assert client.patch(f"/api/chat/conversations/{direct(client)['id']}", json={"title": "x"}).status_code == 400


def test_names_inside_other_words_are_not_mentions():
    names = {"a": "Riya", "b": "Isha"}
    assert find_mentions("@Riyansh and x@Isha", names) == [] and find_mentions("(@riya, @ISHA!)", names) == ["a", "b"]


def test_an_agent_who_has_not_joined_gets_messages_later(client, app):
    conv = direct(client, "sales")
    assert send(client, conv, "Welcome").json()["status"] == "sent"
    status = lambda: client.get("/api/chat/conversations").json()[0]["last_message"]["status"]  # noqa: E731
    with app.state.db.begin() as db:
        deliver_waiting(db)
    assert status() == "sent"
    with app.state.db.begin() as db:
        db.execute(update(Agent).where(Agent.id == "sales").values(is_active=True))
        deliver_waiting(db)
    assert status() == "delivered"


def test_agent_replies_count_as_unread_until_read(client, app):
    conv, chat = group(client), app.state.chat
    mine = send(client, conv, "Status?").json()
    chat.agent_read(conv["id"], "developer", mine["id"])
    view = lambda: client.get("/api/chat/conversations").json()[0]  # noqa: E731
    assert view()["last_message"]["status"] == "delivered"   # only one of the two has read it
    chat.agent_read(conv["id"], "tester", mine["id"])
    assert view()["last_message"]["status"] == "read"
    one, two = chat.agent_says(conv["id"], "developer", "All fine"), chat.agent_says(conv["id"], "tester", "Yes")
    assert view()["unread"] == 2 and view()["last_message"]["agent_id"] == "tester"
    read = lambda i: client.post(f"/api/chat/conversations/{conv['id']}/read", json={"message_id": i}).json()  # noqa: E731
    assert read(one["id"]) == {"message_id": one["id"]} and view()["unread"] == 1
    assert read(10 ** 9) == {"message_id": two["id"]} and view()["unread"] == 0
    assert read(one["id"]) == {"message_id": two["id"]}   # never goes backwards
    with pytest.raises(ChatError):
        chat.agent_says(conv["id"], "sales", "I'm not in this group")


def test_the_responder_hears_who_is_on_duty_and_mentioned(client, app):
    heard = []
    app.state.chat.responder = type("R", (), {"on_message": lambda self, m: heard.append(m)})()
    conv = group(client, agents=("developer", "sales"))
    send(client, conv, "@Isha hi", "same-client-id")
    send(client, conv, "@Isha hi", "same-client-id")
    assert len(heard) == 1 and heard[0].agent_ids == ("developer",) and heard[0].mentioned == ("developer",)


def test_search(client):
    a, b = direct(client), direct(client, "tester")
    send(client, a, "Deploy at 100% speed")
    send(client, b, "deploy later")
    find = lambda q, **k: [m["body"] for m in client.get("/api/chat/search", params={"q": q, **k}).json()]  # noqa: E731
    assert find("DEPLOY") == ["deploy later", "Deploy at 100% speed"]
    assert find("deploy", conversation_id=a["id"]) == ["Deploy at 100% speed"]
    assert find("0%") == ["Deploy at 100% speed"] and find("%") == ["Deploy at 100% speed"] and find("_") == [] and find(" ") == []


def test_other_peoples_conversations_stay_closed(client, app):
    chat = app.state.chat
    with app.state.db.begin() as db:
        role = db.query(AccessRole).filter_by(code="chat").one()
        other = User(display_name="Someone else", role_id=role.id)
        db.add(other)
        db.flush()
        other_id = other.id
    theirs = chat.create_group(other_id, "Secret", ["developer"])
    chat.send(other_id, theirs["id"], "secret plan", "client-secret")
    url = f"/api/chat/conversations/{theirs['id']}"
    assert client.get("/api/chat/conversations").json() == []
    assert client.get(url + "/messages").status_code == 404 and send(client, theirs, "hi").status_code == 404
    assert client.post(url + "/read", json={"message_id": 1}).status_code == 404
    assert client.patch(url, json={"title": "Mine"}).status_code == 404
    assert client.delete(url + "/members/developer").status_code == 404
    assert client.get("/api/chat/search?q=secret").json() == []
    with app.state.db() as db:
        assert db.query(ConversationMember).filter_by(conversation_id=theirs["id"]).count() == 2
