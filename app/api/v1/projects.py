import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    PaginationParams,
    get_current_user,
    get_or_404,
    get_pagination,
    require_admin,
)
from app.db.session import get_db
from app.models.annotation import CSIAnnotation
from app.models.project import CSICategory, Project
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.project import (
    CSICategoryCreate,
    CSICategoryRead,
    CSICategoryUpdate,
    ProjectCreate,
    ProjectDetailRead,
    ProjectRead,
    ProjectUpdate,
)

router = APIRouter(prefix="/projects", tags=["Projects & CSI Categories"])


async def _get_project_category_or_404(
    db: AsyncSession,
    project_id: uuid.UUID,
    category_id: uuid.UUID,
) -> CSICategory:
    """Fetch a CSI category scoped to a specific project."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    result = await db.execute(
        select(CSICategory).where(
            CSICategory.id == category_id,
            CSICategory.project_id == project_id,
        )
    )
    category = result.scalar_one_or_none()
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"CSI category {category_id} not found in project {project_id}.",
        )
    return category


@router.post("", response_model=ProjectDetailRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Create a project along with its initial CSI category taxonomy (admin only)."""
    existing_project = await db.execute(select(Project).where(Project.name == payload.name))
    if existing_project.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Project with name {payload.name!r} already exists.",
        )

    created_by_id = payload.created_by_id or current_user.id
    if payload.created_by_id is not None and payload.created_by_id != current_user.id:
        await get_or_404(
            db,
            User,
            payload.created_by_id,
            detail=f"Creator user {payload.created_by_id} not found.",
        )

    seen_names: set[str] = set()
    seen_codes: set[str] = set()
    for cat in payload.csi_categories:
        if cat.name in seen_names or cat.code in seen_codes:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Duplicate CSI category name or code in request payload.",
            )
        seen_names.add(cat.name)
        seen_codes.add(cat.code)

    project = Project(
        name=payload.name,
        description=payload.description,
        language_code=payload.language_code,
        source_culture=payload.source_culture,
        created_by_id=created_by_id,
    )
    for cat in payload.csi_categories:
        project.csi_categories.append(CSICategory(**cat.model_dump()))

    db.add(project)
    await db.commit()

    return await get_or_404(
        db,
        Project,
        project.id,
        options=[selectinload(Project.csi_categories)],
    )


@router.get("", response_model=PaginatedResponse[ProjectRead])
async def list_projects(
    pagination: PaginationParams = Depends(get_pagination),
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ProjectRead]:
    """List annotation projects."""
    total = (await db.execute(select(func.count(Project.id)))).scalar_one()
    items_stmt = (
        select(Project)
        .order_by(Project.created_at.desc(), Project.name.asc())
        .limit(pagination.limit)
        .offset(pagination.offset)
    )
    items = list((await db.execute(items_stmt)).scalars().all())
    return PaginatedResponse(
        items=[ProjectRead.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/{project_id}", response_model=ProjectDetailRead)
async def get_project(
    project_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Retrieve a project and its CSI category taxonomy."""
    return await get_or_404(
        db,
        Project,
        project_id,
        detail=f"Project {project_id} not found.",
        options=[selectinload(Project.csi_categories)],
    )


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Update project metadata."""
    project = await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] != project.name:
        dup = await db.execute(select(Project).where(Project.name == updates["name"]))
        if dup.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Project with name {updates['name']!r} already exists.",
            )

    for field, value in updates.items():
        setattr(project, field, value)

    await db.commit()
    await db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete a project and all associated categories, sentences, and submissions."""
    project = await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    await db.delete(project)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/categories",
    response_model=CSICategoryRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_csi_category(
    project_id: uuid.UUID,
    payload: CSICategoryCreate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CSICategory:
    """Add a new CSI category to an existing project."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")

    dup = await db.execute(
        select(CSICategory).where(
            CSICategory.project_id == project_id,
            or_(CSICategory.name == payload.name, CSICategory.code == payload.code),
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A CSI category with this name or code already exists in the project.",
        )

    category = CSICategory(project_id=project_id, **payload.model_dump())
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return category


@router.get("/{project_id}/categories", response_model=list[CSICategoryRead])
async def list_csi_categories(
    project_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CSICategory]:
    """List CSI categories configured for a project."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    result = await db.execute(
        select(CSICategory)
        .where(CSICategory.project_id == project_id)
        .order_by(CSICategory.display_order.asc(), CSICategory.name.asc())
    )
    return list(result.scalars().all())


@router.patch("/{project_id}/categories/{category_id}", response_model=CSICategoryRead)
async def update_csi_category(
    project_id: uuid.UUID,
    category_id: uuid.UUID,
    payload: CSICategoryUpdate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CSICategory:
    """Update a CSI category inside a project."""
    category = await _get_project_category_or_404(db, project_id, category_id)
    updates = payload.model_dump(exclude_unset=True)

    conflict_checks = []
    if "name" in updates and updates["name"] != category.name:
        conflict_checks.append(CSICategory.name == updates["name"])
    if "code" in updates and updates["code"] != category.code:
        conflict_checks.append(CSICategory.code == updates["code"])

    if conflict_checks:
        dup = await db.execute(
            select(CSICategory).where(
                CSICategory.project_id == project_id,
                CSICategory.id != category_id,
                or_(*conflict_checks),
            )
        )
        if dup.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another CSI category in this project already uses that name or code.",
            )

    for field, value in updates.items():
        setattr(category, field, value)

    await db.commit()
    await db.refresh(category)
    return category


@router.delete("/{project_id}/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_csi_category(
    project_id: uuid.UUID,
    category_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete a CSI category if no CSI annotations reference it."""
    category = await _get_project_category_or_404(db, project_id, category_id)

    ref_count = (
        await db.execute(
            select(func.count(CSIAnnotation.id)).where(CSIAnnotation.category_id == category_id)
        )
    ).scalar_one()
    if ref_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete category {category_id}: referenced by {ref_count} annotation(s).",
        )

    await db.delete(category)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
