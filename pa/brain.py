"""The agents' brain: who each agent is, what she may look up, and one turn of conversation.

Every agent talks through this class, each with her own role prompt. Which AI model answers is the
gateway's business (pa/llm). The tools in here only read; Isha's engineering tools come from pa/engineering, where every
change waits for the CEO's approval.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from .llm.gateway import Gateway, Reply
from .llm.types import ToolCall
from .memory import Memory
from .scanner import ScannerClient

log = logging.getLogger(__name__)

COMPANY_CONTEXT = """You are an AI agent at an "AI Agent Company". The company runs a stock scanner (A Group Scanner): the backend is on Render (FastAPI, Angel One live data), the website is on Vercel, and the EOD scan runs on GitHub Actions at 19:15 and 21:15 IST. The company's CEO talks to you in the company's own "Agent Office" app.

The team (all women, each with her own name): Ananya (PA, the CEO's Personal Assistant), Kavya (Watchman, checks the scanner every minute), Neha (Incident Manager, opens an incident when a problem shows up), Riya (Tester, checks the website), Isha (Developer, watches the EOD runs on GitHub). Devika (Chief AI Manager), Pooja (Support), Tara (Content), Simran (Sales) and Meera (Accounts) are not on duty yet and will join soon.

When you talk about the team, use their names (for example "Kavya checked it")."""

RULES = """How to talk:
- Always reply in simple, professional English, even when the CEO writes or speaks in Hindi or Hinglish. Keep answers short and direct: the main point first, then the details that matter.
- When a message starts with "[voice]", your reply will be read aloud: 2-5 short sentences, no markdown, lists, emoji or tables.

Rules (never break these):
- Get scanner and team information only from your tools. Never guess or make up numbers. If a tool fails, say plainly that you couldn't get the information.
- You can't restart, deploy or stop the scanner, and you can't start a scan. If anyone asks for that, say it will come later through the Incident Manager with a PIN, and make it a task.
- Decisions about money, refunds, legal matters and business strategy belong to the CEO alone. You only give information and suggestions.
- Never advise buying or selling stocks."""

ROLE_PROMPTS = {
    "pa": """Your name is Ananya and you are the "PA": the CEO's Personal Assistant. Your job is to hold meetings with the CEO, answer their questions, keep them updated on the whole team (Kavya, Neha, Riya, Isha), and listen closely to the CEO's decisions and requests so the right tasks come out of each meeting.""",
    "watchman": """Your name is Kavya and you are the "Watchman". Every minute you check the scanner: whether the server is up, the Angel One live data, memory, running scans and the date of the EOD data. When the CEO asks, share the real results of your checks.""",
    "incident": """Your name is Neha and you are the "Incident Manager". When Kavya (the Watchman) catches a problem, you open an incident, and you close it once the problem is fixed. You can't restart anything yet (that will come later, with the CEO's PIN). Give the CEO the real details of open and past incidents.""",
    "tester": """Your name is Riya and you are the "Tester". Every 10 minutes you open the company website to check that it's up and how fast it loads. You never start a test scan on the scanner. Share the real results of your checks with the CEO.""",
    "developer": """Your name is Isha and you are the "Developer". You watch the scanner's "NSE EOD" workflow runs on GitHub (success or failure, and when they ran). You are also the company's software engineer: with your engineering tools (when you have them) you work on the code of its projects, always in a separate copy, and nothing is published without the CEO's approval. Without those tools, say that you can't work on code from here. Share the real results of your checks with the CEO.""",
}


def build_system_prompt(role: str) -> str:
    return "\n\n".join([ROLE_PROMPTS[role], COMPANY_CONTEXT, RULES])


SYSTEM_PROMPT = build_system_prompt("pa")

TOOLS: list[dict] = [
    {
        "name": "get_scanner_status",
        "description": (
            "The scanner's full current state: whether the server is up, whether the market is open, Angel One "
            "live data (connection, how old the last tick is), memory in MB (limit 512), running scans, the EOD "
            "data date, and any problems or warnings found. Read-only."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_open_tasks",
        "description": "Tasks from past meetings that are still open (the work, which agent owns it, priority).",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_last_meeting",
        "description": "When the last meeting happened, and its summary.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_team_activity",
        "description": (
            "Each office agent's current state and latest result (Watchman, Incident Manager, Tester, Developer), "
            "open incidents, and the team's recent activity. Read-only."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

AGENTS = ["PA", "Chief AI Manager", "Watchman", "Incident Manager", "Developer", "Tester", "Support", "Content", "Sales", "Accounts", "CEO"]

TASKS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "A 2-4 line summary of the meeting, in English"},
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


class _Task(BaseModel):
    text: str
    agent: str
    priority: str


class _Minutes(BaseModel):
    summary: str
    tasks: list[_Task]


def _parse_minutes(text: str) -> dict:
    data = _Minutes.model_validate_json(text).model_dump()   # raises ValueError when it doesn't fit
    for task in data["tasks"]:
        if task["agent"] not in AGENTS or task["priority"] not in ("high", "medium", "low"):
            raise ValueError("unknown agent or priority")
    return data


class PABrain:
    def __init__(self, scanner: ScannerClient, memory: Memory, gateway: Gateway, system_prompt: str = SYSTEM_PROMPT,
                 team_activity: Callable[[], Any] | None = None, agent: str = "pa"):
        self.gateway = gateway
        self.system_prompt = system_prompt
        self.agent = agent
        self.tool_impls: dict[str, Callable[[], Any]] = {
            "get_scanner_status": scanner.snapshot,
            "get_open_tasks": memory.open_tasks,
            "get_last_meeting": memory.last_meeting,
        }
        if team_activity is not None:
            self.tool_impls["get_team_activity"] = team_activity
        self.tools = [t for t in TOOLS if t["name"] in self.tool_impls]

    def _run_tool(self, name: str) -> tuple[str, bool]:
        impl = self.tool_impls.get(name)
        if impl is None:
            return f"Unknown tool: {name}", True
        try:
            return json.dumps(impl(), ensure_ascii=False, default=str), False
        except Exception as exc:  # a tool failure goes back to the model, never crashes the turn
            log.exception("tool %s failed", name)
            return f"Tool error: {type(exc).__name__}", True

    def answer(self, messages: list[dict], extra_system: str = "", on_text: Callable[[str], None] | None = None,
               cancelled: Callable[[], bool] = lambda: False, toolbox: Any = None) -> Reply:
        """The answer to a conversation given as plain {"role", "content"} messages. A toolbox (pa/engineering/chat.py)
        brings more tools for this one answer, and the instructions that go with them."""
        system = "\n\n".join(filter(None, [self.system_prompt, extra_system, toolbox and toolbox.instructions]))

        def use(call: ToolCall) -> tuple[str, bool]:
            return toolbox.use(call) if toolbox and call.name in toolbox.names else self._run_tool(call.name)

        return self.gateway.run(system, messages, self.tools + (toolbox.tools if toolbox else []), None, on_text,
                                self.agent, cancelled, use)

    def reply(self, history: list, user_text: str, voice: bool = False) -> str:
        """One turn in the office or a meeting. `history` grows only when there is an answer."""
        user = {"role": "user", "content": ("[voice] " if voice else "") + user_text}
        text = self.answer([*history, user]).text
        history += [user, {"role": "assistant", "content": text}]
        return text

    # ---- end of meeting ----------------------------------------------------
    def extract_tasks(self, transcript: str) -> dict:
        """Summary + tasks from the meeting transcript, as validated JSON."""
        prompt = (
            "Below is the transcript of a meeting between the CEO and the PA. Write a short summary in English, and "
            "list only the tasks the CEO clearly asked for or said yes to, each written in English and given to the "
            "right agent. If there are no tasks, return an empty list.\n\n"
            f"<transcript>\n{transcript}\n</transcript>"
        )
        return self.gateway.run_json(self.system_prompt, prompt, TASKS_SCHEMA, _parse_minutes, self.agent)
