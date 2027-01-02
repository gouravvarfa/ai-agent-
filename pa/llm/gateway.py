"""The one door to all AI models.

A route is a provider with one of its models. A question goes to the first route that is free to use; when
that one fails, to the next. Failed routes rest for a while, so one provider's bad day costs nobody any
waiting. In a conversation (run) a half-finished answer is never glued to another model's: the next route
starts the turn again, so every tool offered there must be safe to call twice. A long job with tools that
change things (step) asks for one round at a time and runs the tools itself, so nothing is done twice.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .types import (AllFailed, AuthFailed, BadReply, BadRequest, Cancelled, LLMError, ModelMissing, NotConfigured,
                    OnText, Provider, RateLimited, Step, ToolCall, ToolResult, Turn, Unavailable)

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

RunTool = Callable[[str], tuple[str, bool]]         # a tool without arguments, by its name
RunCall = Callable[[ToolCall], tuple[str, bool]]    # any tool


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
        self.on_call: Callable[[dict], None] | None = None   # told about every request (engineering/monitor.py)
        self._used = threading.local()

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
            on_text: OnText | None = None, agent: str = "", cancelled: Callable[[], bool] = lambda: False,
            run_call: RunCall | None = None) -> Reply:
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
                self._count(turn)
                if turn.refused:
                    return REFUSED
                if not turn.calls and not turn.unfinished:
                    if not turn.text:
                        raise BadReply(f"{route.name}: an empty answer")
                    return turn.text
                provider.extend(conversation, turn, [self._use(call, run_tool, run_call) for call in turn.calls])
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

    def step(self, system: str, job: str, steps: list[Step], tools: list[dict], agent: str = "",
             cancelled: Callable[[], bool] = lambda: False) -> tuple[Turn, str]:
        """One round of a long job: the model's answer or its wish to use tools, and which route it came from.
        Another route may take over between two rounds; it gets the work so far as text."""
        got: dict = {}

        def show(text: str) -> None:
            if cancelled():
                raise Cancelled(text)

        def attempt(route: Route) -> str:
            if cancelled():
                raise Cancelled()
            provider = route.provider
            turn = provider.ask(route.model, system, work_conversation(provider, route.name, job, steps), tools, show)
            self._count(turn)
            if not turn.calls and not turn.unfinished and not turn.text and not turn.refused:
                raise BadReply(f"{route.name}: an empty answer")
            got["turn"] = turn
            return turn.text

        reply = self._first_that_works(attempt, agent)
        return got["turn"], reply.route

    def _count(self, turn: Turn) -> None:
        before = getattr(self._used, "tokens", (0, 0))
        self._used.tokens = (before[0] + turn.usage[0], before[1] + turn.usage[1])

    def _tell(self, route: Route, agent: str, problem: str, began: float) -> None:
        if self.on_call:
            used = getattr(self._used, "tokens", (0, 0))
            try:
                self.on_call({"route": route.name, "agent": agent, "problem": problem, "tokens_in": used[0], "tokens_out": used[1],
                              "duration_ms": int((time.monotonic() - began) * 1000)})
            except Exception:  # noqa: BLE001 - counting must never cost an answer
                log.exception("a request to the AI couldn't be recorded")

    @staticmethod
    def _use(call: ToolCall, run_tool: RunTool | None, run_call: RunCall | None) -> ToolResult:
        content, failed = (run_call(call) if run_call else run_tool(call.name) if run_tool
                           else (f"Unknown tool: {call.name}", True))
        if len(content) > MAX_TOOL_CHARS:
            content = content[:MAX_TOOL_CHARS] + "… (cut)"
        return ToolResult(call, content, failed)

    def _first_that_works(self, attempt: Callable[[Route], str], agent: str) -> Reply:
        if not self.routes:
            raise NotConfigured(NOT_CONFIGURED)
        started = self.clock()
        reply = self._try(self._usable(agent), attempt, started, agent)
        if reply is None:   # a limit counted per minute is often back in a few seconds
            limited = [r for r in self.order(agent) if r.problem == "limit" and r.resting_until > self.clock()]
            soonest = min(limited, key=lambda r: r.resting_until, default=None)
            if soonest and soonest.resting_until - self.clock() <= SHORT_WAIT:
                self.sleep(soonest.resting_until - self.clock())
                reply = self._try([soonest], attempt, started, agent)
        if reply is None:
            raise AllFailed(self._explain())
        return reply

    def _usable(self, agent: str) -> list[Route]:
        routes, now = self.order(agent), self.clock()
        ready = [r for r in routes if r.resting_until <= now]
        # "down" may have passed since: better to ask again than to refuse
        return ready + [r for r in routes if r.resting_until > now and r.problem == "down"]

    def _try(self, todo: list[Route], attempt: Callable[[Route], str], started: float, agent: str = "") -> Reply | None:
        failed: dict[str, str] = {}
        for route in todo:
            for again in (False, True):
                if self.clock() - started > TURN_SECONDS:
                    return None
                if route.resting_until > self.clock() and route.problem == "key":
                    break   # its sister model just found out that the key is wrong
                self._used.tokens, began, problem = (0, 0), time.monotonic(), "error"
                try:
                    text = attempt(route)
                    self._worked(route)
                    problem = ""
                    return Reply(text, route.name)
                except Cancelled:
                    problem = "cancelled"
                    raise
                except RateLimited as exc:
                    problem = "limit"
                    self._rest(route, "limit", exc.retry_after)
                except AuthFailed:
                    problem = "key"
                    self._rest(route, "key")
                except ModelMissing:
                    problem = "model"
                    self._rest(route, "model")
                except BadRequest:
                    problem = failed[route.name] = "request"
                except (Unavailable, BadReply) as exc:
                    log.info("%s", exc)
                    problem = "down" if isinstance(exc, Unavailable) else "reply"
                    if not again:
                        self.sleep(0.4 + random.random() * 0.4)
                        continue
                    if isinstance(exc, Unavailable):
                        self._rest(route, "down")
                    else:
                        failed[route.name] = "reply"
                finally:
                    self._tell(route, agent, problem, began)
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


def shorten(steps: list[Step], budget: int) -> list[Step]:
    """Old tool results are cut first: the model can call the tool again if it still needs one."""
    size = sum(len(r.content) for s in steps for r in s.results)
    out = []
    for i, s in enumerate(steps):
        results = s.results
        if size > budget and i < len(steps) - 1:
            results = [ToolResult(r.call, r.content[:200] + "\n… (left out; call the tool again if you need it)", r.failed)
                       if len(r.content) > 300 else r for r in s.results]
            size -= sum(len(r.content) for r in s.results) - sum(len(r.content) for r in results)
        out.append(Step(s.turn, s.route, results, s.note))
    if out and size > budget:
        last = out[-1]
        share = max(500, budget // (len(last.results) or 1))
        last.results = [ToolResult(r.call, r.content if len(r.content) <= share else r.content[:share] + "\n… (cut)", r.failed)
                        for r in last.results]
    return out


def as_text(steps: list[Step], budget: int) -> str:
    """Finished rounds in plain words, newest kept: for a model that didn't make these tool calls itself."""
    lines: list[str] = []
    for s in reversed(steps):
        said = [f"- you said: {s.turn.text[:600]}"] if s.turn.text else []
        said += [f"- {r.call.name}({r.call.arguments[:300]}) {'failed' if r.failed else 'returned'}:\n{r.content[:3000]}"
                 for r in s.results]
        said += [f"- then you were told: {s.note}"] if s.note else []
        text = "\n".join(said)
        if lines and sum(map(len, lines)) + len(text) > budget:
            lines.append("- (earlier steps are left out)")
            break
        lines.append(text)
    return "\n".join(reversed(lines))


def work_conversation(provider: Provider, route: str, job: str, steps: list[Step]) -> list:
    """The job and its rounds in the provider's own form. Only the newest rounds that this very model made itself go
    back as real tool calls (they carry hidden signatures other models refuse); what came before is told as text."""
    own = len(steps)
    while own and steps[own - 1].route == route:
        own -= 1
    budget = getattr(provider, "work_chars", provider.context_chars)
    recent = shorten(steps[own:], budget)
    while len(recent) > 1 and sum(len(s.turn.text) + sum(len(r.content) + len(r.call.arguments) for r in s.results)
                                  for s in recent) > budget * 1.3:
        recent.pop(0)
        own += 1
    earlier = as_text(steps[:own], budget // 3)
    conversation = provider.begin([{"role": "user", "content": job + (
        f"\n\nYour work on this so far (done already, don't repeat it):\n{earlier}" if earlier else "")}])
    for s in recent:
        if s.turn.calls or s.turn.unfinished:
            provider.extend(conversation, s.turn, s.results)
        elif s.turn.text:
            conversation.append({"role": "assistant", "content": s.turn.text})
        if s.note:
            conversation.append({"role": "user", "content": s.note})
    return conversation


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
