"""Gemini, Groq and Ollama: all three speak OpenAI's "chat completions" language, each with its own habits.

Gemini needs the hidden "thought signature" it attaches to a tool call sent back with the result. It is
kept without looking at it: whatever a tool call carries is returned exactly as it came.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator

import httpx

from .types import (AuthFailed, BadReply, BadRequest, LLMError, ModelMissing, OnText, RateLimited, ToolCall, ToolResult,
                    Turn, Unavailable)

log = logging.getLogger(__name__)
THINKING = re.compile(r"<think>.*?(?:</think>|\Z)\s*", re.S)   # some open models think aloud


class OpenAICompatible:
    name = label = ""
    context_chars = 24_000
    work_chars = 24_000         # the same for a long job with tools (Gateway.step)
    options: dict = {}          # sent with every request; dropped if the model turns out not to know them
    limits: dict = {}
    json_schema = True

    def __init__(self, base_url: str, api_key: str = "", transport: httpx.BaseTransport | None = None,
                 connect: float = 10, read: float = 60):
        from ..net import tls
        self._key = api_key
        self._plain: set[str] = set()   # models that refused self.options
        self.http = httpx.Client(
            base_url=base_url.rstrip("/") + "/", transport=transport, verify=tls(),
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=httpx.Timeout(read, connect=connect))

    # ---- requests -----------------------------------------------------------------------
    def begin(self, messages: list[dict]) -> list:
        return [dict(m) for m in messages]

    def _body(self, model: str, system: str, conversation: list, **extra) -> dict:
        return {"model": model, "messages": [{"role": "system", "content": system}, *conversation], **self.limits,
                **({} if model in self._plain else self.options), **extra}

    def _with_options(self, model: str, send):
        """If a request is refused, try once without the optional settings, and remember when that helped."""
        try:
            return send()
        except BadRequest:
            if model in self._plain or not self.options:
                raise
            self._plain.add(model)
            try:
                return send()
            except LLMError:
                self._plain.discard(model)   # the settings were not the reason
                raise

    def ask(self, model: str, system: str, conversation: list, tools: list[dict], on_text: OnText) -> Turn:
        extra = {"stream": True}
        if tools:
            extra["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]
        count = lambda: {} if model in self._plain else {"stream_options": {"include_usage": True}}  # noqa: E731
        return self._with_options(
            model, lambda: self._read_stream(self._body(model, system, conversation, **extra, **count()), on_text))

    def _read_stream(self, body: dict, on_text: OnText) -> Turn:
        text, shown, calls, finish, usage = "", "", [], None, {}
        for chunk in self._events(body):
            usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage") or usage   # the last one counts everything
            choice = (chunk.get("choices") or [{}])[0]
            delta = choice.get("delta") or {}
            finish = choice.get("finish_reason") or finish
            for piece in delta.get("tool_calls") or []:
                _merge_call(calls, piece)
            if delta.get("content"):
                text += delta["content"]
                visible = THINKING.sub("", text).lstrip()
                if visible and visible != shown:
                    shown = visible
                    on_text(visible)
        if finish is None and not calls:
            raise Unavailable(f"{self.name}: the answer broke off")
        turn = self._turn(THINKING.sub("", text).strip(), calls, finish)
        turn.usage = (int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
        return turn

    @staticmethod
    def _turn(text: str, calls: list[dict], finish: str | None) -> Turn:
        for i, call in enumerate(calls):
            call.setdefault("id", f"call_{i}")
            call.setdefault("type", "function")
            call["function"].setdefault("arguments", "{}")
        return Turn(text=text, calls=[ToolCall(c["id"], c["function"].get("name", ""), c["function"]["arguments"] or "{}")
                                       for c in calls],
                    refused=finish == "content_filter",
                    raw={"role": "assistant", "content": text or None, "tool_calls": calls} if calls else None)

    def extend(self, conversation: list, turn: Turn, results: list[ToolResult]) -> None:
        conversation.append(turn.raw)
        conversation.extend({"role": "tool", "tool_call_id": r.call.id, "content": r.content} for r in results)

    def ask_json(self, model: str, system: str, prompt: str, schema: dict) -> str:
        # the schema is in the text as well, for models that only promise "some JSON"
        prompt += "\n\nAnswer with one JSON object only, matching this JSON schema:\n" + json.dumps(schema)
        shape = ({"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
                 if self.json_schema else {"type": "json_object"})
        conversation = [{"role": "user", "content": prompt}]
        data = self._with_options(model, lambda: self._post(
            self._body(model, system, conversation, response_format=shape)))
        try:
            return THINKING.sub("", data["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError):
            raise BadReply(f"{self.name}: no answer in the response") from None

    def models(self) -> set[str]:
        try:
            response = self.http.get("models")
        except httpx.HTTPError as exc:
            raise Unavailable(f"{self.name}: {type(exc).__name__}") from None
        self._check(response)
        try:
            return {str(m["id"]).removeprefix("models/") for m in response.json()["data"]}
        except (ValueError, KeyError, TypeError):
            raise Unavailable(f"{self.name}: the list of models can't be read") from None

    # ---- the wire ---------------------------------------------------------------------------
    def _post(self, body: dict) -> dict:
        try:
            response = self.http.post("chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise Unavailable(f"{self.name}: {type(exc).__name__}") from None
        self._check(response)
        try:
            return response.json()
        except ValueError:
            raise Unavailable(f"{self.name}: the response isn't JSON") from None

    def _events(self, body: dict) -> Iterator[dict]:
        try:
            with self.http.stream("POST", "chat/completions", json=body) as response:
                if response.status_code != 200:
                    response.read()
                    self._check(response)
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        raise Unavailable(f"{self.name}: a broken piece in the answer") from None
                    if chunk.get("error"):
                        self._fail(200, chunk, None)
                    yield chunk
        except httpx.HTTPError as exc:
            raise Unavailable(f"{self.name}: {type(exc).__name__}") from None

    def _check(self, response: httpx.Response) -> None:
        if response.status_code == 200:
            return
        try:
            data = response.json()
        except ValueError:
            data = {}
        self._fail(response.status_code, data, response.headers.get("retry-after"))

    def _fail(self, status: int, data, retry_after: str | None) -> None:
        if isinstance(data, list):   # Gemini sometimes wraps its error in a list
            data = data[0] if data else {}
        error = data.get("error") if isinstance(data, dict) else None
        error = error if isinstance(error, dict) else {"message": str(error or "")}
        message = str(error.get("message") or "")
        if status == 200 and isinstance(error.get("code"), int):
            status = error["code"]
        text = f"{self.name}: HTTP {status} {message[:300]}"
        if self._key:
            text = text.replace(self._key, "***")
        log.warning("%s", text)
        if status in (401, 403) or (status == 400 and re.search(r"api[ _]key", message, re.I)):
            raise AuthFailed(text)
        if status == 404:
            raise ModelMissing(text)
        if status == 429:
            raise RateLimited(text, _seconds(retry_after, message))
        if error.get("code") == "tool_use_failed":   # Groq: the model wrote a broken tool call; another try helps
            raise BadReply(text)
        if status in (400, 413, 422):
            raise BadRequest(text)
        raise Unavailable(text)


def _merge_call(calls: list[dict], piece: dict) -> None:
    """Tool calls arrive in pieces. Unknown fields are kept as they are (Gemini's signature is one)."""
    index = piece.get("index")
    if index is None:   # no number: a new id starts a new call
        same = calls and (not piece.get("id") or calls[-1].get("id") == piece["id"])
        index = len(calls) - 1 if same else len(calls)
    while len(calls) <= index:
        calls.append({"function": {}})
    call = calls[index]
    for key, value in piece.items():
        if key == "function":
            for part, content in (value or {}).items():
                if part == "arguments":
                    call["function"][part] = call["function"].get(part, "") + (content or "")
                elif content:
                    call["function"][part] = content
        elif key != "index" and value:
            call[key] = value


def _seconds(header: str | None, message: str) -> float | None:
    try:
        return max(0.0, float(header))
    except (TypeError, ValueError):
        found = re.search(r"(?:retry|try again) in (?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?", message, re.I)
        if not found or not any(found.groups()):
            return None
        hours, minutes, seconds = (float(g or 0) for g in found.groups())
        return hours * 3600 + minutes * 60 + seconds


class Gemini(OpenAICompatible):
    name, label = "gemini", "Google Gemini"
    work_chars = 200_000
    options = {"reasoning_effort": "low"}


class Groq(OpenAICompatible):
    name, label = "groq", "Groq"
    context_chars = 12_000   # the free plan allows about 8,000 tokens a minute, question and answer together
    work_chars = 8_000       # the descriptions of the tools need their share of it
    options = {"reasoning_effort": "low"}
    limits = {"max_completion_tokens": 2048}


class Ollama(OpenAICompatible):
    name, label = "ollama", "Ollama (this computer)"
    context_chars = 8_000    # small models on a laptop; see OLLAMA_CONTEXT_LENGTH in docs/AI_SETUP.md
    work_chars = 8_000
    options = {"reasoning_effort": "none"}
    limits = {"max_tokens": 1024}
    json_schema = False
