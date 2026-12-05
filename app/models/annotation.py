import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.project import CSICategory, Project
    from app.models.user import User
    from app.models.voting import AnnotationCandidate, CandidateVote


class SentenceStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class VotingStatus(str, enum.Enum):
    NOT_APPLICABLE = "not_applicable"
    PENDING = "pending"
    TIED = "tied"
    RESOLVED = "resolved"


class SubmissionStatus(str, enum.Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    NEEDS_REVISION = "needs_revision"


class AdaptationStrategy(str, enum.Enum):
    CULTURAL_EQUIVALENT = "cultural_equivalent"
    SUBSTITUTION = "substitution"
    GENERALIZATION = "generalization"
    EXPLICITATION = "explicitation"
    RETENTION = "retention"
    OMISSION = "omission"


class SourceSentence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Original source sentence containing zero or more Culture-Specific Items (CSIs)."""

    __tablename__ = "source_sentences"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    external_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source_culture: Mapped[str | None] = mapped_column(String(100), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        server_default=sql_text("'{}'::jsonb"),
        default=dict,
        nullable=False,
    )
    status: Mapped[SentenceStatus] = mapped_column(
        Enum(SentenceStatus, name="sentence_status", native_enum=False, create_constraint=True),
        default=SentenceStatus.PENDING,
        nullable=False,
        index=True,
    )
    voting_status: Mapped[VotingStatus] = mapped_column(
        Enum(
            VotingStatus,
            name="voting_status",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        default=VotingStatus.NOT_APPLICABLE,
        nullable=False,
        index=True,
    )
    winning_candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "annotation_candidates.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_source_sentences_winning_candidate_id",
        ),
        index=True,
        nullable=True,
    )

    project: Mapped["Project"] = relationship("Project", back_populates="source_sentences")
    submissions: Mapped[list["AdaptationSubmission"]] = relationship(
        "AdaptationSubmission",
        back_populates="source_sentence",
        cascade="all, delete-orphan",
    )
    candidates: Mapped[list["AnnotationCandidate"]] = relationship(
        "AnnotationCandidate",
        back_populates="source_sentence",
        foreign_keys="AnnotationCandidate.source_sentence_id",
        cascade="all, delete-orphan",
        order_by="AnnotationCandidate.created_at",
    )
    winning_candidate: Mapped["AnnotationCandidate | None"] = relationship(
        "AnnotationCandidate",
        foreign_keys=[winning_candidate_id],
        post_update=True,
    )
    votes: Mapped[list["CandidateVote"]] = relationship(
        "CandidateVote",
        back_populates="source_sentence",
        cascade="all, delete-orphan",
    )


class AdaptationSubmission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One adapted sentence per (source_sentence, annotator, target_culture)."""

    __tablename__ = "adaptation_submissions"
    __table_args__ = (
        UniqueConstraint(
            "source_sentence_id",
            "annotator_id",
            "target_culture",
            name="uq_submission_sentence_annotator_culture",
        ),
    )

    source_sentence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("source_sentences.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    annotator_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    target_culture: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    adapted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[SubmissionStatus] = mapped_column(
        Enum(SubmissionStatus, name="submission_status", native_enum=False, create_constraint=True),
        default=SubmissionStatus.DRAFT,
        nullable=False,
        index=True,
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    source_sentence: Mapped["SourceSentence"] = relationship(
        "SourceSentence",
        back_populates="submissions",
    )
    annotator: Mapped["User"] = relationship("User", foreign_keys=[annotator_id])
    reviewed_by: Mapped["User | None"] = relationship("User", foreign_keys=[reviewed_by_id])
    csi_annotations: Mapped[list["CSIAnnotation"]] = relationship(
        "CSIAnnotation",
        back_populates="submission",
        cascade="all, delete-orphan",
        order_by="CSIAnnotation.source_start_char",
    )


class CSIAnnotation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single CSI span inside a source sentence and its cultural equivalent in the adapted text."""

    __tablename__ = "csi_annotations"
    __table_args__ = (
        CheckConstraint("source_start_char >= 0", name="source_start_non_negative"),
        CheckConstraint("source_end_char > source_start_char", name="source_end_gt_start"),
        CheckConstraint(
            "(target_start_char IS NULL AND target_end_char IS NULL) OR "
            "(target_start_char >= 0 AND target_end_char > target_start_char)",
            name="target_span_valid",
        ),
    )

    submission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("adaptation_submissions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csi_categories.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    source_start_char: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end_char: Mapped[int] = mapped_column(Integer, nullable=False)
    source_span_text: Mapped[str] = mapped_column(Text, nullable=False)

    equivalent_csi: Mapped[str] = mapped_column(Text, nullable=False)
    target_start_char: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_end_char: Mapped[int | None] = mapped_column(Integer, nullable=True)
    adaptation_strategy: Mapped[AdaptationStrategy | None] = mapped_column(
        Enum(
            AdaptationStrategy,
            name="adaptation_strategy",
            native_enum=False,
            create_constraint=True,
        ),
        nullable=True,
    )
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)

    submission: Mapped["AdaptationSubmission"] = relationship(
        "AdaptationSubmission",
        back_populates="csi_annotations",
    )
    category: Mapped["CSICategory"] = relationship("CSICategory")
