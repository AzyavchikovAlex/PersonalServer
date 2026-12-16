from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class LLMConfigCreate(BaseModel):
    base_url: str = Field(examples=["https://api.openai.com/v1"])
    api_key: str
    model: str = Field(examples=["gpt-4o-mini"])


class LLMConfigOut(BaseModel):
    id: str
    base_url: str
    model: str


class MCPConfigCreate(BaseModel):
    name: str = Field(examples=["weather"])
    url: str = Field(examples=["https://example.com/mcp"])
    token: str


class MCPConfigOut(BaseModel):
    id: str
    name: str
    url: str | None = None
    is_builtin: bool = False


class ChatCreate(BaseModel):
    title: str | None = None
    llm_config_id: str | None = Field(
        default=None,
        description="ID конфига LLM. Если не указан, берётся последний добавленный конфиг",
    )


class ChatOut(BaseModel):
    id: str
    title: str | None = None
    llm_config_id: str
    connected_mcp_ids: list[str] = Field(default_factory=list)


class MessageCreate(BaseModel):
    content: str


class ToolCallOut(BaseModel):
    id: str
    name: str
    arguments: str


class MessageOut(BaseModel):
    id: str
    role: Literal["user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCallOut] | None = None
    tool_call_id: str | None = None
    name: str | None = None
    created_at: datetime


class ChatTurnOut(BaseModel):
    reply: str
    messages: list[MessageOut]
