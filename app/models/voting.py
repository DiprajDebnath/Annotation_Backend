import enum
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint,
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
    from app.models.annotation import SourceSentence
    from app.models.user import User


class VoteChoice(str, enum.Enum):
    CANDIDATE = "candidate"
    TIE = "tie"
    NEITHER = "neither"


class AnnotationCandidate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Candidate CSI span annotation set for a SourceSentence from a specific model/source."""

    __tablename__ = "annotation_candidates"
    __table_args__ = (
        UniqueConstraint(
            "source_sentence_id",
            "source_name",
            name="uq_candidate_sentence_source",
        ),
    )

    source_sentence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("source_sentences.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    source_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    csi_items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        server_default=sql_text("'[]'::jsonb"),
        default=list,
        nullable=False,
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        server_default=sql_text("'{}'::jsonb"),
        default=dict,
        nullable=False,
    )
    vote_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    source_sentence: Mapped["SourceSentence"] = relationship(
        "SourceSentence",
        back_populates="candidates",
        foreign_keys=[source_sentence_id],
    )
    votes: Mapped[list["CandidateVote"]] = relationship(
        "CandidateVote",
        back_populates="candidate",
        cascade="all, delete-orphan",
    )


class CandidateVote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single voter's pairwise comparison vote for a SourceSentence."""

    __tablename__ = "candidate_votes"
    __table_args__ = (
        UniqueConstraint(
            "source_sentence_id",
            "voter_id",
            name="uq_vote_sentence_voter",
        ),
        CheckConstraint(
            "(choice = 'candidate' AND candidate_id IS NOT NULL) OR "
            "(choice IN ('tie', 'neither') AND candidate_id IS NULL)",
            name="vote_choice_candidate_consistency",
        ),
    )

    source_sentence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("source_sentences.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    voter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    choice: Mapped[VoteChoice] = mapped_column(
        Enum(
            VoteChoice,
            name="vote_choice",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
    )
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("annotation_candidates.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    source_sentence: Mapped["SourceSentence"] = relationship(
        "SourceSentence",
        back_populates="votes",
    )
    voter: Mapped["User"] = relationship("User")
    candidate: Mapped["AnnotationCandidate | None"] = relationship(
        "AnnotationCandidate",
        back_populates="votes",
    )
