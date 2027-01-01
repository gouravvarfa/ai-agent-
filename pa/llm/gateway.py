"""The one door to all AI models.

A route is a provider with one of its models. A question goes to the first route that is free to use; when
that one fails, to the next. Failed routes rest for a while, so one provider's bad day costs nobody any
waiting. A half-finished answer is never glued to another model's: the next route starts the turn again,
which is safe because all tools only read.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .types import (AllFailed, AuthFailed, BadReply, BadRequest, Cancelled, LLMError, ModelMissing, NotConfigured,
                    OnText, Provider, RateLimited, ToolCall, ToolResult, Turn, Unavailable)

log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 6
MAX_TOOL_CHARS = 6_000
TURN_SECONDS = 150          # no new attempt is started after this long
REST = {"limit": 60, "key": 600, "model": 600, "down": 30}
MAX_REST = 3600
SHORT_WAIT = 8              # when every route is resting, wait this long at most for the first to come back

NOT_CONFIGURED = ("The agents' AI isn't set up yet. Add GEMINI_API_KEY (free, from aistudio.google.com/apikey) to .env "
                  "on the laptop, or to the Environment settings on Render, and restart the app.")
REFUSED = "Sorry, I can't answer that. Please ask me something else."
TOO_LONG = "Gathering the information took too long. Please ask again in a moment."

RunTool = Callable[[str], tuple[str, bool]]


@dataclass
class Route:
    provider: Provider
    model: str
    resting_until: float = 0
    problem: str = ""       # limit / key / model / down
    in_a_row: int = 0
    answered: int = 0
    checked: str = ""       # result of the last check(): "" (never) / ok / a problem

    @property
    def name(self) -> str:
        return f"{self.provider.name}/{self.model}"


@dataclass(frozen=True)
class Reply:
    text: str
    route: str


@dataclass(frozen=True)
class ProviderInfo:
    """A provider the app knows, set up or not (for the settings page and the checks)."""
    name: str
    label: str
    variable: str           # the environment variable that switches it on
    configured: bool
    models: tuple[str, ...] = field(default=())


class Gateway:
    def __init__(self, routes: list[Route], infos: list[ProviderInfo] | None = None,
                 agent_routes: dict[str, str] | None = None, clock=time.monotonic, sleep=time.sleep):
        self.routes = routes
        self.infos = infos or []
        self.agent_routes = agent_routes or {}   # agent id -> the provider she asks first
        self.preferred = ""                      # chosen in the settings; empty: automatic
        self.clock, self.sleep = clock, sleep
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return bool(self.routes)

    # ---- which route -------------------------------------------------------------------------
    def order(self, agent: str = "") -> list[Route]:
        first = self.preferred or self.agent_routes.get(agent, "")
        return sorted(self.routes, key=lambda r: r.provider.name != first)   # stable: the rest keeps its order

    def _rest(self, route: Route, problem: str, seconds: float | None = None) -> None:
        with self._lock:
            route.in_a_row += 1
            if seconds is None:
                seconds = REST[problem]
                if problem == "limit":   # a used-up day isn't back in a minute: ask less and less often
                    seconds *= 2 ** min(route.in_a_row - 1, 6)
            # a wrong key is wrong for all of a provider's models
            for r in self.routes if problem == "key" else [route]:
                if r.provider is route.provider:
                    r.problem, r.resting_until = problem, self.clock() + min(seconds, MAX_REST)

    def _worked(self, route: Route) -> None:
        with self._lock:
            route.problem, route.resting_until, route.in_a_row = "", 0, 0
            route.answered += 1
            route.checked = route.checked and "ok"   # an answer proves more than an older check

    # ---- asking --------------------------------------------------------------------------------
    def run(self, system: str, messages: list[dict], tools: list[dict] | None = None, run_tool: RunTool | None = None,
            on_text: OnText | None = None, agent: str = "", cancelled: Callable[[], bool] = lambda: False) -> Reply:
        """Answers the last message, using tools as often as needed."""
        written = ""

        def show(text: str) -> None:
            nonlocal written
            written = text
            if cancelled():
                raise Cancelled(written)
            if on_text:
                on_text(text)

        def attempt(route: Route) -> str:
            provider = route.provider
            conversation = provider.begin(fit(messages, provider.context_chars))
            for _ in range(MAX_TOOL_ROUNDS):
                if cancelled():
                    raise Cancelled(written)
                turn = provider.ask(route.model, system, conversation, tools or [], show)
                if turn.refused:
                    return REFUSED
                if not turn.calls and not turn.unfinished:
                    if not turn.text:
                        raise BadReply(f"{route.name}: an empty answer")
                    return turn.text
                provider.extend(conversation, turn, [self._use(call, run_tool) for call in turn.calls])
            return TOO_LONG

        return self._first_that_works(attempt, agent)

    def run_json(self, system: str, prompt: str, schema: dict, parse: Callable[[str], dict], agent: str = "") -> dict:
        """parse() must raise ValueError when the answer isn't what was asked for; another route is then tried."""
        result: dict = {}

        def attempt(route: Route) -> str:
            text = route.provider.ask_json(route.model, system, prompt, schema)
            try:
                result["value"] = parse(text)
            except ValueError:
                raise BadReply(f"{route.name}: not the JSON that was asked for") from None
            return text

        self._first_that_works(attempt, agent)
        return result["value"]

    @staticmethod
    def _use(call: ToolCall, run_tool: RunTool | None) -> ToolResult:
        content, failed = run_tool(call.name) if run_tool else (f"Unknown tool: {call.name}", True)
        if len(content) > MAX_TOOL_CHARS:
            content = content[:MAX_TOOL_CHARS] + "… (cut)"
        return ToolResult(call, content, failed)

    def _first_that_works(self, attempt: Callable[[Route], str], agent: str) -> Reply:
        if not self.routes:
            raise NotConfigured(NOT_CONFIGURED)
        started = self.clock()
        reply = self._try(self._usable(agent), attempt, started)
        if reply is None:   # a limit counted per minute is often back in a few seconds
            limited = [r for r in self.order(agent) if r.problem == "limit" and r.resting_until > self.clock()]
            soonest = min(limited, key=lambda r: r.resting_until, default=None)
            if soonest and soonest.resting_until - self.clock() <= SHORT_WAIT:
                self.sleep(soonest.resting_until - self.clock())
                reply = self._try([soonest], attempt, started)
        if reply is None:
            raise AllFailed(self._explain())
        return reply

    def _usable(self, agent: str) -> list[Route]:
        routes, now = self.order(agent), self.clock()
        ready = [r for r in routes if r.resting_until <= now]
        # "down" may have passed since: better to ask again than to refuse
        return ready + [r for r in routes if r.resting_until > now and r.problem == "down"]

    def _try(self, todo: list[Route], attempt: Callable[[Route], str], started: float) -> Reply | None:
        failed: dict[str, str] = {}
        for route in todo:
            for again in (False, True):
                if self.clock() - started > TURN_SECONDS:
                    return None
                if route.resting_until > self.clock() and route.problem == "key":
                    break   # its sister model just found out that the key is wrong
                try:
                    text = attempt(route)
                    self._worked(route)
                    return Reply(text, route.name)
                except Cancelled:
                    raise
                except RateLimited as exc:
                    self._rest(route, "limit", exc.retry_after)
                except AuthFailed:
                    self._rest(route, "key")
                except ModelMissing:
                    self._rest(route, "model")
                except BadRequest:
                    failed[route.name] = "request"
                except (Unavailable, BadReply) as exc:
                    log.info("%s", exc)
                    if not again:
                        self.sleep(0.4 + random.random() * 0.4)
                        continue
                    if isinstance(exc, Unavailable):
                        self._rest(route, "down")
                    else:
                        failed[route.name] = "reply"
                break
            log.warning("%s didn't answer (%s)", route.name, route.problem or failed.get(route.name))
        return None

    def _explain(self) -> str:
        """One or two sentences for the user: what is wrong and what helps."""
        by_problem: dict[str, list[str]] = {}
        for r in self.routes:
            if r.resting_until > self.clock():
                labels = by_problem.setdefault(r.problem, [])
                if r.provider.label not in labels:
                    labels.append(r.provider.label)
        join = lambda p: " and ".join(by_problem[p])  # noqa: E731
        said = []
        if "limit" in by_problem:
            soonest = min(r.resting_until for r in self.routes if r.problem == "limit") - self.clock()
            wait = "in a minute" if soonest <= 90 else f"in about {round(soonest / 60)} minutes"
            said.append(f"The limit of {join('limit')} is used up for now. Please try again {wait}.")
        if "down" in by_problem:
            said.append(f"Couldn't reach {join('down')}. Please check the internet and try again.")
        if "key" in by_problem:
            said.append(f"{join('key')} didn't accept the key. Please check it in the server's settings.")
        if "model" in by_problem:
            said.append(f"{join('model')} doesn't have the chosen model. Please check the model's name in the settings.")
        return " ".join(said) or "The AI couldn't answer this. Please try again, or ask in other words."

    # ---- health ----------------------------------------------------------------------------------
    def status(self) -> dict:
        """What is set up and how it is doing, without asking anyone. Never contains a key."""
        now = self.clock()
        return {
            "ready": self.ready, "preferred": self.preferred, "message": "" if self.ready else NOT_CONFIGURED,
            "providers": [{
                "name": i.name, "label": i.label, "variable": i.variable, "configured": i.configured,
                "models": [{"model": r.model, "answered": r.answered, "checked": r.checked,
                            "state": r.problem if r.resting_until > now else "ready"}
                           for r in self.routes if r.provider.name == i.name]} for i in self.infos]}

    def check(self) -> dict:
        """Asks each provider for its list of models: free, and it shows whether key and model names are right."""
        lists: dict[str, set[str] | str] = {}

        def look(provider: Provider) -> None:
            try:
                lists[provider.name] = provider.models()
            except AuthFailed:
                lists[provider.name] = "key"
            except RateLimited:
                lists[provider.name] = "limit"
            except LLMError:
                lists[provider.name] = "down"
            except Exception:  # noqa: BLE001
                log.exception("check of %s failed", provider.name)
                lists[provider.name] = "down"

        threads = [threading.Thread(target=look, args=(p,), daemon=True)
                   for p in {r.provider.name: r.provider for r in self.routes}.values()]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        with self._lock:
            for r in self.routes:
                found = lists.get(r.provider.name, "down")
                r.checked = found if isinstance(found, str) else "ok" if _has(found, r.model) else "model"
                if r.checked == "ok" and r.problem in ("key", "model", "down"):
                    r.problem, r.resting_until, r.in_a_row = "", 0, 0
        return self.status()


def _has(models: set[str], model: str) -> bool:
    return model in models or f"{model}:latest" in models


def fit(messages: list[dict], budget: int) -> list[dict]:
    """The newest messages that fit. The last one always stays, cut in the middle if it must be."""
    kept, used = [], 0
    for m in reversed(messages):
        content = m["content"]
        if not kept and len(content) > budget:
            content = content[:budget // 2] + "\n… (cut) …\n" + content[-budget // 2:]
        elif kept and used + len(content) > budget:
            break
        kept.append({"role": m["role"], "content": content})
        used += len(content)
    kept.reverse()
    if kept and kept[0]["role"] == "assistant":   # every provider wants the user to speak first
        kept.insert(0, {"role": "user", "content": "(earlier messages are left out)"})
    return kept
