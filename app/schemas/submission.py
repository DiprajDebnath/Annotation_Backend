import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.annotation import AdaptationStrategy, SubmissionStatus
from app.schemas.project import CSICategoryRead


class CSIAnnotationInput(BaseModel):
    """CSI span in the source sentence paired with its cultural equivalent."""

    category_id: uuid.UUID
    source_start_char: int = Field(ge=0)
    source_end_char: int = Field(gt=0)
    source_span_text: str | None = Field(
        default=None,
        description="Optional; auto-sliced from source sentence if omitted, verified if provided.",
    )
    equivalent_csi: str = Field(min_length=1)
    target_start_char: int | None = Field(default=None, ge=0)
    target_end_char: int | None = Field(default=None, gt=0)
    adaptation_strategy: AdaptationStrategy | None = None
    explanation: str | None = None

    @model_validator(mode="after")
    def check_span_bounds(self) -> "CSIAnnotationInput":
        if self.source_end_char <= self.source_start_char:
            raise ValueError("source_end_char must be greater than source_start_char")
        if (self.target_start_char is None) != (self.target_end_char is None):
            raise ValueError("target_start_char and target_end_char must both be set or both be null")
        if (
            self.target_start_char is not None
            and self.target_end_char is not None
            and self.target_end_char <= self.target_start_char
        ):
            raise ValueError("target_end_char must be greater than target_start_char")
        return self


class CSIAnnotationPatch(BaseModel):
    category_id: uuid.UUID | None = None
    source_start_char: int | None = Field(default=None, ge=0)
    source_end_char: int | None = Field(default=None, gt=0)
    source_span_text: str | None = None
    equivalent_csi: str | None = Field(default=None, min_length=1)
    target_start_char: int | None = Field(default=None, ge=0)
    target_end_char: int | None = Field(default=None, gt=0)
    adaptation_strategy: AdaptationStrategy | None = None
    explanation: str | None = None


class CSIAnnotationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    submission_id: uuid.UUID
    category_id: uuid.UUID
    category: CSICategoryRead | None = None
    source_start_char: int
    source_end_char: int
    source_span_text: str
    equivalent_csi: str
    target_start_char: int | None
    target_end_char: int | None
    adaptation_strategy: AdaptationStrategy | None
    explanation: str | None
    created_at: datetime
    updated_at: datetime


class AdaptationSubmissionCreate(BaseModel):
    source_sentence_id: uuid.UUID
    annotator_id: uuid.UUID | None = None
    target_culture: str = Field(min_length=1, max_length=100)
    adapted_text: str | None = None
    notes: str | None = None
    submit: bool = False
    csi_annotations: list[CSIAnnotationInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_submit_requirements(self) -> "AdaptationSubmissionCreate":
        if self.submit and not (self.adapted_text and self.adapted_text.strip()):
            raise ValueError("adapted_text is required when submit=true")
        return self


class AdaptationSubmissionUpdate(BaseModel):
    adapted_text: str | None = None
    notes: str | None = None
    submit: bool | None = None
    csi_annotations: list[CSIAnnotationInput] | None = Field(
        default=None,
        description="When provided, replaces all CSI annotations on this submission atomically.",
    )


class AdaptationSubmissionReview(BaseModel):
    status: Literal[SubmissionStatus.APPROVED, SubmissionStatus.NEEDS_REVISION]
    reviewed_by_id: uuid.UUID | None = None
    review_comment: str | None = None


class AdaptationSubmissionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_sentence_id: uuid.UUID
    annotator_id: uuid.UUID
    target_culture: str
    adapted_text: str | None
    notes: str | None
    status: SubmissionStatus
    reviewed_by_id: uuid.UUID | None
    review_comment: str | None
    submitted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    csi_annotations: list[CSIAnnotationRead] = Field(default_factory=list)
