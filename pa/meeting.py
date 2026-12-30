"""Meeting with the PA: brief at the start, conversation, summary + tasks at the end.

Tasks are saved only after the CEO says yes.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from .market import now_ist

BRIEF_PROMPT = (
    "The meeting has started. Brief me: (1) how the scanner is doing right now, (2) what the team caught and "
    "which tasks are open, (3) which decisions you need from me (yes/no ones). Keep it short."
)


@dataclass
class MeetingState:
    meeting_id: int | None = None
    started_at: str | None = None
    history: list = field(default_factory=list)
    transcript: list[dict] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return self.meeting_id is not None


class MeetingService:
    def __init__(self, brain: Any, memory: Any, on_event: Any = None):
        self.brain, self.memory = brain, memory
        self.on_event = on_event or (lambda text, level="info": None)
        self.state = MeetingState()
        self.pending: dict | None = None  # summary + tasks waiting for the CEO's yes/no
        self.lock = threading.Lock()      # one meeting, one speaker at a time

    def status(self) -> dict:
        return {
            "active": self.state.active,
            "started_at": self.state.started_at,
            "transcript": self.state.transcript[-40:],
            "pending": self.pending,
        }

    def start(self, voice: bool) -> dict:
        with self.lock:
            if self.state.active:
                return {"text": "The meeting is already running. Go ahead.", "already": True}
            self.pending = None
            self.state = MeetingState(meeting_id=self.memory.start_meeting(),
                                      started_at=now_ist().strftime("%Y-%m-%d %H:%M:%S"))
            try:
                brief = self.brain.reply(self.state.history, BRIEF_PROMPT, voice=voice)
            except Exception:
                self.state = MeetingState()  # no brief, no meeting: the CEO can simply try again
                raise
            self.on_event("Meeting with the CEO started")   # only once it really has
            self._line("pa", brief)
            return {"text": brief, "already": False}

    def say(self, text: str, voice: bool) -> str:
        with self.lock:
            if not self.state.active:
                raise MeetingError("No meeting is running. Press 'Start meeting' first.")
            self._line("ceo", text)
            answer = self.brain.reply(self.state.history, text, voice=voice)
            self._line("pa", answer)
            return answer

    def end(self) -> dict:
        with self.lock:
            if not self.state.active:
                raise MeetingError("No meeting is running.")
            lines = [f"{'CEO' if l['speaker'] == 'ceo' else 'PA'}: {l['text']}" for l in self.state.transcript]
            result = self.brain.extract_tasks("\n".join(lines))
            summary = result.get("summary") or ""
            tasks = result.get("tasks") or []
            self.memory.end_meeting(self.state.meeting_id, summary)
            self.pending = {"meeting_id": self.state.meeting_id, "summary": summary, "tasks": tasks}
            self.state = MeetingState()
            self.on_event(f"Meeting ended: {_count(len(tasks), 'task')} drafted, waiting for the CEO's OK", "ok")
            return {"summary": summary, "tasks": tasks}

    def confirm(self, save: bool) -> dict:
        with self.lock:
            pending, self.pending = self.pending, None
            if not pending:
                return {"saved": 0}
            if save and pending["tasks"]:
                self.memory.add_tasks(pending["meeting_id"], pending["tasks"])
                self.on_event(f"Saved {_count(len(pending['tasks']), 'new task')}", "ok")
                return {"saved": len(pending["tasks"])}
            return {"saved": 0}

    def _line(self, speaker: str, text: str) -> None:
        self.state.transcript.append({"speaker": speaker, "text": text, "at": now_ist().strftime("%H:%M")})
        self.memory.add_line(self.state.meeting_id, speaker, text)


class MeetingError(RuntimeError):
    pass


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"
