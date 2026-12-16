import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from api_agent.db import init_db
from api_agent.routers import chats, configs


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Simple Agent API", version="0.1.0", lifespan=lifespan)
app.include_router(configs.router)
app.include_router(chats.router)


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("api_agent.app:app", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
