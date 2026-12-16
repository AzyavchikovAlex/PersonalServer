import asyncio
import json
from contextlib import AsyncExitStack
from typing import Any, cast

from fastapi import HTTPException
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from openai import AsyncOpenAI, OpenAIError
from sqlalchemy import select
from sqlalchemy.orm import Session
from openai.types.chat import ChatCompletionMessageFunctionToolCall

from api_agent.builtin_mcp import BUILTIN_ARITHMETIC_ID, arithmetic_mcp
from api_agent.db import (
    ChatRow,
    LLMConfigRow,
    MCPConfigRow,
    MessageRow,
    get_chat_mcp_ids,
    row_to_message_out,
    save_message,
)
from api_agent.schemas import ChatTurnOut, MessageOut, ToolCallOut

MAX_COMPLETIONS = 10
MAX_CONSECUTIVE_TOOL_CALLS = 2

_chat_locks: dict[str, asyncio.Lock] = {}


def get_chat_lock(chat_id: str) -> asyncio.Lock:
    if chat_id not in _chat_locks:
        _chat_locks[chat_id] = asyncio.Lock()
    return _chat_locks[chat_id]


def _to_openai_messages(rows: list[MessageRow]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in rows:
        msg = row_to_message_out(row)
        if msg.role == "assistant" and msg.tool_calls:
            result.append(
                {
                    "role": "assistant",
                    "content": msg.content,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {"name": tc.name, "arguments": tc.arguments},
                        }
                        for tc in msg.tool_calls
                    ],
                }
            )
        elif msg.role == "tool":
            result.append(
                {
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "content": msg.content or "",
                }
            )
        else:
            result.append({"role": msg.role, "content": msg.content or ""})
    return result


def _extract_tool_text(call_result: Any) -> str:
    content = getattr(call_result, "content", None) or []
    parts = [getattr(item, "text", None) or str(item) for item in content]
    if parts:
        return "\n".join(parts)
    data = getattr(call_result, "data", None)
    return "" if data is None else str(data)


async def _connect_mcps(
    stack: AsyncExitStack,
    db: Session,
    user_id: str,
    mcp_ids: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Client]]:
    openai_tools: list[dict[str, Any]] = []
    tool_clients: dict[str, Client] = {}

    for mcp_id in mcp_ids:
        if mcp_id == BUILTIN_ARITHMETIC_ID:
            target: Any = arithmetic_mcp
            mcp_label = BUILTIN_ARITHMETIC_ID
        else:
            cfg = db.scalar(
                select(MCPConfigRow).where(
                    MCPConfigRow.user_id == user_id,
                    MCPConfigRow.id == mcp_id,
                )
            )
            if not cfg:
                continue
            target = StreamableHttpTransport(
                cfg.url,
                headers={"Authorization": f"Bearer {cfg.token}"},
            )
            mcp_label = cfg.name

        try:
            client = await stack.enter_async_context(Client(target))
            tools = await client.list_tools()
        except Exception as err:
            raise HTTPException(status_code=502, detail=f"MCP '{mcp_label}' error: {err}") from err

        for tool in tools:
            schema = (
                getattr(tool, "inputSchema", None)
                or getattr(tool, "input_schema", None)
                or {"type": "object", "properties": {}}
            )
            openai_tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description or "",
                        "parameters": schema,
                    },
                }
            )
            tool_clients[tool.name] = client

    return openai_tools, tool_clients


async def run_agent_turn(
    db: Session,
    chat: ChatRow,
    llm_cfg: LLMConfigRow,
    user_text: str,
) -> ChatTurnOut:
    history_rows = list(
        db.scalars(select(MessageRow).where(MessageRow.chat_id == chat.id).order_by(MessageRow.created_at))
    )
    openai_messages = _to_openai_messages(history_rows)

    user_msg = save_message(db, chat.id, "user", content=user_text)
    new_messages: list[MessageOut] = [user_msg]
    openai_messages.append({"role": "user", "content": user_text})

    mcp_ids = get_chat_mcp_ids(db, chat.id)
    last_tool_name: str | None = None
    consecutive_count = 0

    async with AsyncExitStack() as stack:
        openai_tools, tool_clients = await _connect_mcps(stack, db, chat.user_id, mcp_ids)

        async with AsyncOpenAI(base_url=llm_cfg.base_url, api_key=llm_cfg.api_key) as llm:
            for _ in range(MAX_COMPLETIONS):
                try:
                    if openai_tools:
                        resp = await llm.chat.completions.create(
                            model=llm_cfg.model,
                            messages=cast(Any, openai_messages),
                            tools=cast(Any, openai_tools),
                            stream=False,
                        )
                    else:
                        resp = await llm.chat.completions.create(
                            model=llm_cfg.model,
                            messages=cast(Any, openai_messages),
                            stream=False,
                        )
                except OpenAIError as err:
                    raise HTTPException(status_code=502, detail=f"LLM error: {err}") from err

                msg = resp.choices[0].message
                raw_calls = msg.tool_calls or []

                if not raw_calls:
                    reply = msg.content or ""
                    assistant_out = save_message(db, chat.id, "assistant", content=reply)
                    new_messages.append(assistant_out)
                    return ChatTurnOut(reply=reply, messages=new_messages)

                # Проверяем лимит подряд до записи в БД, чтобы не оставлять tool_calls без ответов
                parsed_calls: list[ToolCallOut] = []
                for tc in raw_calls:
                    if not isinstance(tc, ChatCompletionMessageFunctionToolCall):
                        continue

                    if tc.function.name == last_tool_name:
                        consecutive_count += 1
                    else:
                        last_tool_name = tc.function.name
                        consecutive_count = 1

                    if consecutive_count > MAX_CONSECUTIVE_TOOL_CALLS:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Tool '{tc.function.name}' called more than 2 times in a row",
                        )

                    parsed_calls.append(
                        ToolCallOut(
                            id=tc.id,
                            name=tc.function.name,
                            arguments=tc.function.arguments or "{}",
                        )
                    )
                assistant_out = save_message(
                    db,
                    chat.id,
                    "assistant",
                    content=msg.content,
                    tool_calls=parsed_calls,
                )
                new_messages.append(assistant_out)
                openai_messages.append(
                    {
                        "role": "assistant",
                        "content": msg.content,
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.name, "arguments": tc.arguments},
                            }
                            for tc in parsed_calls
                        ],
                    }
                )

                for tc in parsed_calls:
                    mcp_client = tool_clients.get(tc.name)
                    if mcp_client is None:
                        tool_text = f"Error: unknown tool '{tc.name}'"
                    else:
                        try:
                            args = json.loads(tc.arguments) if tc.arguments else {}
                            call_res = await mcp_client.call_tool(tc.name, args)
                            tool_text = _extract_tool_text(call_res)
                        except Exception as err:
                            tool_text = f"Tool error: {err}"

                    tool_out = save_message(
                        db,
                        chat.id,
                        "tool",
                        content=tool_text,
                        tool_call_id=tc.id,
                        name=tc.name,
                    )
                    new_messages.append(tool_out)
                    openai_messages.append({"role": "tool", "tool_call_id": tc.id, "content": tool_text})

    raise HTTPException(status_code=400, detail="Agent loop exceeded 10 completions")
