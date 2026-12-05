import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    PaginationParams,
    get_current_user,
    get_or_404,
    get_pagination,
    require_admin,
    require_reviewer_or_admin,
)
from app.core.security import hash_password
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.common import PaginatedResponse
from app.schemas.user import UserCreate, UserRead, UserUpdate

router = APIRouter(prefix="/users", tags=["Users"])


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Create a new annotator, reviewer, or admin user (admin only)."""
    existing = await db.execute(
        select(User).where(or_(User.username == payload.username, User.email == payload.email))
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this username or email already exists.",
        )

    user_data = payload.model_dump(exclude={"password"})
    user = User(**user_data, password_hash=hash_password(payload.password))
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@router.get("", response_model=PaginatedResponse[UserRead])
async def list_users(
    role: UserRole | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    pagination: PaginationParams = Depends(get_pagination),
    _caller: User = Depends(require_reviewer_or_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[UserRead]:
    """List users with optional role and active-status filters (reviewer or admin)."""
    filters = []
    if role is not None:
        filters.append(User.role == role)
    if is_active is not None:
        filters.append(User.is_active == is_active)

    total_stmt = select(func.count(User.id)).where(*filters)
    total = (await db.execute(total_stmt)).scalar_one()

    items_stmt = (
        select(User)
        .where(*filters)
        .order_by(User.created_at.desc(), User.username.asc())
        .limit(pagination.limit)
        .offset(pagination.offset)
    )
    items = list((await db.execute(items_stmt)).scalars().all())
    return PaginatedResponse(
        items=[UserRead.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/{user_id}", response_model=UserRead)
async def get_user(
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Retrieve a user profile (self, reviewer, or admin)."""
    if current_user.id != user_id and current_user.role not in {
        UserRole.ADMIN,
        UserRole.REVIEWER,
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view another user's profile.",
        )
    return await get_or_404(db, User, user_id, detail=f"User {user_id} not found.")


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Update profile fields (self for display_name/cultural_background; admin for role/is_active)."""
    updates = payload.model_dump(exclude_unset=True)
    if current_user.role != UserRole.ADMIN:
        if current_user.id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admins can update other users.",
            )
        if "role" in updates or "is_active" in updates:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admins can modify user role or active status.",
            )

    user = await get_or_404(db, User, user_id, detail=f"User {user_id} not found.")
    for field, value in updates.items():
        setattr(user, field, value)

    await db.commit()
    await db.refresh(user)
    return user
