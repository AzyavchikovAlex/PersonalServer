import os
import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

auth_header = APIKeyHeader(name="X-Auth-Token", scheme_name="X-Auth-Token", auto_error=False)
user_header = APIKeyHeader(name="X-User-Id", scheme_name="X-User-Id", auto_error=False)


def get_current_user(
    token: str | None = Depends(auth_header),
    user_id: str | None = Depends(user_header),
) -> str:
    expected = os.environ.get("API_AGENT_AUTH_TOKEN")
    if not expected or not token or not user_id or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    return user_id
