import uuid
from collections.abc import Sequence

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import CSICategory
from app.schemas.submission import CSIAnnotationInput


def resolve_and_validate_source_span(
    source_text: str,
    start: int,
    end: int,
    expected_span_text: str | None = None,
) -> str:
    """Validate source span offsets against source_text and return the sliced substring."""
    if start < 0 or end <= start or end > len(source_text):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Source span [{start}:{end}] is out of bounds for text of length {len(source_text)}.",
        )
    actual_span = source_text[start:end]
    if expected_span_text is not None and expected_span_text != actual_span:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"source_span_text {expected_span_text!r} does not match "
                f"source sentence slice {actual_span!r} at [{start}:{end}]."
            ),
        )
    return actual_span


def validate_target_span(
    adapted_text: str | None,
    target_start: int | None,
    target_end: int | None,
) -> None:
    """Validate optional target span offsets against adapted_text."""
    if target_start is None and target_end is None:
        return
    if target_start is None or target_end is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="target_start_char and target_end_char must both be set or both be null.",
        )
    if adapted_text is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="adapted_text must be provided when target_start_char/target_end_char are set.",
        )
    if target_start < 0 or target_end <= target_start or target_end > len(adapted_text):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Target span [{target_start}:{target_end}] is out of bounds "
                f"for adapted_text of length {len(adapted_text)}."
            ),
        )


async def validate_categories_belong_to_project(
    db: AsyncSession,
    project_id: uuid.UUID,
    category_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, CSICategory]:
    """Ensure all referenced CSI categories exist and belong to the sentence's project."""
    unique_ids = set(category_ids)
    if not unique_ids:
        return {}

    result = await db.execute(
        select(CSICategory).where(
            CSICategory.project_id == project_id,
            CSICategory.id.in_(unique_ids),
        )
    )
    categories = {cat.id: cat for cat in result.scalars().all()}
    missing = unique_ids - set(categories.keys())
    if missing:
        missing_str = ", ".join(str(cid) for cid in sorted(missing))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"CSI category ID(s) not found in project {project_id}: {missing_str}",
        )
    return categories


async def validate_csi_annotations(
    db: AsyncSession,
    project_id: uuid.UUID,
    source_text: str,
    adapted_text: str | None,
    items: Sequence[CSIAnnotationInput],
) -> list[str]:
    """Validate spans and category membership for a batch of CSI annotations.

    Returns resolved source_span_text values aligned by index with `items`.
    """
    await validate_categories_belong_to_project(
        db, project_id, [item.category_id for item in items]
    )
    resolved_spans: list[str] = []
    for item in items:
        span_text = resolve_and_validate_source_span(
            source_text=source_text,
            start=item.source_start_char,
            end=item.source_end_char,
            expected_span_text=item.source_span_text,
        )
        validate_target_span(
            adapted_text=adapted_text,
            target_start=item.target_start_char,
            target_end=item.target_end_char,
        )
        resolved_spans.append(span_text)
    return resolved_spans
