import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    PaginationParams,
    get_current_user,
    get_or_404,
    get_pagination,
    require_reviewer_or_admin,
    resolve_acting_user_id,
)
from app.db.session import get_db
from app.models.annotation import (
    AdaptationSubmission,
    CSIAnnotation,
    SentenceStatus,
    SourceSentence,
    SubmissionStatus,
)
from app.models.user import User, UserRole
from app.schemas.common import PaginatedResponse
from app.schemas.submission import (
    AdaptationSubmissionCreate,
    AdaptationSubmissionRead,
    AdaptationSubmissionReview,
    AdaptationSubmissionUpdate,
    CSIAnnotationInput,
    CSIAnnotationPatch,
    CSIAnnotationRead,
)
from app.services.validation import validate_csi_annotations, validate_target_span

router = APIRouter(tags=["Adaptation Submissions & CSI Annotations"])


def _submission_load_options() -> list:
    return [
        selectinload(AdaptationSubmission.source_sentence),
        selectinload(AdaptationSubmission.csi_annotations).selectinload(CSIAnnotation.category),
    ]


async def _get_submission_with_relations(
    db: AsyncSession,
    submission_id: uuid.UUID,
) -> AdaptationSubmission:
    return await get_or_404(
        db,
        AdaptationSubmission,
        submission_id,
        detail=f"AdaptationSubmission {submission_id} not found.",
        options=_submission_load_options(),
    )


def _ensure_submission_owner_or_admin(
    submission: AdaptationSubmission,
    current_user: User,
) -> None:
    if submission.annotator_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the submission owner or an admin can modify or delete this submission.",
        )


def _build_csi_annotation(
    item: CSIAnnotationInput,
    resolved_span_text: str,
) -> CSIAnnotation:
    return CSIAnnotation(
        category_id=item.category_id,
        source_start_char=item.source_start_char,
        source_end_char=item.source_end_char,
        source_span_text=resolved_span_text,
        equivalent_csi=item.equivalent_csi,
        target_start_char=item.target_start_char,
        target_end_char=item.target_end_char,
        adaptation_strategy=item.adaptation_strategy,
        explanation=item.explanation,
    )


@router.post(
    "/submissions",
    response_model=AdaptationSubmissionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_submission(
    payload: AdaptationSubmissionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AdaptationSubmission:
    """Create a cultural adaptation submission with optional CSI span annotations."""
    sentence = await get_or_404(
        db,
        SourceSentence,
        payload.source_sentence_id,
        detail=f"SourceSentence {payload.source_sentence_id} not found.",
    )
    annotator_id = await resolve_acting_user_id(
        db, current_user, payload.annotator_id, label="Annotator user"
    )

    existing = await db.execute(
        select(AdaptationSubmission).where(
            AdaptationSubmission.source_sentence_id == payload.source_sentence_id,
            AdaptationSubmission.annotator_id == annotator_id,
            AdaptationSubmission.target_culture == payload.target_culture,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A submission already exists for this source sentence, annotator, "
                "and target_culture."
            ),
        )

    resolved_spans = await validate_csi_annotations(
        db=db,
        project_id=sentence.project_id,
        source_text=sentence.text,
        adapted_text=payload.adapted_text,
        items=payload.csi_annotations,
    )

    submission = AdaptationSubmission(
        source_sentence_id=payload.source_sentence_id,
        annotator_id=annotator_id,
        target_culture=payload.target_culture,
        adapted_text=payload.adapted_text,
        notes=payload.notes,
        status=SubmissionStatus.SUBMITTED if payload.submit else SubmissionStatus.DRAFT,
        submitted_at=datetime.now(UTC) if payload.submit else None,
    )
    for item, span_text in zip(payload.csi_annotations, resolved_spans, strict=True):
        submission.csi_annotations.append(_build_csi_annotation(item, span_text))

    if sentence.status == SentenceStatus.PENDING:
        sentence.status = SentenceStatus.IN_PROGRESS

    db.add(submission)
    await db.commit()
    return await _get_submission_with_relations(db, submission.id)


@router.get("/submissions", response_model=PaginatedResponse[AdaptationSubmissionRead])
async def list_submissions(
    project_id: uuid.UUID | None = Query(default=None),
    source_sentence_id: uuid.UUID | None = Query(default=None),
    annotator_id: uuid.UUID | None = Query(default=None),
    target_culture: str | None = Query(default=None),
    status_filter: SubmissionStatus | None = Query(default=None, alias="status"),
    pagination: PaginationParams = Depends(get_pagination),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AdaptationSubmissionRead]:
    """List adaptation submissions (annotators see only their own; reviewers/admins see all)."""
    if current_user.role == UserRole.ANNOTATOR:
        if annotator_id is not None and annotator_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Annotators can only list their own submissions.",
            )
        annotator_id = current_user.id

    filters = []
    if source_sentence_id is not None:
        filters.append(AdaptationSubmission.source_sentence_id == source_sentence_id)
    if annotator_id is not None:
        filters.append(AdaptationSubmission.annotator_id == annotator_id)
    if target_culture is not None:
        filters.append(AdaptationSubmission.target_culture == target_culture)
    if status_filter is not None:
        filters.append(AdaptationSubmission.status == status_filter)

    count_stmt = select(func.count(AdaptationSubmission.id))
    items_stmt = select(AdaptationSubmission).options(
        selectinload(AdaptationSubmission.csi_annotations).selectinload(CSIAnnotation.category)
    )

    if project_id is not None:
        count_stmt = count_stmt.join(SourceSentence).where(SourceSentence.project_id == project_id)
        items_stmt = items_stmt.join(SourceSentence).where(SourceSentence.project_id == project_id)

    if filters:
        count_stmt = count_stmt.where(*filters)
        items_stmt = items_stmt.where(*filters)

    total = (await db.execute(count_stmt)).scalar_one()
    items_stmt = (
        items_stmt.order_by(AdaptationSubmission.created_at.desc(), AdaptationSubmission.id.asc())
        .limit(pagination.limit)
        .offset(pagination.offset)
    )
    items = list((await db.execute(items_stmt)).scalars().all())
    return PaginatedResponse(
        items=[AdaptationSubmissionRead.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/submissions/{submission_id}", response_model=AdaptationSubmissionRead)
async def get_submission(
    submission_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AdaptationSubmission:
    """Retrieve a submission and its CSI span annotations."""
    submission = await _get_submission_with_relations(db, submission_id)
    if (
        submission.annotator_id != current_user.id
        and current_user.role not in {UserRole.REVIEWER, UserRole.ADMIN}
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view this submission.",
        )
    return submission


@router.patch("/submissions/{submission_id}", response_model=AdaptationSubmissionRead)
async def update_submission(
    submission_id: uuid.UUID,
    payload: AdaptationSubmissionUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AdaptationSubmission:
    """Update adapted text, notes, submission state, or atomically replace CSI annotations."""
    submission = await _get_submission_with_relations(db, submission_id)
    _ensure_submission_owner_or_admin(submission, current_user)
    updates = payload.model_dump(exclude_unset=True)

    new_adapted_text = updates.get("adapted_text", submission.adapted_text)

    if payload.csi_annotations is not None:
        resolved_spans = await validate_csi_annotations(
            db=db,
            project_id=submission.source_sentence.project_id,
            source_text=submission.source_sentence.text,
            adapted_text=new_adapted_text,
            items=payload.csi_annotations,
        )
        submission.csi_annotations.clear()
        await db.flush()
        for item, span_text in zip(payload.csi_annotations, resolved_spans, strict=True):
            submission.csi_annotations.append(_build_csi_annotation(item, span_text))
    elif "adapted_text" in updates:
        for existing_ann in submission.csi_annotations:
            validate_target_span(
                adapted_text=new_adapted_text,
                target_start=existing_ann.target_start_char,
                target_end=existing_ann.target_end_char,
            )

    if "adapted_text" in updates:
        submission.adapted_text = updates["adapted_text"]
    if "notes" in updates:
        submission.notes = updates["notes"]

    if payload.submit is True:
        if not (submission.adapted_text and submission.adapted_text.strip()):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="adapted_text is required when submitting an adaptation.",
            )
        submission.status = SubmissionStatus.SUBMITTED
        submission.submitted_at = datetime.now(UTC)
    elif payload.submit is False:
        if submission.status == SubmissionStatus.APPROVED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approved submissions cannot be reverted to draft.",
            )
        submission.status = SubmissionStatus.DRAFT

    await db.commit()
    return await _get_submission_with_relations(db, submission.id)


@router.post("/submissions/{submission_id}/review", response_model=AdaptationSubmissionRead)
async def review_submission(
    submission_id: uuid.UUID,
    payload: AdaptationSubmissionReview,
    current_user: User = Depends(require_reviewer_or_admin),
    db: AsyncSession = Depends(get_db),
) -> AdaptationSubmission:
    """Approve or request revision on a submitted adaptation (reviewer or admin only)."""
    submission = await _get_submission_with_relations(db, submission_id)
    reviewed_by_id = await resolve_acting_user_id(
        db, current_user, payload.reviewed_by_id, label="Reviewer user"
    )
    if submission.status == SubmissionStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft submissions cannot be reviewed before submission.",
        )

    submission.status = payload.status
    submission.reviewed_by_id = reviewed_by_id
    submission.review_comment = payload.review_comment

    await db.commit()
    return await _get_submission_with_relations(db, submission.id)


@router.delete("/submissions/{submission_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_submission(
    submission_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete an adaptation submission and its CSI annotations (owner or admin)."""
    submission = await get_or_404(
        db,
        AdaptationSubmission,
        submission_id,
        detail=f"AdaptationSubmission {submission_id} not found.",
    )
    _ensure_submission_owner_or_admin(submission, current_user)
    await db.delete(submission)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/submissions/{submission_id}/annotations",
    response_model=CSIAnnotationRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_csi_annotation(
    submission_id: uuid.UUID,
    payload: CSIAnnotationInput,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CSIAnnotation:
    """Add a single CSI span annotation to an existing submission (owner or admin)."""
    submission = await _get_submission_with_relations(db, submission_id)
    _ensure_submission_owner_or_admin(submission, current_user)
    resolved_spans = await validate_csi_annotations(
        db=db,
        project_id=submission.source_sentence.project_id,
        source_text=submission.source_sentence.text,
        adapted_text=submission.adapted_text,
        items=[payload],
    )
    annotation = _build_csi_annotation(payload, resolved_spans[0])
    submission.csi_annotations.append(annotation)
    await db.commit()

    return await get_or_404(
        db,
        CSIAnnotation,
        annotation.id,
        options=[selectinload(CSIAnnotation.category)],
    )


@router.patch(
    "/submissions/{submission_id}/annotations/{annotation_id}",
    response_model=CSIAnnotationRead,
)
async def update_csi_annotation(
    submission_id: uuid.UUID,
    annotation_id: uuid.UUID,
    payload: CSIAnnotationPatch,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CSIAnnotation:
    """Update a single CSI span annotation on a submission (owner or admin)."""
    submission = await _get_submission_with_relations(db, submission_id)
    _ensure_submission_owner_or_admin(submission, current_user)
    result = await db.execute(
        select(CSIAnnotation)
        .options(selectinload(CSIAnnotation.category))
        .where(
            CSIAnnotation.id == annotation_id,
            CSIAnnotation.submission_id == submission_id,
        )
    )
    annotation = result.scalar_one_or_none()
    if annotation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"CSIAnnotation {annotation_id} not found in submission {submission_id}.",
        )

    updates = payload.model_dump(exclude_unset=True)
    # Re-slice source_span_text automatically if offsets changed and caller omitted span text.
    if ("source_start_char" in updates or "source_end_char" in updates) and (
        "source_span_text" not in updates
    ):
        merged_span_text = None
    else:
        merged_span_text = updates.get("source_span_text", annotation.source_span_text)

    merged_input = CSIAnnotationInput(
        category_id=updates.get("category_id", annotation.category_id),
        source_start_char=updates.get("source_start_char", annotation.source_start_char),
        source_end_char=updates.get("source_end_char", annotation.source_end_char),
        source_span_text=merged_span_text,
        equivalent_csi=updates.get("equivalent_csi", annotation.equivalent_csi),
        target_start_char=updates.get("target_start_char", annotation.target_start_char),
        target_end_char=updates.get("target_end_char", annotation.target_end_char),
        adaptation_strategy=updates.get("adaptation_strategy", annotation.adaptation_strategy),
        explanation=updates.get("explanation", annotation.explanation),
    )

    resolved_spans = await validate_csi_annotations(
        db=db,
        project_id=submission.source_sentence.project_id,
        source_text=submission.source_sentence.text,
        adapted_text=submission.adapted_text,
        items=[merged_input],
    )

    annotation.category_id = merged_input.category_id
    annotation.source_start_char = merged_input.source_start_char
    annotation.source_end_char = merged_input.source_end_char
    annotation.source_span_text = resolved_spans[0]
    annotation.equivalent_csi = merged_input.equivalent_csi
    annotation.target_start_char = merged_input.target_start_char
    annotation.target_end_char = merged_input.target_end_char
    annotation.adaptation_strategy = merged_input.adaptation_strategy
    annotation.explanation = merged_input.explanation

    await db.commit()
    return await get_or_404(
        db,
        CSIAnnotation,
        annotation.id,
        options=[selectinload(CSIAnnotation.category)],
    )


@router.delete(
    "/submissions/{submission_id}/annotations/{annotation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_csi_annotation(
    submission_id: uuid.UUID,
    annotation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete a single CSI span annotation from a submission (owner or admin)."""
    submission = await _get_submission_with_relations(db, submission_id)
    _ensure_submission_owner_or_admin(submission, current_user)
    result = await db.execute(
        select(CSIAnnotation).where(
            CSIAnnotation.id == annotation_id,
            CSIAnnotation.submission_id == submission_id,
        )
    )
    annotation = result.scalar_one_or_none()
    if annotation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"CSIAnnotation {annotation_id} not found in submission {submission_id}.",
        )
    await db.delete(annotation)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
