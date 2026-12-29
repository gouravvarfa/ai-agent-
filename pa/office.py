"""The Agent Office: every agent, what it is doing right now, and its work loop.

Only agents that really do something are shown as on duty. The rest have a
desk and a profile but say "jald duty par" until their work is built, so the
CEO never sees invented activity.

All checks here are read-only: nothing restarts, deploys or starts a scan.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

import httpx

from .brain import build_system_prompt
from .market import IST, now_ist
from .meeting import MeetingService

log = logging.getLogger(__name__)

WATCH_EVERY = 60          # seconds
TEST_EVERY = 10 * 60
DEV_EVERY = 30 * 60
HEARTBEAT = 30 * 60       # an "all good" line in the activity feed at most this often
CHAT_TURNS_BEFORE_RESET = 20


@dataclass(frozen=True)
class AgentDef:
    id: str
    name: str
    title: str
    zone: str          # front / ops / eng / biz
    initials: str
    color: str
    active: bool
    duty: str


AGENTS: list[AgentDef] = [
    AgentDef("pa", "PA", "Personal Assistant", "front", "PA", "#8b7cf6", True,
             "Aapse meeting karta hai, team ki khabar deta hai, aur meeting ke baad tasks banata hai."),
    AgentDef("manager", "Chief AI Manager", "Team manager", "front", "CM", "#f5a524", False,
             "Agents mein kaam baantega aur sabke kaam par nazar rakhega."),
    AgentDef("watchman", "Watchman", "Scanner monitoring", "ops", "WM", "#34d399", True,
             "Har minute scanner check karta hai: server, live data, memory, scans aur EOD data."),
    AgentDef("incident", "Incident Manager", "Problem handling", "ops", "IM", "#f87171", True,
             "Watchman problem pakde to incident kholta hai, aur theek hone par band karta hai."),
    AgentDef("developer", "Developer", "GitHub aur code", "eng", "DV", "#60a5fa", True,
             "GitHub par scanner ke NSE EOD workflow runs dekhta hai (har 30 minute)."),
    AgentDef("tester", "Tester", "Website testing", "eng", "QA", "#22d3ee", True,
             "Har 10 minute website khol kar dekhta hai ki wo chal rahi hai aur kitni tez hai."),
    AgentDef("support", "Support", "Customer support", "biz", "SP", "#f472b6", False,
             "Customers ke sawalon ka jawab dega."),
    AgentDef("content", "Content", "Posts aur content", "biz", "CT", "#c084fc", False,
             "Social media aur website ke liye content banayega."),
    AgentDef("sales", "Sales", "Naye customers", "biz", "SL", "#fb923c", False,
             "Naye customers dhoondhega aur follow-up karega."),
    AgentDef("accounts", "Accounts", "Hisaab-kitaab", "biz", "AC", "#2dd4bf", False,
             "Kharcha aur kamaai ka hisaab rakhega."),
]
BY_ID = {a.id: a for a in AGENTS}
ROLE_OF = {"pa": "pa", "watchman": "watchman", "incident": "incident", "tester": "tester", "developer": "developer"}


@dataclass
class AgentRuntime:
    defn: AgentDef
    status: str = "on_duty"       # on_duty / working / warning / alert / off
    bubble: str = ""
    last_at: str | None = None
    next_at: float | None = None
    checks: int = 0
    busy: str | None = None       # set while answering the CEO

    def view(self) -> dict:
        status, bubble = self.status, self.bubble
        if self.busy:
            status, bubble = "working", self.busy
        d = self.defn
        return {
            "id": d.id, "name": d.name, "title": d.title, "zone": d.zone, "initials": d.initials,
            "color": d.color, "active": d.active, "duty": d.duty, "status": status, "bubble": bubble,
            "last_at": self.last_at, "next_at": self.next_at, "checks": self.checks,
        }


class OfficeError(RuntimeError):
    pass


def _key(text: str) -> str:
    """Stable name of a problem/warning, without the changing numbers in it."""
    return text.split("(")[0].split(":")[0].strip()


class Office:
    def __init__(self, settings: Any, scanner: Any, memory: Any,
                 brain_factory: Callable[[str, Callable[[], Any]], Any],
                 http: httpx.Client | None = None, clock: Callable[[], datetime] = now_ist):
        self.settings, self.scanner, self.memory = settings, scanner, memory
        self.clock = clock
        self.http = http or httpx.Client(timeout=10, follow_redirects=True)
        self.lock = threading.Lock()
        self.agents = {a.id: AgentRuntime(a) for a in AGENTS}
        for a in self.agents.values():
            if not a.defn.active:
                a.status, a.bubble = "off", "Jald duty par"
        self._brain_factory = brain_factory
        self._brains: dict[str, Any] = {}
        self.chats: dict[str, list] = {}
        self.latest_snapshot: dict | None = None
        self._logged: dict[str, tuple[Any, float]] = {}
        self._last_run_id: Any = None
        self.meeting = MeetingService(self.brain_for("pa"), memory,
                                      on_event=lambda text, level="info": self.log("pa", text, level))
        self.agents["pa"].bubble = "Aapke liye taiyaar"
        self.agents["watchman"].bubble = "Pehla check shuru hone wala hai"
        self.agents["incident"].bubble = "Koi khula incident nahi"
        self.agents["tester"].bubble = "Pehla website check jald"
        self.agents["developer"].bubble = "Pehla GitHub check jald"

    # ---- helpers -------------------------------------------------------------
    def now_hms(self) -> str:
        return self.clock().astimezone(IST).strftime("%H:%M:%S")

    def log(self, agent_id: str, text: str, level: str = "info") -> None:
        self.memory.add_activity(agent_id, text, level)

    def _log_on_change(self, agent_id: str, signature: Any, text: str, level: str) -> None:
        last = self._logged.get(agent_id)
        now = time.time()
        if last is None or last[0] != signature or now - last[1] >= HEARTBEAT:
            self._logged[agent_id] = (signature, now)
            self.log(agent_id, text, level)

    def _result(self, agent_id: str, status: str, bubble: str) -> None:
        with self.lock:
            a = self.agents[agent_id]
            a.status, a.bubble, a.last_at = status, bubble, self.now_hms()
            a.checks += 1

    def brain_for(self, agent_id: str) -> Any:
        if agent_id not in self._brains:
            self._brains[agent_id] = self._brain_factory(build_system_prompt(ROLE_OF[agent_id]), self.team_activity)
        return self._brains[agent_id]

    # ---- Watchman + Incident Manager ----------------------------------------------
    def watchman_check(self) -> dict:
        with self.lock:
            self.agents["watchman"].status = "working"
            self.agents["watchman"].bubble = "Scanner check kar raha hoon…"
        snap = self.scanner.snapshot()
        self.latest_snapshot = snap
        problems, warnings = snap.get("problems") or [], snap.get("warnings") or []
        if problems:
            status, bubble, level = "alert", problems[0], "alert"
        elif warnings:
            status, bubble, level = "warning", warnings[0], "warning"
        else:
            srv = snap.get("server") or {}
            mb = (snap.get("memory") or {}).get("memory_mb")
            bits = ["Sab theek ✓"]
            if srv.get("response_seconds") is not None:
                bits.append(f"server {srv['response_seconds']}s")
            if mb is not None:
                bits.append(f"{mb:.0f} MB" if isinstance(mb, (int, float)) else f"{mb} MB")
            status, bubble, level = "on_duty", " · ".join(bits), "ok"
        self._result("watchman", status, bubble)
        signature = (snap.get("overall"), tuple(sorted({_key(p) for p in problems})),
                     tuple(sorted({_key(w) for w in warnings})))
        feed = "Scanner check: sab theek" if level == "ok" else bubble
        self._log_on_change("watchman", signature, feed, level)
        self._update_incidents(problems)
        return snap

    def _update_incidents(self, problems: list[str]) -> None:
        current = {_key(p): p for p in problems}
        open_now = {i["key"]: i for i in self.memory.open_incidents()}
        for key, text in current.items():
            if key not in open_now:
                incident_id = self.memory.open_incident(key, text)
                self.log("incident", f"Incident #{incident_id} khola: {text}", "alert")
        for key, inc in open_now.items():
            if key not in current:
                self.memory.close_incident(inc["id"])
                self.log("incident", f"Incident #{inc['id']} band: problem theek ho gayi", "ok")
        still_open = self.memory.open_incidents()
        if still_open:
            first = still_open[0]
            more = f" (+{len(still_open) - 1} aur)" if len(still_open) > 1 else ""
            self._result("incident", "alert", f"Incident #{first['id']}: {first['title']}{more}")
        else:
            self._result("incident", "on_duty", "Koi khula incident nahi")

    # ---- Tester -----------------------------------------------------------------
    def tester_check(self) -> None:
        url = self.settings.site_url
        with self.lock:
            self.agents["tester"].status = "working"
            self.agents["tester"].bubble = "Website khol kar dekh raha hoon…"
        started = time.perf_counter()
        try:
            resp = self.http.get(url)
            seconds = time.perf_counter() - started
            if resp.status_code == 200 and seconds <= 3:
                status, bubble, level = "on_duty", f"Website chal rahi hai ✓ · {seconds:.1f}s", "ok"
            elif resp.status_code == 200:
                status, bubble, level = "warning", f"Website slow hai: {seconds:.1f}s", "warning"
            else:
                status, bubble, level = "alert", f"Website nahi khuli (HTTP {resp.status_code})", "alert"
        except httpx.HTTPError as exc:
            status, bubble, level = "alert", f"Website nahi khuli ({type(exc).__name__})", "alert"
        self._result("tester", status, bubble)
        self._log_on_change("tester", (status, bubble if level != "ok" else ""),
                            "Website test: sab theek" if level == "ok" else bubble, level)

    # ---- Developer ----------------------------------------------------------------
    def developer_check(self) -> None:
        repo = self.settings.github_repo
        with self.lock:
            self.agents["developer"].status = "working"
            self.agents["developer"].bubble = "GitHub par EOD runs dekh raha hoon…"
        try:
            resp = self.http.get(f"https://api.github.com/repos/{repo}/actions/runs",
                                 params={"per_page": 10}, headers={"Accept": "application/vnd.github+json"})
        except httpx.HTTPError as exc:
            self._result("developer", "warning", f"GitHub tak nahi pahuncha ({type(exc).__name__})")
            return
        if resp.status_code in (403, 429):
            self._result("developer", "warning", "GitHub ne abhi limit lagayi, thodi der baad dekhunga")
            return
        if resp.status_code != 200:
            self._result("developer", "warning", f"GitHub se jawab nahi mila (HTTP {resp.status_code})")
            return
        runs = [r for r in resp.json().get("workflow_runs", []) if "EOD" in (r.get("name") or "").upper()]
        if not runs:
            self._result("developer", "on_duty", "Koi EOD run nahi mila")
            return
        run = runs[0]
        when = _ist_label(run.get("created_at"))
        name = run.get("name") or "EOD"
        if run.get("status") != "completed":
            status, bubble, level = "working", f"{name} run abhi chal raha hai ({when})", "info"
        elif run.get("conclusion") == "success":
            status, bubble, level = "on_duty", f"{name}: aakhri run success ✓ · {when}", "ok"
        else:
            status, bubble, level = "alert", f"{name} run FAIL hua ({run.get('conclusion')}) · {when}", "alert"
        self._result("developer", status, bubble)
        if run.get("id") != self._last_run_id and run.get("status") == "completed":
            self._last_run_id = run.get("id")
            self.log("developer", bubble, level)

    # ---- for the PA's tool and the UI ---------------------------------------------
    def team_activity(self) -> dict:
        return {
            "agents": [
                {"name": a.defn.name, "on_duty": a.defn.active, "status": a.status, "last_result": a.bubble,
                 "last_check_ist": a.last_at}
                for a in self.agents.values()
            ],
            "open_incidents": self.memory.open_incidents(),
            "recent_activity": [
                {"at": r["at"], "agent": BY_ID.get(r["agent"], AGENTS[0]).name, "text": r["text"]}
                for r in self.memory.recent_activity(15)
            ],
        }

    def state(self) -> dict:
        agents = [a.view() for a in self.agents.values()]
        if self.meeting.state.active:
            for a in agents:
                if a["id"] == "pa":
                    a["status"], a["bubble"] = "working", "Meeting mein (CEO ke saath)"
        return {
            "server_time": time.time(),
            "now_ist": self.clock().astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
            "owner": self.settings.owner_name,
            "ai_ready": self.settings.ai_configured,
            "voice": "sarvam" if self.settings.voice_enabled else "browser",
            "scanner": self.latest_snapshot,
            "agents": agents,
            "activity": self.memory.recent_activity(40),
            "incidents": self.memory.open_incidents(),
            "tasks": self.memory.open_tasks(),
            "meeting": self.meeting.status(),
        }

    # ---- talking to one agent -------------------------------------------------------
    def chat(self, agent_id: str, text: str) -> str:
        agent = self.agents.get(agent_id)
        if agent is None:
            raise OfficeError("Aisa koi agent nahi hai.")
        if not agent.defn.active:
            raise OfficeError(f"{agent.defn.name} abhi duty par nahi hai. Jald join karega.")
        history = self.chats.setdefault(agent_id, [])
        if sum(1 for m in history if m["role"] == "user" and isinstance(m["content"], str)) >= CHAT_TURNS_BEFORE_RESET:
            history.clear()  # start fresh instead of cutting old turns out of the conversation
        agent.busy = "Aapke sawal ka jawab de raha hoon…"
        try:
            return self.brain_for(agent_id).reply(history, text)
        finally:
            agent.busy = None

    def reset_chat(self, agent_id: str) -> None:
        self.chats.pop(agent_id, None)

    # ---- background work --------------------------------------------------------------
    async def run(self) -> None:
        self.log("pa", "Office khula. Watchman, Incident Manager, Tester aur Developer duty par hain.", "info")
        await asyncio.gather(
            self._loop("watchman", WATCH_EVERY, self.watchman_check, first_delay=1),
            self._loop("tester", TEST_EVERY, self.tester_check, first_delay=4),
            self._loop("developer", DEV_EVERY, self.developer_check, first_delay=7),
        )

    async def _loop(self, agent_id: str, every: int, fn: Callable[[], Any], first_delay: float) -> None:
        self.agents[agent_id].next_at = time.time() + first_delay
        await asyncio.sleep(first_delay)
        while True:
            self.agents[agent_id].next_at = None
            try:
                await asyncio.to_thread(fn)
            except Exception:
                log.exception("%s check failed", agent_id)
                self._result(agent_id, "warning", "Check mein error aaya, agli baar phir koshish karunga")
            self.agents[agent_id].next_at = time.time() + every
            await asyncio.sleep(every)


def _ist_label(iso: str | None) -> str:
    if not iso:
        return "pata nahi"
    try:
        moment = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(IST)
    except ValueError:
        return iso
    return moment.strftime("%d %b %H:%M")
