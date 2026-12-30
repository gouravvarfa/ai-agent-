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
    "developer": """Your name is Isha and you are the "Developer". You watch the scanner's "NSE EOD" workflow runs on GitHub (success or failure, and when they ran). You don't change any code yet. Share the real results of your checks with the CEO.""",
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
                return "Sorry, I can't answer that. Please ask me something else."
            history.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_uses:
                return _text_of(response) or "Understood."
            results = []
            for block in tool_uses:
                content, is_error = self._run_tool(block.name)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error})
            history.append({"role": "user", "content": results})
        return "Gathering the information took too long. Please ask again in a moment."

    # ---- end of meeting ----------------------------------------------------
    def extract_tasks(self, transcript: str) -> dict:
        """Summary + tasks from the meeting transcript, as validated JSON."""
        prompt = (
            "Below is the transcript of a meeting between the CEO and the PA. Write a short summary in English, and "
            "list only the tasks the CEO clearly asked for or said yes to, each written in English and given to the "
            "right agent. If there are no tasks, return an empty list.\n\n"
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
