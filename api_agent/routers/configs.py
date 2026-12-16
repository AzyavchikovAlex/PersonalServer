from uuid import uuid4

from fastapi import APIRouter, Depends, status
from sqlalchemy import select

from api_agent.auth import get_current_user
from api_agent.builtin_mcp import BUILTIN_ARITHMETIC_ID
from api_agent.db import LLMConfigRow, MCPConfigRow, SessionLocal
from api_agent.schemas import LLMConfigCreate, LLMConfigOut, MCPConfigCreate, MCPConfigOut

router = APIRouter(tags=["configs"])


@router.post("/llm-configs", response_model=LLMConfigOut, status_code=status.HTTP_201_CREATED)
async def create_llm_config(
    payload: LLMConfigCreate,
    user_id: str = Depends(get_current_user),
) -> LLMConfigOut:
    with SessionLocal() as db:
        row = LLMConfigRow(
            id=str(uuid4()),
            user_id=user_id,
            base_url=payload.base_url,
            api_key=payload.api_key,
            model=payload.model,
        )
        db.add(row)
        db.commit()
        return LLMConfigOut(id=row.id, base_url=row.base_url, model=row.model)


@router.get("/llm-configs", response_model=list[LLMConfigOut])
async def list_llm_configs(user_id: str = Depends(get_current_user)) -> list[LLMConfigOut]:
    with SessionLocal() as db:
        rows = db.scalars(select(LLMConfigRow).where(LLMConfigRow.user_id == user_id).order_by(LLMConfigRow.created_at))
        return [LLMConfigOut(id=r.id, base_url=r.base_url, model=r.model) for r in rows]


@router.post("/mcps", response_model=MCPConfigOut, status_code=status.HTTP_201_CREATED)
async def create_mcp(
    payload: MCPConfigCreate,
    user_id: str = Depends(get_current_user),
) -> MCPConfigOut:
    with SessionLocal() as db:
        row = MCPConfigRow(
            id=str(uuid4()),
            user_id=user_id,
            name=payload.name,
            url=payload.url,
            token=payload.token,
        )
        db.add(row)
        db.commit()
        return MCPConfigOut(id=row.id, name=row.name, url=row.url, is_builtin=False)


@router.get("/mcps", response_model=list[MCPConfigOut])
async def list_mcps(user_id: str = Depends(get_current_user)) -> list[MCPConfigOut]:
    builtin = MCPConfigOut(
        id=BUILTIN_ARITHMETIC_ID,
        name="arithmetic",
        url=None,
        is_builtin=True,
    )
    with SessionLocal() as db:
        rows = db.scalars(select(MCPConfigRow).where(MCPConfigRow.user_id == user_id).order_by(MCPConfigRow.created_at))
        custom = [MCPConfigOut(id=r.id, name=r.name, url=r.url, is_builtin=False) for r in rows]
        return [builtin, *custom]
