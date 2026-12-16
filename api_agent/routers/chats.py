from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select

from api_agent.agent import get_chat_lock, run_agent_turn
from api_agent.auth import get_current_user
from api_agent.builtin_mcp import BUILTIN_ARITHMETIC_ID
from api_agent.db import (
    ChatMCPRow,
    ChatRow,
    MCPConfigRow,
    MessageRow,
    SessionLocal,
    get_chat,
    get_chat_mcp_ids,
    get_llm_config,
    row_to_message_out,
)
from api_agent.schemas import ChatCreate, ChatOut, ChatTurnOut, MessageCreate, MessageOut

router = APIRouter(prefix="/chats", tags=["chats"])


@router.post("", response_model=ChatOut, status_code=status.HTTP_201_CREATED)
async def create_chat(
    payload: ChatCreate,
    user_id: str = Depends(get_current_user),
) -> ChatOut:
    with SessionLocal() as db:
        cfg = get_llm_config(db, user_id, payload.llm_config_id)
        if not cfg:
            raise HTTPException(status_code=400, detail="LLM config not found")
        chat = ChatRow(
            id=str(uuid4()),
            user_id=user_id,
            title=payload.title,
            llm_config_id=cfg.id,
        )
        db.add(chat)
        db.commit()
        return ChatOut(id=chat.id, title=chat.title, llm_config_id=chat.llm_config_id)


@router.get("", response_model=list[ChatOut])
async def list_chats(user_id: str = Depends(get_current_user)) -> list[ChatOut]:
    with SessionLocal() as db:
        rows = db.scalars(select(ChatRow).where(ChatRow.user_id == user_id).order_by(ChatRow.created_at))
        return [
            ChatOut(
                id=c.id,
                title=c.title,
                llm_config_id=c.llm_config_id,
                connected_mcp_ids=get_chat_mcp_ids(db, c.id),
            )
            for c in rows
        ]


@router.get("/{chat_id}", response_model=ChatOut)
async def get_chat_info(chat_id: str, user_id: str = Depends(get_current_user)) -> ChatOut:
    with SessionLocal() as db:
        chat = get_chat(db, user_id, chat_id)
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")
        return ChatOut(
            id=chat.id,
            title=chat.title,
            llm_config_id=chat.llm_config_id,
            connected_mcp_ids=get_chat_mcp_ids(db, chat.id),
        )


@router.post("/{chat_id}/mcps/{mcp_id}", response_model=ChatOut)
async def connect_mcp(
    chat_id: str,
    mcp_id: str,
    user_id: str = Depends(get_current_user),
) -> ChatOut:
    lock = get_chat_lock(chat_id)
    if lock.locked():
        raise HTTPException(status_code=409, detail="Agent iteration is currently running")

    with SessionLocal() as db:
        chat = get_chat(db, user_id, chat_id)
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")

        if mcp_id != BUILTIN_ARITHMETIC_ID:
            mcp_cfg = db.scalar(
                select(MCPConfigRow).where(
                    MCPConfigRow.user_id == user_id,
                    MCPConfigRow.id == mcp_id,
                )
            )
            if not mcp_cfg:
                raise HTTPException(status_code=404, detail="MCP config not found")

        exists = db.scalar(select(ChatMCPRow).where(ChatMCPRow.chat_id == chat.id, ChatMCPRow.mcp_id == mcp_id))
        if not exists:
            db.add(ChatMCPRow(chat_id=chat.id, mcp_id=mcp_id))
            db.commit()

        return ChatOut(
            id=chat.id,
            title=chat.title,
            llm_config_id=chat.llm_config_id,
            connected_mcp_ids=get_chat_mcp_ids(db, chat.id),
        )


@router.delete("/{chat_id}/mcps/{mcp_id}", response_model=ChatOut)
async def disconnect_mcp(
    chat_id: str,
    mcp_id: str,
    user_id: str = Depends(get_current_user),
) -> ChatOut:
    lock = get_chat_lock(chat_id)
    if lock.locked():
        raise HTTPException(status_code=409, detail="Agent iteration is currently running")

    with SessionLocal() as db:
        chat = get_chat(db, user_id, chat_id)
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")

        db.execute(delete(ChatMCPRow).where(ChatMCPRow.chat_id == chat.id, ChatMCPRow.mcp_id == mcp_id))
        db.commit()

        return ChatOut(
            id=chat.id,
            title=chat.title,
            llm_config_id=chat.llm_config_id,
            connected_mcp_ids=get_chat_mcp_ids(db, chat.id),
        )


@router.post("/{chat_id}/messages", response_model=ChatTurnOut)
async def send_message(
    chat_id: str,
    payload: MessageCreate,
    user_id: str = Depends(get_current_user),
) -> ChatTurnOut:
    lock = get_chat_lock(chat_id)
    if lock.locked():
        raise HTTPException(status_code=409, detail="Agent iteration is already running")

    async with lock:
        with SessionLocal() as db:
            chat = get_chat(db, user_id, chat_id)
            if not chat:
                raise HTTPException(status_code=404, detail="Chat not found")

            llm_cfg = get_llm_config(db, user_id, chat.llm_config_id)
            if not llm_cfg:
                raise HTTPException(status_code=400, detail="LLM config not found")

            return await run_agent_turn(db, chat, llm_cfg, payload.content)


@router.get("/{chat_id}/messages", response_model=list[MessageOut])
async def get_messages(chat_id: str, user_id: str = Depends(get_current_user)) -> list[MessageOut]:
    with SessionLocal() as db:
        chat = get_chat(db, user_id, chat_id)
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")

        rows = db.scalars(select(MessageRow).where(MessageRow.chat_id == chat.id).order_by(MessageRow.created_at))
        return [row_to_message_out(r) for r in rows]
