"""Office agents, incidents, meetings and the PIN lock, with fake Claude and fake internet."""
import time
from types import SimpleNamespace as NS

import httpx
import pytest

from pa.auth import Auth
from pa.brain import PABrain, build_system_prompt
from pa.config import Settings
from pa.meeting import MeetingError, MeetingService
from pa.memory import Memory
from pa.office import Office, OfficeError


class FakeBrain:
    def __init__(self, prompt=""):
        self.prompt = prompt
        self.replies = []

    def reply(self, history, text, voice=False):
        self.replies.append((text, voice, len(history)))
        history.append({"role": "user", "content": text})
        history.append({"role": "assistant", "content": "ok"})
        return f"jawab: {text[:30]}"

    def extract_tasks(self, transcript):
        return {"summary": "Scanner theek hai.", "tasks": [{"text": "Memory check karo", "agent": "Watchman", "priority": "high"}]}


OK_SNAP = {"overall": "ok", "problems": [], "warnings": [], "server": {"ok": True, "response_seconds": 0.5},
           "memory": {"memory_mb": 216}, "live": {}, "eod": {}, "market_open": False}


def make_office(snapshots=None, routes=None):
    snaps = list(snapshots or [OK_SNAP])
    scanner = NS(snapshot=lambda: snaps.pop(0) if len(snaps) > 1 else snaps[0])
    prompts = []

    def factory(system_prompt, team_activity):
        prompts.append(system_prompt)
        return FakeBrain(system_prompt)

    def handler(request: httpx.Request) -> httpx.Response:
        for key, value in (routes or {}).items():
            if key in str(request.url):
                return value() if callable(value) else value
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    office = Office(Settings(), scanner, Memory(":memory:"), factory, http=http)
    return office, prompts


def problem_snap(text="Scanner server jawab nahi de raha (HTTP 503)"):
    return dict(OK_SNAP, overall="problem", problems=[text])


# ---------------------------------------------------------------- watchman + incidents
def test_watchman_opens_and_closes_incident():
    office, _ = make_office([problem_snap(), problem_snap("Scanner server jawab nahi de raha (timeout)"), OK_SNAP])
    office.watchman_check()
    state = office.state()
    agents = {a["id"]: a for a in state["agents"]}
    assert agents["watchman"]["status"] == "alert"
    assert agents["incident"]["status"] == "alert" and "Incident #1" in agents["incident"]["bubble"]
    assert len(state["incidents"]) == 1

    office.watchman_check()  # same problem, different detail: still one incident
    assert len(office.memory.open_incidents()) == 1

    office.watchman_check()  # fixed
    agents = {a["id"]: a for a in office.state()["agents"]}
    assert agents["incident"]["status"] == "on_duty" and office.memory.open_incidents() == []
    texts = [a["text"] for a in office.memory.recent_activity()]
    assert any("Incident #1 khola" in t for t in texts) and any("Incident #1 band" in t for t in texts)


def test_watchman_does_not_flood_the_feed():
    office, _ = make_office([OK_SNAP])
    for _ in range(5):
        office.watchman_check()
    watchman_lines = [a for a in office.memory.recent_activity() if a["agent"] == "watchman"]
    assert len(watchman_lines) == 1
    assert office.agents["watchman"].checks == 5
    assert office.agents["watchman"].bubble.startswith("Sab theek")


# ---------------------------------------------------------------- tester + developer
def runs(conclusion="success", status="completed", run_id=1):
    return httpx.Response(200, json={"workflow_runs": [
        {"id": run_id, "name": "NSE EOD", "status": status, "conclusion": conclusion, "created_at": "2026-12-29T13:56:54Z"}]})


def test_tester_and_developer_report_real_results():
    office, _ = make_office(routes={"vercel.app": httpx.Response(200, text="<html>"), "api.github.com": runs()})
    office.tester_check()
    office.developer_check()
    assert office.agents["tester"].status == "on_duty" and "Website chal rahi hai" in office.agents["tester"].bubble
    dev = office.agents["developer"]
    assert dev.status == "on_duty" and "success" in dev.bubble and "29 Dec 19:26" in dev.bubble


def test_failed_eod_run_is_an_alert_and_rate_limit_is_not():
    office, _ = make_office(routes={"api.github.com": runs(conclusion="failure", run_id=7)})
    office.developer_check()
    assert office.agents["developer"].status == "alert"
    assert any("FAIL" in a["text"] for a in office.memory.recent_activity())

    office2, _ = make_office(routes={"api.github.com": httpx.Response(403)})
    office2.developer_check()
    assert office2.agents["developer"].status == "warning"


def test_site_down_is_an_alert():
    office, _ = make_office(routes={"vercel.app": httpx.Response(500)})
    office.tester_check()
    assert office.agents["tester"].status == "alert" and "HTTP 500" in office.agents["tester"].bubble


# ---------------------------------------------------------------- agents not yet on duty
def test_inactive_agents_never_show_invented_work():
    office, _ = make_office()
    agents = {a["id"]: a for a in office.state()["agents"]}
    for agent_id in ("manager", "support", "content", "sales", "accounts"):
        assert agents[agent_id]["status"] == "off" and agents[agent_id]["bubble"] == "Jald duty par"
    with pytest.raises(OfficeError):
        office.chat("support", "hello")


def test_chat_uses_the_agents_own_role():
    office, prompts = make_office()
    assert office.chat("watchman", "aakhri check kab hua?").startswith("jawab:")
    assert any("Tum \"Watchman\" ho" in p for p in prompts)
    assert len(office.chats["watchman"]) == 2


def test_role_prompts_share_the_safety_rules():
    for role in ("pa", "watchman", "incident", "tester", "developer"):
        prompt = build_system_prompt(role)
        assert "restart, deploy ya band nahi kar sakte" in prompt and "[voice]" in prompt


def test_team_activity_tool_is_offered_to_claude():
    calls = []
    fake = NS(beta=NS(messages=NS(create=lambda **kw: calls.append(kw) or NS(stop_reason="end_turn", content=[NS(type="text", text="ok")]))))
    brain = PABrain(NS(snapshot=lambda: {}), Memory(":memory:"), model="claude-opus-5-5", client=fake,
                    team_activity=lambda: {"agents": []})
    brain.reply([], "team kaisi hai")
    assert "get_team_activity" in [t["name"] for t in calls[0]["tools"]]


# ---------------------------------------------------------------- meeting
def test_full_meeting_flow_saves_tasks_only_after_yes():
    memory, brain = Memory(":memory:"), FakeBrain()
    m = MeetingService(brain, memory)
    brief = m.start(voice=True)
    assert m.state.active and brain.replies[0][0].startswith("Meeting shuru. Mujhe brief")
    m.say("memory par nazar rakho", voice=True)
    assert brain.replies[1][2] == 2  # the meeting's history is carried over
    result = m.end()
    assert result["tasks"][0]["agent"] == "Watchman" and not m.state.active
    assert memory.open_tasks() == []  # nothing saved before the CEO says yes
    assert m.confirm(True) == {"saved": 1}
    assert [t["text"] for t in memory.open_tasks()] == ["Memory check karo"]
    assert memory.last_meeting()["summary"] == "Scanner theek hai."
    assert brief["already"] is False


def test_no_discards_tasks_and_say_needs_a_meeting():
    memory = Memory(":memory:")
    m = MeetingService(FakeBrain(), memory)
    with pytest.raises(MeetingError):
        m.say("hello", voice=False)
    m.start(voice=False)
    m.end()
    assert m.confirm(False) == {"saved": 0} and memory.open_tasks() == []


def test_failed_brief_leaves_no_half_meeting():
    class Broken(FakeBrain):
        def reply(self, history, text, voice=False):
            raise TypeError("Could not resolve authentication method")
    m = MeetingService(Broken(), Memory(":memory:"))
    with pytest.raises(TypeError):
        m.start(voice=False)
    assert not m.state.active


# ---------------------------------------------------------------- PIN lock
def test_pin_lockout_and_unlock_after_window():
    now = [1000.0]
    auth = Auth("24681357", "secret", clock=lambda: now[0])
    for _ in range(5):
        assert auth.check_pin("0000", "1.2.3.4")[0] is False
    ok, msg = auth.check_pin("24681357", "1.2.3.4")
    assert ok is False and "15 minute" in msg
    now[0] += 16 * 60
    assert auth.check_pin("24681357", "1.2.3.4") == (True, "")


def test_session_token_expires_and_pin_change_logs_out():
    now = [5000.0]
    auth = Auth("11112222", "secret", clock=lambda: now[0])
    token = auth.make_token()
    assert auth.token_valid(token) and not auth.token_valid(token + "x") and not auth.token_valid("junk")
    assert not Auth("99998888", "secret", clock=lambda: now[0]).token_valid(token)
    now[0] += 8 * 24 * 3600
    assert not auth.token_valid(token)


def test_without_pin_only_this_computer_and_never_on_render():
    local = Auth("", "")
    assert local.allowed(None, "127.0.0.1") and not local.allowed(None, "49.36.1.2")
    render = Auth("", "", on_render=True)
    assert render.misconfigured and not render.allowed(None, "127.0.0.1")
