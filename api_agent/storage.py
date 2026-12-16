from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from api_agent.schemas import MessageOut


@dataclass
class LLMConfig:
    id: str
    base_url: str
    api_key: str
    model: str


@dataclass
class Chat:
    id: str
    llm_config_id: str
    title: str | None = None
    messages: list[MessageOut] = field(default_factory=list)


class MemoryStorage:
    def __init__(self) -> None:
        self._llm_configs: dict[str, dict[str, LLMConfig]] = {}
        self._chats: dict[str, dict[str, Chat]] = {}

    def add_llm_config(self, user_id: str, base_url: str, api_key: str, model: str) -> LLMConfig:
        cfg = LLMConfig(id=str(uuid4()), base_url=base_url, api_key=api_key, model=model)
        self._llm_configs.setdefault(user_id, {})[cfg.id] = cfg
        return cfg

    def list_llm_configs(self, user_id: str) -> list[LLMConfig]:
        return list(self._llm_configs.get(user_id, {}).values())

    def get_llm_config(self, user_id: str, config_id: str | None = None) -> LLMConfig | None:
        configs = self._llm_configs.get(user_id, {})
        if not configs:
            return None
        if config_id is None:
            return list(configs.values())[-1]
        return configs.get(config_id)

    def create_chat(self, user_id: str, llm_config_id: str, title: str | None = None) -> Chat:
        chat = Chat(id=str(uuid4()), llm_config_id=llm_config_id, title=title)
        self._chats.setdefault(user_id, {})[chat.id] = chat
        return chat

    def list_chats(self, user_id: str) -> list[Chat]:
        return list(self._chats.get(user_id, {}).values())

    def get_chat(self, user_id: str, chat_id: str) -> Chat | None:
        return self._chats.get(user_id, {}).get(chat_id)

    def add_message(self, chat: Chat, role: str, content: str) -> MessageOut:
        msg = MessageOut(
            id=str(uuid4()),
            role=role,
            content=content,
            created_at=datetime.now(timezone.utc),
        )
        chat.messages.append(msg)
        return msg


storage = MemoryStorage()
