"""What the gateway and the providers say to each other. Nothing here belongs to one company's API."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol


class LLMError(Exception):
    """A failed request. str() is for the log; what the user sees is written by the gateway."""


class NotConfigured(LLMError):
    """No provider is set up."""


class AuthFailed(LLMError):
    """The key is wrong, switched off or not allowed."""


class RateLimited(LLMError):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class Unavailable(LLMError):
    """Network trouble, a timeout, or the provider's own error: worth another try."""


class ModelMissing(LLMError):
    """The provider doesn't have this model (any more)."""


class BadRequest(LLMError):
    """The provider didn't accept the request; the same one won't work there."""


class BadReply(LLMError):
    """The model answered with nothing usable."""


class Cancelled(LLMError):
    """The user pressed Stop. text is what had been written by then."""

    def __init__(self, text: str = ""):
        super().__init__("cancelled")
        self.text = text


class AllFailed(LLMError):
    """Nobody could answer. str() is ready to show to the user."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str = "{}"      # JSON, as the model wrote it: whoever runs the tool has to check it


@dataclass
class Turn:
    """One answer of a model: text, or a wish to use tools first."""
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    refused: bool = False
    unfinished: bool = False   # the provider paused; send everything back and it goes on
    usage: tuple[int, int] = (0, 0)   # tokens read and written, as the provider counted them
    raw: Any = None            # the answer in the provider's own form, to send back with the tool results


@dataclass(frozen=True)
class ToolResult:
    call: ToolCall
    content: str
    failed: bool = False


@dataclass
class Step:
    """One finished round of a long job: what the model said or asked for, and what came back."""
    turn: Turn
    route: str                                              # provider/model that answered
    results: list[ToolResult] = field(default_factory=list)
    note: str = ""                                          # something to tell the model before it goes on


OnText = Callable[[str], None]   # gets the whole text so far each time, so a restart simply replaces it


class Provider(Protocol):
    name: str             # gemini / groq / ollama / claude
    label: str
    context_chars: int    # how much conversation fits, in characters

    def begin(self, messages: list[dict]) -> list:
        """[{"role": "user" | "assistant", "content": str}] in the provider's own form."""

    def ask(self, model: str, system: str, conversation: list, tools: list[dict], on_text: OnText) -> Turn: ...

    def extend(self, conversation: list, turn: Turn, results: list[ToolResult]) -> None: ...

    def ask_json(self, model: str, system: str, prompt: str, schema: dict) -> str: ...

    def models(self) -> set[str]:
        """Asks the provider which models this key can use. Costs nothing; also proves that the key works."""
