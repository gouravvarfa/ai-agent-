"""What the browser may send to the chat API."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class DirectIn(BaseModel):
    type: Literal["direct"]
    agent_id: str = Field(max_length=40)


class GroupIn(BaseModel):
    type: Literal["group"]
    title: Title
    agent_ids: list[Annotated[str, Field(max_length=40)]] = Field(min_length=1, max_length=50)


class RenameIn(BaseModel):
    title: Title


class MemberIn(BaseModel):
    agent_id: str = Field(max_length=40)


class MessageIn(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    client_id: str = Field(min_length=8, max_length=64)


class PreferIn(BaseModel):
    provider: str = Field(max_length=20)   # empty: automatic


class ReadIn(BaseModel):
    message_id: int = Field(ge=1)
