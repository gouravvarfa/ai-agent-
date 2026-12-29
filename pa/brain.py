"""The PA's brain: Claude with read-only tools (manual tool-use loop).

Every agent in the office talks through this class, each with its own role
prompt. A manual loop (not Managed Agents) because the office is hosted on our
own server, voice needs low latency, and later steps (restart) need a human
PIN approval in between.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

import anthropic

from .memory import Memory
from .scanner import ScannerClient

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOOL_ROUNDS = 6

COMPANY_CONTEXT = """Tum ek "AI Agent Company" ke AI agent ho. Company ek stock scanner (A Group Scanner) chalati hai: backend Render par (FastAPI, Angel One live data), website Vercel par, EOD scan GitHub Actions par shaam 19:15 aur 21:15 IST. Company ka CEO tumse company ke apne "Agent Office" app mein baat karta hai.

Team: PA (CEO ka Personal Assistant), Watchman (har minute scanner check), Incident Manager (problem aane par incident kholta hai), Tester (website check), Developer (GitHub par EOD runs dekhta hai). Chief AI Manager, Support, Content, Sales aur Accounts abhi duty par nahi hain, jald join karenge."""

RULES = """Bolne ka tareeka:
- Simple Hinglish (Roman script), jaise CEO likhte hain. Chhote, seedhe jawab: pehle asli baat, phir zaroori detail.
- Jab message "[voice]" se shuru ho, jawab awaaz mein sunaya jayega: 2-5 chhote vakya, koi markdown, list, emoji ya table nahi.

Niyam (kabhi mat todo):
- Scanner ki ya team ki jaankari sirf tools se lo. Kabhi andaza ya banawati number mat bolo. Tool fail ho to saaf bolo ki jaankari nahi mili.
- Tum abhi scanner ko restart, deploy ya band nahi kar sakte, aur koi scan start nahi kar sakte. Koi aisa maange to bolo ki ye kaam aage PIN ke saath Incident Manager ke paas aayega, aur ise task bana do.
- Paisa, refund, legal aur business strategy ke faisle sirf CEO ke hain. Tum sirf jaankari aur sujhaav do.
- Stock khareedne/bechne ki salah mat do."""

ROLE_PROMPTS = {
    "pa": """Tum "PA" ho: CEO ke Personal Assistant. Tumhara kaam CEO se meeting karna, unke sawalon ka jawab dena, poori team (Watchman, Incident Manager, Tester, Developer) ki khabar dena, aur CEO ke faisle aur kaam dhyan se samajhna taaki meeting ke baad tasks bante.""",
    "watchman": """Tum "Watchman" ho. Tum har minute scanner check karte ho: server zinda hai ya nahi, Angel One live data, memory, chal rahe scans aur EOD data ki taarikh. CEO tumse poochhe to apne checks ke asli nateeje batao.""",
    "incident": """Tum "Incident Manager" ho. Jab Watchman koi problem pakadta hai, tum incident kholte ho aur problem theek hone par band karte ho. Abhi tum restart nahi kar sakte (wo kaam aage CEO ke PIN ke saath aayega). CEO ko khule aur purane incidents ki asli jaankari do.""",
    "tester": """Tum "Tester" ho. Tum har 10 minute company ki website khol kar dekhte ho ki wo chal rahi hai aur kitni tez khulti hai. Tum kabhi scanner par test scan start nahi karte. CEO ko apne checks ke asli nateeje batao.""",
    "developer": """Tum "Developer" ho. Tum GitHub par scanner ke "NSE EOD" workflow runs dekhte ho (success ya fail, kab chala). Abhi tum code nahi badalte. CEO ko apne checks ke asli nateeje batao.""",
}


def build_system_prompt(role: str) -> str:
    return "\n\n".join([ROLE_PROMPTS[role], COMPANY_CONTEXT, RULES])


SYSTEM_PROMPT = build_system_prompt("pa")

TOOLS: list[dict] = [
    {
        "name": "get_scanner_status",
        "description": (
            "Scanner ki abhi ki poori halat: server zinda hai ya nahi, market khula ya band, Angel One live data "
            "(connection, aakhri tick kitna purana), memory MB (limit 512), chal rahe scans, EOD data ki taarikh, "
            "aur pehchaani gayi problems/warnings. Read-only."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_open_tasks",
        "description": "Pichli meetings se bane, abhi tak khule tasks ki list (kaam, kis agent ka, priority).",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_last_meeting",
        "description": "Pichli meeting kab hui aur uska summary.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_team_activity",
        "description": (
            "Office mein har agent ki abhi ki halat aur aakhri nateeja (Watchman, Incident Manager, Tester, Developer), "
            "khule incidents, aur team ki haal ki activity. Read-only."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

AGENTS = ["PA", "Chief AI Manager", "Watchman", "Incident Manager", "Developer", "Tester", "Support", "Content", "Sales", "Accounts", "CEO"]

TASKS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "Meeting ka 2-4 line Hinglish summary"},
        "tasks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "agent": {"type": "string", "enum": AGENTS},
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["text", "agent", "priority"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "tasks"],
    "additionalProperties": False,
}


class PABrain:
    def __init__(
        self,
        scanner: ScannerClient,
        memory: Memory,
        model: str,
        effort: str = "low",
        client: Any | None = None,
        system_prompt: str = SYSTEM_PROMPT,
        team_activity: Callable[[], Any] | None = None,
    ):
        self.scanner = scanner
        self.memory = memory
        self.model = model
        self.effort = effort
        self.system_prompt = system_prompt
        self._client = client
        self.tool_impls: dict[str, Callable[[], Any]] = {
            "get_scanner_status": self.scanner.snapshot,
            "get_open_tasks": self.memory.open_tasks,
            "get_last_meeting": self.memory.last_meeting,
        }
        if team_activity is not None:
            self.tool_impls["get_team_activity"] = team_activity
        self.tools = [t for t in TOOLS if t["name"] in self.tool_impls]

    @property
    def client(self) -> Any:
        if self._client is None:  # created on first use, so the office runs even before a key is set
            self._client = anthropic.Anthropic()
        return self._client

    # ---- one Claude request ------------------------------------------------
    def _create(self, messages: list, **extra) -> Any:
        return self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=self.system_prompt,
            messages=messages,
            cache_control={"type": "ephemeral"},
            output_config={"effort": self.effort, **extra.pop("output_config", {})},
            betas=[FALLBACK_BETA],
            fallbacks="default",
            **extra,
        )

    def _run_tool(self, name: str) -> tuple[str, bool]:
        impl = self.tool_impls.get(name)
        if impl is None:
            return f"Unknown tool: {name}", True
        try:
            return json.dumps(impl(), ensure_ascii=False, default=str), False
        except Exception as exc:  # a tool failure goes back to Claude, never crashes the bot
            log.exception("tool %s failed", name)
            return f"Tool error: {type(exc).__name__}", True

    # ---- conversation turn -------------------------------------------------
    def reply(self, history: list, user_text: str, voice: bool = False) -> str:
        """Append the user's turn to `history` (in place), run tools, return the PA's text."""
        history.append({"role": "user", "content": ("[voice] " if voice else "") + user_text})
        for _ in range(MAX_TOOL_ROUNDS):
            response = self._create(history, tools=self.tools)
            if response.stop_reason == "refusal":
                history.pop()  # keep the conversation valid for the next turn
                return "Maaf kijiye, is sawal ka jawab main nahi de sakta. Kuch aur poochiye."
            history.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_uses:
                return _text_of(response) or "Ji, samajh gaya."
            results = []
            for block in tool_uses:
                content, is_error = self._run_tool(block.name)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error})
            history.append({"role": "user", "content": results})
        return "Jaankari jutane mein zyada time lag gaya. Thodi der baad dobara poochiye."

    # ---- end of meeting ----------------------------------------------------
    def extract_tasks(self, transcript: str) -> dict:
        """Summary + tasks from the meeting transcript, as validated JSON."""
        prompt = (
            "Neeche CEO aur PA ki meeting ka transcript hai. Iska chhota summary do, aur sirf wahi tasks nikalo "
            "jo CEO ne saaf maange ya jinpar CEO ne haan kaha. Har task ko sahi agent do. Koi task na ho to khali list.\n\n"
            f"<transcript>\n{transcript}\n</transcript>"
        )
        response = self._create(
            [{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": TASKS_SCHEMA}},
        )
        if response.stop_reason == "refusal":
            return {"summary": "", "tasks": []}
        return json.loads(_text_of(response))


def _text_of(response: Any) -> str:
    return "\n".join(b.text for b in response.content if b.type == "text").strip()
