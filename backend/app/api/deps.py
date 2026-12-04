"""FastAPI dependencies."""

import hmac
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.exchange.base import Exchange
from app.exchange.factory import build_exchange
from app.security.sessions import verify_token
from app.services.errors import AppError


def get_current_settings() -> Settings:
    return get_settings()


def get_exchange(settings: Annotated[Settings, Depends(get_current_settings)]) -> Exchange:
    return build_exchange(settings)


def require_admin(
    settings: Annotated[Settings, Depends(get_current_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    if not settings.dashboard_session_secret:
        raise AppError("auth_not_configured", "Set DASHBOARD_SESSION_SECRET before signing in.", 503)
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Sign in required.", 401)
    token = authorization.split(" ", 1)[1].strip()
    if not verify_token(settings.dashboard_session_secret, token):
        raise AppError("unauthorized", "Sign in required.", 401)


def passwords_match(provided: str, expected: str) -> bool:
    if not expected:
        return False
    left = provided.encode()
    right = expected.encode()
    if len(left) != len(right):
        hmac.compare_digest(right, right)
        return False
    return hmac.compare_digest(left, right)


DbSession = Annotated[Session, Depends(get_db)]
Admin = Annotated[None, Depends(require_admin)]
Venue = Annotated[Exchange, Depends(get_exchange)]
AppSettings = Annotated[Settings, Depends(get_current_settings)]
