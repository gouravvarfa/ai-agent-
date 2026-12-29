"""Shared memory (SQLite): meetings, transcripts, tasks, agent activity, incidents."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from .market import now_ist

SCHEMA = """
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS meeting_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER,
    at TEXT NOT NULL,
    speaker TEXT NOT NULL,          -- 'ceo' or 'pa'
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER,
    created_at TEXT NOT NULL,
    text TEXT NOT NULL,
    agent TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    agent TEXT NOT NULL,
    text TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'info'   -- info / ok / warning / alert
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    title TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    status TEXT NOT NULL DEFAULT 'open'
);
"""


class Memory:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()  # web requests and agent loops share one connection
        with self.lock:
            self.db.executescript(SCHEMA)

    def _now(self) -> str:
        return now_ist().strftime("%Y-%m-%d %H:%M:%S")

    def _write(self, sql: str, params: tuple = ()) -> int:
        with self.lock:
            cur = self.db.execute(sql, params)
            self.db.commit()
            return int(cur.lastrowid or 0)

    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    # ---- meetings ----------------------------------------------------------
    def start_meeting(self) -> int:
        return self._write("INSERT INTO meetings (started_at) VALUES (?)", (self._now(),))

    def end_meeting(self, meeting_id: int, summary: str) -> None:
        self._write("UPDATE meetings SET ended_at=?, summary=? WHERE id=?", (self._now(), summary, meeting_id))

    def add_line(self, meeting_id: int | None, speaker: str, text: str) -> None:
        self._write(
            "INSERT INTO meeting_lines (meeting_id, at, speaker, text) VALUES (?,?,?,?)",
            (meeting_id, self._now(), speaker, text),
        )

    def last_meeting(self) -> dict | None:
        rows = self._rows(
            "SELECT id, started_at, ended_at, summary FROM meetings WHERE ended_at IS NOT NULL ORDER BY id DESC LIMIT 1"
        )
        return rows[0] if rows else None

    def recent_meetings(self, limit: int = 10) -> list[dict]:
        return self._rows(
            "SELECT id, started_at, ended_at, summary FROM meetings WHERE ended_at IS NOT NULL ORDER BY id DESC LIMIT ?",
            (limit,),
        )

    # ---- tasks -------------------------------------------------------------
    def add_tasks(self, meeting_id: int | None, tasks: list[dict]) -> None:
        with self.lock:
            self.db.executemany(
                "INSERT INTO tasks (meeting_id, created_at, text, agent, priority) VALUES (?,?,?,?,?)",
                [(meeting_id, self._now(), t["text"], t["agent"], t["priority"]) for t in tasks],
            )
            self.db.commit()

    def open_tasks(self) -> list[dict]:
        return self._rows("SELECT id, created_at, text, agent, priority FROM tasks WHERE status='open' ORDER BY id")

    def complete_task(self, task_id: int) -> bool:
        with self.lock:
            cur = self.db.execute("UPDATE tasks SET status='done' WHERE id=? AND status='open'", (task_id,))
            self.db.commit()
            return cur.rowcount > 0

    # ---- agent activity ----------------------------------------------------
    def add_activity(self, agent: str, text: str, level: str = "info") -> None:
        self._write("INSERT INTO activity (at, agent, text, level) VALUES (?,?,?,?)", (self._now(), agent, text, level))

    def recent_activity(self, limit: int = 40) -> list[dict]:
        return self._rows("SELECT id, at, agent, text, level FROM activity ORDER BY id DESC LIMIT ?", (limit,))

    # ---- incidents ---------------------------------------------------------
    def open_incident(self, key: str, title: str) -> int:
        return self._write("INSERT INTO incidents (key, title, opened_at) VALUES (?,?,?)", (key, title, self._now()))

    def close_incident(self, incident_id: int) -> None:
        self._write("UPDATE incidents SET status='closed', closed_at=? WHERE id=?", (self._now(), incident_id))

    def open_incidents(self) -> list[dict]:
        return self._rows("SELECT id, key, title, opened_at FROM incidents WHERE status='open' ORDER BY id")

    def recent_incidents(self, limit: int = 10) -> list[dict]:
        return self._rows(
            "SELECT id, key, title, opened_at, closed_at, status FROM incidents ORDER BY id DESC LIMIT ?", (limit,)
        )
