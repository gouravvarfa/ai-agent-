"""The live connection: tickets, delivery to every open window, typing, receipts, being turned away."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from pa.auth import Identity
from pa.chat.ws import TICKET_SECONDS, Tickets

from test_auth_roles import CHAT_PW, log_in, make_app
from test_chat_api import NO_PASSWORDS, direct, send


@pytest.fixture
def app():
    return make_app(**NO_PASSWORDS)


@pytest.fixture
def client(app):
    with TestClient(app) as c:   # one event loop for all connections, as on the real server
        yield c


def ticket(client):
    return client.post("/api/chat/ws-ticket").json()["ticket"]


def live(client, conv_id, with_ticket=None):
    return client.websocket_connect(f"/ws/chat/{conv_id}?ticket={with_ticket or ticket(client)}")


def closed_with(ws):
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_json()
    return e.value.code


def test_everything_reaches_every_open_window(client, app):
    conv, chat = direct(client), app.state.chat
    with live(client, conv["id"]) as one, live(client, conv["id"]) as two:
        assert one.receive_json() == two.receive_json() == {"type": "ready"}
        sent = send(client, conv, "Hello").json()
        assert one.receive_json() == two.receive_json() == {"type": "message", "message": sent}
        saved = client.get(f"/api/chat/conversations/{conv['id']}/messages").json()["messages"]
        assert saved == [sent]

        chat.agent_typing(conv["id"], "developer")
        assert one.receive_json()["typing"] is True
        chat.agent_read(conv["id"], "developer", sent["id"])
        assert one.receive_json()["statuses"] == {str(sent["id"]): "read"}
        chat.agent_says(conv["id"], "developer", "Hi!")
        assert one.receive_json()["typing"] is False and one.receive_json()["message"]["body"] == "Hi!"
        for _ in range(4):
            two.receive_json()

        one.send_json({"type": "typing", "typing": True})   # the other window hears it, this one doesn't
        assert two.receive_json()["user_id"] == client.get("/api/chat/me").json()["id"]
        one.send_json({"type": "ping"})
        assert one.receive_json() == {"type": "pong"}


def test_group_changes_and_reads_are_live(client):
    conv = client.post("/api/chat/conversations", json={"type": "group", "title": "A", "agent_ids": ["pa"]}).json()
    with live(client, conv["id"]) as ws:
        ws.receive_json()
        client.patch(f"/api/chat/conversations/{conv['id']}", json={"title": "B"})
        assert ws.receive_json()["conversation"]["title"] == "B"
        client.post(f"/api/chat/conversations/{conv['id']}/read", json={"message_id": 5})
        assert ws.receive_json()["type"] == "read"


def test_messages_stay_in_their_own_conversation(client):
    a, b = direct(client), direct(client, "tester")
    with live(client, a["id"]) as ws:
        ws.receive_json()
        send(client, b, "for Riya")
        mine = send(client, a, "for Isha").json()
        assert ws.receive_json()["message"] == mine


def test_a_ticket_is_needed_and_works_once(client):
    conv, t = direct(client), ticket(client)
    with live(client, conv["id"], "made-up") as ws:
        assert closed_with(ws) == 4401
    with live(client, conv["id"], t) as ws:
        assert ws.receive_json()["type"] == "ready"
    with live(client, conv["id"], t) as ws:
        assert closed_with(ws) == 4401
    with live(client, 999) as ws:
        assert closed_with(ws) == 4404


def test_tickets_run_out():
    now = [0.0]
    tickets = Tickets(clock=lambda: now[0])
    t = tickets.issue(Identity("chat", 1))
    now[0] = TICKET_SECONDS + 1
    assert tickets.redeem(t) is None


def test_rubbish_ends_only_its_own_connection(client):
    conv = direct(client)
    with live(client, conv["id"]) as good, live(client, conv["id"]) as bad:
        good.receive_json(), bad.receive_json()
        bad.send_text("not json")
        sent = send(client, conv, "still here").json()
        assert good.receive_json()["message"] == sent


def test_logout_closes_live_connections_and_the_address_comes_from_render():
    app = make_app(public_url="https://office.example.com")
    with TestClient(app) as client:
        assert client.post("/api/chat/ws-ticket").status_code == 401
        log_in(client, CHAT_PW)
        assert client.post("/api/chat/ws-ticket").json()["base"] == "wss://office.example.com"
        with live(client, direct(client)["id"]) as ws:
            assert ws.receive_json()["type"] == "ready"
            client.post("/api/logout")
            assert closed_with(ws) == 4401
