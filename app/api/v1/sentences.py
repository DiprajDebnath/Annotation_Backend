import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import set_committed_value

from app.api.deps import (
    PaginationParams,
    get_current_user,
    get_or_404,
    get_pagination,
    require_admin,
    resolve_acting_user_id,
)
from app.db.session import get_db
from app.models.annotation import (
    AdaptationSubmission,
    SentenceStatus,
    SourceSentence,
    VotingStatus,
)
from app.models.project import Project
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.sentence import (
    SourceSentenceBulkCreate,
    SourceSentenceCreate,
    SourceSentenceRead,
    SourceSentenceUpdate,
)

router = APIRouter(tags=["Source Sentences"])


@router.post(
    "/projects/{project_id}/sentences",
    response_model=SourceSentenceRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_source_sentence(
    project_id: uuid.UUID,
    payload: SourceSentenceCreate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> SourceSentence:
    """Create a single source sentence inside a project."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    now = datetime.now(UTC)
    sentence = SourceSentence(
        project_id=project_id,
        created_at=now,
        updated_at=now,
        **payload.model_dump(),
    )
    db.add(sentence)
    await db.commit()
    await db.refresh(sentence)
    set_committed_value(sentence, "winning_candidate", None)
    return sentence


@router.post(
    "/projects/{project_id}/sentences/bulk",
    response_model=list[SourceSentenceRead],
    status_code=status.HTTP_201_CREATED,
)
async def bulk_create_source_sentences(
    project_id: uuid.UUID,
    payload: SourceSentenceBulkCreate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[SourceSentence]:
    """Bulk import up to 5000 source sentences into a project."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    base_time = datetime.now(UTC)
    sentences = [
        SourceSentence(
            project_id=project_id,
            created_at=base_time + timedelta(microseconds=idx),
            updated_at=base_time + timedelta(microseconds=idx),
            **item.model_dump(),
        )
        for idx, item in enumerate(payload.sentences)
    ]
    db.add_all(sentences)
    await db.commit()
    for sentence in sentences:
        await db.refresh(sentence)
        set_committed_value(sentence, "winning_candidate", None)
    return sentences


@router.get("/projects/{project_id}/sentences", response_model=PaginatedResponse[SourceSentenceRead])
async def list_source_sentences(
    project_id: uuid.UUID,
    status_filter: SentenceStatus | None = Query(default=None, alias="status"),
    voting_status: VotingStatus | None = Query(default=None),
    voted_only: bool = Query(default=False),
    source_culture: str | None = Query(default=None),
    search: str | None = Query(default=None, min_length=1),
    pagination: PaginationParams = Depends(get_pagination),
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[SourceSentenceRead]:
    """List source sentences in a project with optional status, voting, culture, and text filters."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")

    filters = [SourceSentence.project_id == project_id]
    if status_filter is not None:
        filters.append(SourceSentence.status == status_filter)
    if voting_status is not None:
        filters.append(SourceSentence.voting_status == voting_status)
    if voted_only:
        filters.append(SourceSentence.winning_candidate_id.is_not(None))
    if source_culture is not None:
        filters.append(SourceSentence.source_culture == source_culture)
    if search is not None:
        pattern = f"%{search}%"
        filters.append(
            or_(SourceSentence.text.ilike(pattern), SourceSentence.external_id.ilike(pattern))
        )

    total = (await db.execute(select(func.count(SourceSentence.id)).where(*filters))).scalar_one()
    items_stmt = (
        select(SourceSentence)
        .options(selectinload(SourceSentence.winning_candidate))
        .where(*filters)
        .order_by(SourceSentence.created_at.asc(), SourceSentence.id.asc())
        .limit(pagination.limit)
        .offset(pagination.offset)
    )
    items = list((await db.execute(items_stmt)).scalars().all())
    return PaginatedResponse(
        items=[SourceSentenceRead.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/projects/{project_id}/sentences/next", response_model=SourceSentenceRead | None)
async def get_next_unannotated_sentence(
    project_id: uuid.UUID,
    annotator_id: uuid.UUID | None = Query(default=None),
    target_culture: str = Query(..., min_length=1, max_length=100),
    voted_only: bool = Query(default=False),
    voting_status: VotingStatus | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SourceSentence | None:
    """Return the next non-archived sentence without a submission for (annotator, target_culture)."""
    await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")
    effective_annotator_id = await resolve_acting_user_id(
        db, current_user, annotator_id, label="Annotator user"
    )

    already_submitted = exists(
        select(AdaptationSubmission.id).where(
            AdaptationSubmission.source_sentence_id == SourceSentence.id,
            AdaptationSubmission.annotator_id == effective_annotator_id,
            AdaptationSubmission.target_culture == target_culture,
        )
    )
    filters = [
        SourceSentence.project_id == project_id,
        SourceSentence.status != SentenceStatus.ARCHIVED,
        ~already_submitted,
    ]
    if voted_only:
        filters.append(SourceSentence.winning_candidate_id.is_not(None))
    if voting_status is not None:
        filters.append(SourceSentence.voting_status == voting_status)

    stmt = (
        select(SourceSentence)
        .options(selectinload(SourceSentence.winning_candidate))
        .where(*filters)
        .order_by(SourceSentence.created_at.asc(), SourceSentence.id.asc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


@router.get("/sentences/{sentence_id}", response_model=SourceSentenceRead)
async def get_source_sentence(
    sentence_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SourceSentence:
    """Retrieve a single source sentence by ID."""
    return await get_or_404(
        db,
        SourceSentence,
        sentence_id,
        detail=f"SourceSentence {sentence_id} not found.",
        options=[selectinload(SourceSentence.winning_candidate)],
    )


@router.patch("/sentences/{sentence_id}", response_model=SourceSentenceRead)
async def update_source_sentence(
    sentence_id: uuid.UUID,
    payload: SourceSentenceUpdate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> SourceSentence:
    """Update fields or status on a source sentence."""
    sentence = await get_or_404(
        db,
        SourceSentence,
        sentence_id,
        detail=f"SourceSentence {sentence_id} not found.",
        options=[selectinload(SourceSentence.winning_candidate)],
    )
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(sentence, field, value)

    await db.commit()
    return await get_or_404(
        db,
        SourceSentence,
        sentence_id,
        detail=f"SourceSentence {sentence_id} not found.",
        options=[selectinload(SourceSentence.winning_candidate)],
    )


@router.delete("/sentences/{sentence_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source_sentence(
    sentence_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete a source sentence and all associated submissions."""
    sentence = await get_or_404(
        db, SourceSentence, sentence_id, detail=f"SourceSentence {sentence_id} not found."
    )
    await db.delete(sentence)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
