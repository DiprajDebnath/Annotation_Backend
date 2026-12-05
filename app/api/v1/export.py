import json
import uuid
from collections.abc import Iterator
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_or_404, require_reviewer_or_admin
from app.db.session import get_db
from app.models.annotation import (
    AdaptationSubmission,
    CSIAnnotation,
    SourceSentence,
    SubmissionStatus,
)
from app.models.project import Project
from app.models.user import User

router = APIRouter(tags=["Dataset Export"])


def _serialize_submission_record(
    project: Project,
    submission: AdaptationSubmission,
) -> dict[str, Any]:
    sentence = submission.source_sentence
    annotator = submission.annotator
    return {
        "submission_id": str(submission.id),
        "project_id": str(project.id),
        "project_name": project.name,
        "language_code": project.language_code,
        "source_sentence_id": str(sentence.id),
        "external_id": sentence.external_id,
        "source_culture": sentence.source_culture or project.source_culture,
        "target_culture": submission.target_culture,
        "source_text": sentence.text,
        "adapted_text": submission.adapted_text,
        "submission_status": submission.status.value,
        "notes": submission.notes,
        "metadata": sentence.metadata_json,
        "winning_source": (
            sentence.winning_candidate.source_name if sentence.winning_candidate else None
        ),
        "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
        "annotator": {
            "id": str(annotator.id),
            "username": annotator.username,
            "cultural_background": annotator.cultural_background,
        },
        "csi_annotations": [
            {
                "id": str(ann.id),
                "category_code": ann.category.code,
                "category_name": ann.category.name,
                "source_start_char": ann.source_start_char,
                "source_end_char": ann.source_end_char,
                "source_span_text": ann.source_span_text,
                "equivalent_csi": ann.equivalent_csi,
                "target_start_char": ann.target_start_char,
                "target_end_char": ann.target_end_char,
                "adaptation_strategy": (
                    ann.adaptation_strategy.value if ann.adaptation_strategy else None
                ),
                "explanation": ann.explanation,
            }
            for ann in submission.csi_annotations
        ],
    }


@router.get("/projects/{project_id}/export")
async def export_project_adaptations(
    project_id: uuid.UUID,
    export_format: Literal["jsonl", "json"] = Query(default="jsonl", alias="format"),
    target_culture: str | None = Query(default=None),
    submission_status: SubmissionStatus | None = Query(default=None, alias="status"),
    _caller: User = Depends(require_reviewer_or_admin),
    db: AsyncSession = Depends(get_db),
):
    """Export adapted sentences and CSI annotations in JSONL (streaming) or JSON format."""
    project = await get_or_404(db, Project, project_id, detail=f"Project {project_id} not found.")

    filters = [SourceSentence.project_id == project_id]
    if target_culture is not None:
        filters.append(AdaptationSubmission.target_culture == target_culture)
    if submission_status is not None:
        filters.append(AdaptationSubmission.status == submission_status)

    stmt = (
        select(AdaptationSubmission)
        .join(SourceSentence)
        .options(
            selectinload(AdaptationSubmission.source_sentence).selectinload(
                SourceSentence.winning_candidate
            ),
            selectinload(AdaptationSubmission.annotator),
            selectinload(AdaptationSubmission.csi_annotations).selectinload(CSIAnnotation.category),
        )
        .where(*filters)
        .order_by(
            SourceSentence.created_at.asc(),
            AdaptationSubmission.target_culture.asc(),
            AdaptationSubmission.created_at.asc(),
        )
    )
    submissions = list((await db.execute(stmt)).scalars().all())
    records = [_serialize_submission_record(project, sub) for sub in submissions]

    if export_format == "json":
        return JSONResponse(content=records)

    def iter_jsonl() -> Iterator[str]:
        for record in records:
            yield json.dumps(record, ensure_ascii=False) + "\n"

    filename = f"project_{project_id}_adaptations.jsonl"
    return StreamingResponse(
        iter_jsonl(),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
