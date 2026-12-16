import json
import os
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from api_agent.schemas import MessageOut, ToolCallOut


def _get_database_url() -> str:
    url = os.environ.get("DATABASE_URL", "sqlite:///./api_agent.db")
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


DATABASE_URL = _get_database_url()
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class LLMConfigRow(Base):
    __tablename__ = "llm_configs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, index=True)
    base_url: Mapped[str] = mapped_column(String)
    api_key: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class MCPConfigRow(Base):
    __tablename__ = "mcp_configs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, index=True)
    name: Mapped[str] = mapped_column(String)
    url: Mapped[str] = mapped_column(String)
    token: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ChatRow(Base):
    __tablename__ = "chats"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, index=True)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    llm_config_id: Mapped[str] = mapped_column(String, ForeignKey("llm_configs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ChatMCPRow(Base):
    __tablename__ = "chat_mcps"

    chat_id: Mapped[str] = mapped_column(String, ForeignKey("chats.id"), primary_key=True)
    mcp_id: Mapped[str] = mapped_column(String, primary_key=True)


class MessageRow(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    chat_id: Mapped[str] = mapped_column(String, ForeignKey("chats.id"), index=True)
    role: Mapped[str] = mapped_column(String)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_calls_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_call_id: Mapped[str | None] = mapped_column(String, nullable=True)
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


def init_db() -> None:
    Base.metadata.create_all(bind=engine)


def row_to_message_out(row: MessageRow) -> MessageOut:
    tool_calls = None
    if row.tool_calls_json:
        tool_calls = [ToolCallOut(**tc) for tc in json.loads(row.tool_calls_json)]
    return MessageOut(
        id=row.id,
        role=row.role,  # type: ignore[arg-type]
        content=row.content,
        tool_calls=tool_calls,
        tool_call_id=row.tool_call_id,
        name=row.name,
        created_at=row.created_at,
    )


def get_llm_config(db: Session, user_id: str, config_id: str | None) -> LLMConfigRow | None:
    stmt = select(LLMConfigRow).where(LLMConfigRow.user_id == user_id)
    if config_id is not None:
        return db.scalar(stmt.where(LLMConfigRow.id == config_id))
    return db.scalar(stmt.order_by(LLMConfigRow.created_at.desc()))


def get_chat(db: Session, user_id: str, chat_id: str) -> ChatRow | None:
    return db.scalar(select(ChatRow).where(ChatRow.user_id == user_id, ChatRow.id == chat_id))


def get_chat_mcp_ids(db: Session, chat_id: str) -> list[str]:
    return list(db.scalars(select(ChatMCPRow.mcp_id).where(ChatMCPRow.chat_id == chat_id)))


def save_message(
    db: Session,
    chat_id: str,
    role: str,
    content: str | None = None,
    tool_calls: list[ToolCallOut] | None = None,
    tool_call_id: str | None = None,
    name: str | None = None,
) -> MessageOut:
    row = MessageRow(
        id=str(uuid4()),
        chat_id=chat_id,
        role=role,
        content=content,
        tool_calls_json=json.dumps([tc.model_dump() for tc in tool_calls]) if tool_calls else None,
        tool_call_id=tool_call_id,
        name=name,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row_to_message_out(row)


def configure_db(url: str) -> None:
    global DATABASE_URL, engine
    engine.dispose()
    DATABASE_URL = url
    kwargs = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=kwargs)
    SessionLocal.configure(bind=engine)
    init_db()
