"""The tool-calling machinery: definitions, a registry, and the one place where a tool is really executed.

A new tool is a function with @registry.tool(...). Where it gets its answer is its own business: this code, GitHub's
API, or some day an MCP server (then the function just passes the call on). Permissions, checks of the arguments,
limits, removal of secrets and the log are the same for all of them.
"""
from __future__ import annotations

import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .errors import EngineeringError, Stopped
from .redact import redact, redact_data

log = logging.getLogger(__name__)
MAX_RESULT = 16_000
MAX_CALLS = 120            # in one go of a task
MAX_SAME = 3               # the same call with the same arguments and no change in between
TYPES = {"string": str, "integer": int, "boolean": bool, "array": list}


@dataclass(frozen=True)
class Param:
    type: str
    description: str
    required: bool = True
    enum: tuple[str, ...] = ()
    max_length: int = 20_000
    items: dict | None = None        # for a list of objects: name -> (type, description, required); otherwise a list of texts


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    level: str                       # view: only looks; run: changes her own copy or runs something in it
    params: dict[str, Param]
    run: Callable[..., str]
    phase: str = ""                  # what the chat shows while it runs
    retry: bool = False              # safe to try once more by itself after an unexpected error

    def spec(self) -> dict:
        properties = {}
        for name, p in self.params.items():
            properties[name] = {"type": p.type, "description": p.description}
            if p.enum:
                properties[name]["enum"] = list(p.enum)
            if p.type == "array":
                properties[name]["items"] = {"type": "string"} if p.items is None else {
                    "type": "object", "properties": {k: {"type": "array", "description": d, "items": {"type": t[1:-1]}} if t[0] == "[" else {"type": t, "description": d}
                                                     for k, (t, d, _) in p.items.items()},
                    "required": [k for k, (_, _, needed) in p.items.items() if needed], "additionalProperties": False}
        return {"name": self.name, "description": self.description, "input_schema": {
            "type": "object", "properties": properties, "required": [n for n, p in self.params.items() if p.required],
            "additionalProperties": False}}


class Registry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def tool(self, name: str, description: str, /, level: str = "view", phase: str = "", retry: bool | None = None, **params: Param):
        def add(function: Callable[..., str]) -> Callable[..., str]:
            if name in self._tools:
                raise ValueError(f"there are two tools named {name}")
            self._tools[name] = Tool(name, description, level, params, function, phase, level == "view" if retry is None else retry)
            return function
        return add

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self, levels: set[str] | None = None) -> list[Tool]:
        return [t for t in self._tools.values() if levels is None or t.level in levels]


def check_items(name: str, value: list, items: dict) -> None:
    for i, entry in enumerate(value, 1):
        if not isinstance(entry, dict):
            raise EngineeringError(f"'{name}' must be a list of objects with {', '.join(items)}.")
        for key, (kind, about, needed) in items.items():
            got = entry.get(key)
            if got is None:
                if needed:
                    raise EngineeringError(f"'{name}', entry {i}: '{key}' is missing ({about}).")
                entry.pop(key, None)
            elif kind[0] == "[" and not (isinstance(got, list) and all(type(g) is TYPES[kind[1:-1]] for g in got)):
                raise EngineeringError(f"'{name}', entry {i}: '{key}' must be a list ({kind[1:-1]}).")
            elif kind[0] != "[" and type(got) is not TYPES[kind]:
                raise EngineeringError(f"'{name}', entry {i}: '{key}' must be of type {kind}.")
        if set(entry) - set(items):
            raise EngineeringError(f"'{name}', entry {i}: only {', '.join(items)} are known.")


def check_arguments(tool: Tool, raw: str) -> dict:
    """The arguments as the function expects them; EngineeringError says what is wrong, so the model can correct it."""
    try:
        given = json.loads(raw or "{}")
    except ValueError:
        raise EngineeringError("The arguments are not valid JSON (perhaps cut off: make smaller changes).") from None
    if not isinstance(given, dict):
        raise EngineeringError("The arguments must be a JSON object.")
    unknown = set(given) - set(tool.params)
    if unknown:
        raise EngineeringError(f"Unknown argument: {', '.join(sorted(unknown))}. Known: {', '.join(tool.params) or 'none'}.")
    out = {}
    for name, p in tool.params.items():
        value = given.get(name)
        if value is None:
            if p.required:
                raise EngineeringError(f"The argument '{name}' is missing ({p.description}).")
            continue
        if p.type == "integer" and isinstance(value, (str, float)) and str(value).removesuffix(".0").lstrip("-").isdigit():
            value = int(str(value).removesuffix(".0"))
        if not isinstance(value, TYPES[p.type]) or (p.type == "integer" and isinstance(value, bool)):
            raise EngineeringError(f"The argument '{name}' must be of type {p.type}.")
        if p.type == "array" and p.items is not None:
            check_items(name, value, p.items)
        elif p.type == "array" and (len(value) > 100 or not all(isinstance(v, str) for v in value)):
            raise EngineeringError(f"The argument '{name}' must be a list of at most 100 texts.")
        if len(value if isinstance(value, str) else json.dumps(value)) > p.max_length:
            raise EngineeringError(f"The argument '{name}' is too long (at most {p.max_length} characters).")
        if p.enum and value not in p.enum:
            raise EngineeringError(f"The argument '{name}' must be one of: {', '.join(p.enum)}.")
        out[name] = value
    return out


class Executor:
    """Runs the tool calls of one task."""

    def __init__(self, registry: Registry, context: Any, levels: set[str], record: Callable[[str, dict, bool, str, int], None],
                 on_phase: Callable[[str], None] = lambda text: None, cancelled: Callable[[], bool] = lambda: False,
                 max_calls: int = MAX_CALLS, names: set[str] | None = None):
        self.registry, self.context, self.levels, self.record = registry, context, levels, record
        self.on_phase, self.cancelled, self.max_calls = on_phase, cancelled, max_calls
        self.names = names               # only these tools, for a colleague with one job; None: all of the allowed levels
        self.calls = 0
        self._same: Counter = Counter()

    def specs(self) -> list[dict]:
        return [t.spec() for t in self.registry.all(self.levels) if self.names is None or t.name in self.names]

    def use(self, name: str, raw: str) -> tuple[str, bool]:
        """(result for the model, failed). Only a cancelled task raises."""
        if self.cancelled():
            raise Stopped("Cancelled.")
        started, args, tool = time.monotonic(), {}, self.registry.get(name)
        self.calls += 1
        try:
            if tool is None or (self.names is not None and name not in self.names):
                raise EngineeringError(f"There's no tool named '{name[:60]}'.")
            if tool.level not in self.levels:
                raise EngineeringError(f"'{name}' isn't allowed in this task: this login may only look at this project.")
            if self.calls > self.max_calls:
                raise EngineeringError("The limit of tool calls for this task is reached. Finish with what you have.")
            args = check_arguments(tool, raw)
            key = (name, json.dumps(args, sort_keys=True), getattr(self.context, "edits", 0))
            self._same[key] += 1
            if self._same[key] > MAX_SAME:
                raise EngineeringError("You have made this same call several times and nothing has changed since. Do something else.")
            if tool.phase:
                self.on_phase(tool.phase)
            text, ok = self._run(tool, args), True
        except Stopped:
            raise
        except EngineeringError as exc:
            text, ok = str(exc), False
        except Exception as exc:  # noqa: BLE001 - a broken tool must not end the task
            log.exception("tool %s failed", name)
            text, ok = f"The tool had an internal error ({type(exc).__name__}).", False
        text = redact(text)
        if len(text) > MAX_RESULT:
            text = text[:MAX_RESULT] + "\n… (cut; ask for a smaller part)"
        self.record(name[:60], redact_data(args), ok, text, int((time.monotonic() - started) * 1000))
        return text, not ok

    def _run(self, tool: Tool, args: dict) -> str:
        try:
            return tool.run(self.context, **args)
        except EngineeringError:
            raise
        except Exception:
            if not tool.retry:
                raise
            time.sleep(0.2)
            return tool.run(self.context, **args)
