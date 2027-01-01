"""Office agents, incidents, meetings and the PIN lock, with fake Claude and fake internet."""
import time
from types import SimpleNamespace as NS

import httpx
import pytest

from pa import registry
from pa.auth import Auth
from pa.brain import PABrain, build_system_prompt
from pa.config import Settings
from pa.db import open_database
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
        return {"summary": "The scanner is fine.", "tasks": [{"text": "Check the memory", "agent": "Watchman", "priority": "high"}]}


OK_SNAP = {"overall": "ok", "problems": [], "warnings": [], "server": {"ok": True, "response_seconds": 0.5},
           "memory": {"memory_mb": 216}, "live": {}, "eod": {}, "market_open": False}


def make_office(snapshots=None, routes=None):
    snaps = list(snapshots or [OK_SNAP])
    scanner = NS(snapshot=lambda: snaps.pop(0) if len(snaps) > 1 else snaps[0])
    prompts = []

    def factory(system_prompt, team_activity, agent):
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


def problem_snap(text="Scanner server not responding (HTTP 503)"):
    return dict(OK_SNAP, overall="problem", problems=[text])


# ---------------------------------------------------------------- watchman + incidents
def test_watchman_opens_and_closes_incident():
    office, _ = make_office([problem_snap(), problem_snap("Scanner server not responding (timeout)"), OK_SNAP])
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
    assert any("Opened incident #1" in t for t in texts) and any("Closed incident #1" in t for t in texts)


def test_watchman_does_not_flood_the_feed():
    office, _ = make_office([OK_SNAP])
    for _ in range(5):
        office.watchman_check()
    watchman_lines = [a for a in office.memory.recent_activity() if a["agent"] == "watchman"]
    assert len(watchman_lines) == 1
    assert office.agents["watchman"].checks == 5
    assert office.agents["watchman"].bubble.startswith("All good")
    assert office.agents["watchman"].short == "All good ✓"  # the office bubble stays short


# ---------------------------------------------------------------- tester + developer
def runs(conclusion="success", status="completed", run_id=1):
    return httpx.Response(200, json={"workflow_runs": [
        {"id": run_id, "name": "NSE EOD", "status": status, "conclusion": conclusion, "created_at": "2026-12-29T13:56:54Z"}]})


def test_tester_and_developer_report_real_results():
    office, _ = make_office(routes={"vercel.app": httpx.Response(200, text="<html>"), "api.github.com": runs()})
    office.tester_check()
    office.developer_check()
    assert office.agents["tester"].status == "on_duty" and "Website is up" in office.agents["tester"].bubble
    dev = office.agents["developer"]
    assert dev.status == "on_duty" and "succeeded" in dev.bubble and "29 Dec 19:26" in dev.bubble
    view = {a["id"]: a for a in office.state()["agents"]}
    assert view["developer"]["short"] == "EOD run succeeded ✓" and view["tester"]["short"] == "Website OK ✓"


def test_failed_eod_run_is_an_alert_and_rate_limit_is_not():
    office, _ = make_office(routes={"api.github.com": runs(conclusion="failure", run_id=7)})
    office.developer_check()
    assert office.agents["developer"].status == "alert" and office.agents["developer"].short == "EOD run FAILED!"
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
        assert agents[agent_id]["status"] == "off" and agents[agent_id]["bubble"] == "Joining soon"
    with pytest.raises(OfficeError):
        office.chat("support", "hello")


def test_chat_uses_the_agents_own_role():
    office, prompts = make_office()
    assert office.chat("watchman", "aakhri check kab hua?").startswith("jawab:")
    assert any("Your name is Kavya and you are the \"Watchman\"" in p for p in prompts)
    assert len(office.chats["watchman"]) == 2


def test_every_agent_has_her_own_name_everywhere():
    from pa.brain import COMPANY_CONTEXT
    from pa.office import AGENTS, ROLE_OF

    office, _ = make_office()
    view = {a["id"]: a for a in office.state()["agents"]}
    names = [a.person for a in AGENTS]
    assert all(names) and len(set(names)) == len(names)
    for a in AGENTS:
        assert view[a.id]["person"] == a.person and a.person in COMPANY_CONTEXT
        if a.id in ROLE_OF:   # the agents that can talk introduce themselves by name
            assert f"Your name is {a.person}" in build_system_prompt(ROLE_OF[a.id])
    with pytest.raises(OfficeError, match="Pooja"):
        office.chat("support", "hello")


def test_role_prompts_share_the_safety_rules():
    for role in ("pa", "watchman", "incident", "tester", "developer"):
        prompt = build_system_prompt(role)
        assert "can't restart, deploy or stop the scanner" in prompt and "[voice]" in prompt


def test_team_activity_tool_is_offered_to_the_ai():
    calls = []
    gateway = NS(run=lambda system, messages, tools, *rest: calls.append(tools) or NS(text="ok"))
    brain = PABrain(NS(snapshot=lambda: {}), Memory(":memory:"), gateway, team_activity=lambda: {"agents": []})
    brain.reply([], "team kaisi hai")
    assert "get_team_activity" in [t["name"] for t in calls[0]]


# ---------------------------------------------------------------- meeting
def test_full_meeting_flow_saves_tasks_only_after_yes():
    memory, brain = Memory(":memory:"), FakeBrain()
    m = MeetingService(brain, memory)
    brief = m.start(voice=True)
    assert m.state.active and brain.replies[0][0].startswith("The meeting has started. Brief me")
    m.say("memory par nazar rakho", voice=True)
    assert brain.replies[1][2] == 2  # the meeting's history is carried over
    result = m.end()
    assert result["tasks"][0]["agent"] == "Watchman" and not m.state.active
    assert memory.open_tasks() == []  # nothing saved before the CEO says yes
    assert m.confirm(True) == {"saved": 1}
    assert [t["text"] for t in memory.open_tasks()] == ["Check the memory"]
    assert memory.last_meeting()["summary"] == "The scanner is fine."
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
def pin_auth(pin, secret="", db=None, **kwargs):
    if db is None:
        db = open_database(Settings(database_url="sqlite://"))
        with db.begin() as s:
            registry.sync(s, "Owner")
    return Auth(db, pin, secret=secret, **kwargs)


def test_pin_lockout_and_unlock_after_window():
    now = [1000.0]
    auth = pin_auth("24681357", "secret", clock=lambda: now[0])
    for _ in range(5):
        assert auth.check_password("0000", "1.2.3.4")[0] is None
    role, msg = auth.check_password("24681357", "1.2.3.4")
    assert role is None and "15 minute" in msg
    now[0] += 16 * 60
    assert auth.check_password("24681357", "1.2.3.4") == ("office", "")


def test_session_token_expires_and_pin_change_logs_out():
    now = [5000.0]
    auth = pin_auth("11112222", "secret", clock=lambda: now[0])
    token = auth.start_session("office")
    assert auth.identify(token) and not auth.identify(token + "x") and not auth.identify("junk")
    assert not pin_auth("99998888", "secret", db=auth.db, clock=lambda: now[0]).identify(token)
    now[0] += 8 * 24 * 3600
    assert not auth.identify(token)


def test_without_pin_only_this_computer_and_never_on_render():
    local = pin_auth("")
    assert local.open_locally("127.0.0.1") and not local.open_locally("49.36.1.2")
    render = pin_auth("", on_render=True)
    assert render.misconfigured and not render.open_locally("127.0.0.1")
