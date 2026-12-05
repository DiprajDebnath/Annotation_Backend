import uuid
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.base import Base
from app.db.session import get_db
from app.models.user import User, UserRole

ModelT = TypeVar("ModelT", bound=Base)

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class PaginationParams:
    """Standard limit/offset pagination parameters."""

    limit: int
    offset: int


def get_pagination(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PaginationParams:
    """FastAPI dependency returning validated pagination bounds."""
    return PaginationParams(limit=limit, offset=offset)


async def get_or_404(
    db: AsyncSession,
    model: type[ModelT],
    obj_id: uuid.UUID,
    detail: str | None = None,
    options: Sequence[Any] = (),
) -> ModelT:
    """Fetch a row by primary key or raise HTTP 404."""
    stmt = select(model).where(model.id == obj_id)  # type: ignore[attr-defined]
    if options:
        stmt = stmt.options(*options)
    result = await db.execute(stmt)
    instance = result.scalar_one_or_none()
    if instance is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail or f"{model.__name__} {obj_id} not found.",
        )
    return instance


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Authenticate the caller from an Authorization: Bearer <jwt> header."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token subject.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )
    return user


def require_roles(
    *allowed_roles: UserRole,
) -> Callable[[User], Coroutine[Any, Any, User]]:
    """Return a FastAPI dependency restricting access to users holding one of `allowed_roles`."""
    allowed_set = set(allowed_roles)

    async def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_set:
            roles_str = ", ".join(sorted(r.value for r in allowed_set))
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role: {roles_str}.",
            )
        return current_user

    return _role_guard


require_admin = require_roles(UserRole.ADMIN)
require_reviewer_or_admin = require_roles(UserRole.REVIEWER, UserRole.ADMIN)


async def resolve_acting_user_id(
    db: AsyncSession,
    current_user: User,
    requested_user_id: uuid.UUID | None,
    *,
    label: str = "User",
) -> uuid.UUID:
    """Resolve an optional target user ID, allowing only admins to act on another user's behalf."""
    if requested_user_id is None or requested_user_id == current_user.id:
        return current_user.id
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only admins can act on behalf of another {label.lower()}.",
        )
    await get_or_404(db, User, requested_user_id, detail=f"{label} {requested_user_id} not found.")
    return requested_user_id
