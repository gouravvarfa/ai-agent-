"""Claude, through Anthropic's own library. Paid, so it is used only when its key is set."""
from __future__ import annotations

import json
from typing import Any

import anthropic

from .types import (AuthFailed, BadRequest, LLMError, ModelMissing, OnText, RateLimited, ToolCall, ToolResult, Turn,
                    Unavailable)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Claude:
    name, label = "claude", "Claude"
    context_chars = 40_000
    work_chars = 300_000

    def __init__(self, effort: str = "low", client: Any | None = None):
        self.effort = effort
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            from ..net import tls
            self._client = anthropic.Anthropic(max_retries=0, timeout=90,   # the gateway does the retrying
                                               http_client=anthropic.DefaultHttpxClient(verify=tls()))
        return self._client

    def begin(self, messages: list[dict]) -> list:
        return [dict(m) for m in messages]

    def _request(self, model: str, system: str, conversation: list, **extra) -> dict:
        return {"model": model, "max_tokens": 16000, "system": system, "messages": conversation,
                "cache_control": {"type": "ephemeral"},
                "output_config": {"effort": self.effort, **extra.pop("output_config", {})},
                "betas": [FALLBACK_BETA], "fallbacks": "default", **extra}

    def ask(self, model: str, system: str, conversation: list, tools: list[dict], on_text: OnText) -> Turn:
        extra = {"tools": tools} if tools else {}
        try:
            with self.client.beta.messages.stream(**self._request(model, system, conversation, **extra)) as stream:
                text = ""
                for piece in stream.text_stream:
                    text += piece
                    if text.strip():
                        on_text(text.lstrip())
                message = stream.get_final_message()
        except Exception as exc:  # noqa: BLE001 - sorted by kind below
            raise _translate(exc) from None
        calls = [ToolCall(b.id, b.name, json.dumps(b.input)) for b in message.content if b.type == "tool_use"]
        return Turn(text=_text_of(message), calls=calls if message.stop_reason == "tool_use" else [],
                    refused=message.stop_reason == "refusal", unfinished=message.stop_reason == "pause_turn",
                    usage=_usage(message),
                    raw={"role": "assistant", "content": message.content})

    def extend(self, conversation: list, turn: Turn, results: list[ToolResult]) -> None:
        conversation.append(turn.raw)
        if results:
            conversation.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": r.call.id, "content": r.content, "is_error": r.failed}
                for r in results]})

    def ask_json(self, model: str, system: str, prompt: str, schema: dict) -> str:
        try:
            message = self.client.beta.messages.create(**self._request(
                model, system, [{"role": "user", "content": prompt}],
                output_config={"format": {"type": "json_schema", "schema": schema}}))
        except Exception as exc:  # noqa: BLE001
            raise _translate(exc) from None
        return _text_of(message)

    def models(self) -> set[str]:
        try:
            return {m.id for m in self.client.models.list(limit=100)}
        except Exception as exc:  # noqa: BLE001
            raise _translate(exc) from None


def _text_of(message: Any) -> str:
    return "\n".join(b.text for b in message.content if b.type == "text").strip()


def _usage(message: Any) -> tuple[int, int]:
    u = getattr(message, "usage", None)
    count = lambda name: getattr(u, name, 0) or 0  # noqa: E731
    return count("input_tokens") + count("cache_read_input_tokens") + count("cache_creation_input_tokens"), count("output_tokens")


def _translate(exc: Exception) -> Exception:
    text = f"claude: {type(exc).__name__}"
    if isinstance(exc, LLMError):
        return exc   # raised by on_text: the user pressed Stop
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)) or (
            isinstance(exc, TypeError) and "authentication" in str(exc).lower()):
        return AuthFailed(text)
    if isinstance(exc, anthropic.BadRequestError) and "credit" in str(exc).lower():
        return AuthFailed(text + " (the account is out of credits)")
    if isinstance(exc, anthropic.RateLimitError):
        try:
            return RateLimited(text, float(exc.response.headers.get("retry-after", "")))
        except (ValueError, AttributeError):
            return RateLimited(text)
    if isinstance(exc, anthropic.NotFoundError):
        return ModelMissing(text)
    if isinstance(exc, anthropic.APIStatusError) and exc.status_code in (400, 413, 422):
        return BadRequest(f"{text} {str(exc)[:200]}")
    if isinstance(exc, anthropic.APIError):
        return Unavailable(text)
    return exc
