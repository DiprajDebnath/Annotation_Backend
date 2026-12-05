import uuid
from datetime import datetime
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from app.models.annotation import VotingStatus
from app.models.voting import VoteChoice


class CSIItemPayload(BaseModel):
    """Single CSI span prediction inside a candidate annotation."""

    item: str = Field(min_length=1)
    category: str = Field(min_length=1, max_length=120)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_offsets(self) -> "CSIItemPayload":
        if (self.start is None) != (self.end is None):
            raise ValueError("start and end must both be set or both be null.")
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("end must be greater than start.")
        return self


class CandidateImportRecord(BaseModel):
    """Single sentence record compatible with CSI JSONL outputs."""

    external_id: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("external_id", "id"),
    )
    text: str = Field(
        min_length=1,
        validation_alias=AliasChoices("text", "original_text"),
    )
    source_culture: str | None = Field(default=None, max_length=100)
    split: str | None = None
    index: int | None = None
    source: str | None = None
    domain: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    csi_items: list[CSIItemPayload] = Field(default_factory=list)


class CandidateBulkImportRequest(BaseModel):
    """Import candidate CSI annotations for a named source/model."""

    source_name: str = Field(min_length=1, max_length=120)
    records: list[CandidateImportRecord] = Field(min_length=1, max_length=5000)
    create_missing_categories: bool = False
    auto_resolve_identical: bool = False


class CandidateJsonlImportRequest(BaseModel):
    """Import candidate CSI annotations from raw JSONL content."""

    source_name: str = Field(min_length=1, max_length=120)
    jsonl_content: str = Field(min_length=1)
    create_missing_categories: bool = False
    auto_resolve_identical: bool = False


class CandidateImportSummary(BaseModel):
    """Summary returned after importing candidate annotations."""

    source_name: str
    sentences_created: int
    sentences_matched: int
    candidates_created: int
    candidates_updated: int
    categories_created: int
    auto_resolved_sentences: int


class CandidateOptionRead(BaseModel):
    """Candidate option shown during voting (source_name omitted when blinded)."""

    candidate_id: uuid.UUID
    label: str
    source_name: str | None = None
    csi_items: list[CSIItemPayload]
    vote_count: int | None = None


class CandidateVoteRead(BaseModel):
    """Persisted vote record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_sentence_id: uuid.UUID
    voter_id: uuid.UUID
    choice: VoteChoice
    candidate_id: uuid.UUID | None
    comment: str | None
    created_at: datetime
    updated_at: datetime


class SentenceVotingPrompt(BaseModel):
    """Pairwise comparison prompt for a single source sentence."""

    source_sentence_id: uuid.UUID
    project_id: uuid.UUID
    external_id: str | None
    text: str
    source_culture: str | None
    metadata_json: dict[str, Any]
    voting_status: VotingStatus
    winning_candidate_id: uuid.UUID | None
    blind: bool
    candidates: list[CandidateOptionRead]
    existing_vote: CandidateVoteRead | None = None


class CastVoteRequest(BaseModel):
    """Cast or update a user's vote between candidate annotations."""

    voter_id: uuid.UUID | None = None
    choice: VoteChoice
    candidate_id: uuid.UUID | None = None
    comment: str | None = None
    min_votes: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def validate_choice_candidate(self) -> "CastVoteRequest":
        if self.choice == VoteChoice.CANDIDATE and self.candidate_id is None:
            raise ValueError("candidate_id is required when choice is 'candidate'.")
        if self.choice in {VoteChoice.TIE, VoteChoice.NEITHER} and self.candidate_id is not None:
            raise ValueError("candidate_id must be null when choice is 'tie' or 'neither'.")
        return self


class CandidateTallyRead(BaseModel):
    """Unblinded candidate tally for voting results."""

    candidate_id: uuid.UUID
    source_name: str
    csi_items: list[CSIItemPayload]
    vote_count: int
    is_winner: bool


class SentenceVotingResults(BaseModel):
    """Detailed voting breakdown and winner state for a source sentence."""

    source_sentence_id: uuid.UUID
    external_id: str | None
    text: str
    voting_status: VotingStatus
    winning_candidate_id: uuid.UUID | None
    winning_source_name: str | None
    total_votes: int
    tie_votes: int
    neither_votes: int
    candidates: list[CandidateTallyRead]
    votes: list[CandidateVoteRead]


class ResolveVotingWinnerRequest(BaseModel):
    """Manual tie-break or winner override by a reviewer or admin."""

    resolved_by_id: uuid.UUID | None = None
    winning_candidate_id: uuid.UUID


class SourceVotingStats(BaseModel):
    """Aggregate voting metrics for a single candidate source/model."""

    source_name: str
    candidate_count: int
    total_votes: int
    win_count: int


class ProjectVotingStats(BaseModel):
    """Project-wide voting progress and source comparison statistics."""

    project_id: uuid.UUID
    total_sentences_with_candidates: int
    pending_sentences: int
    tied_sentences: int
    resolved_sentences: int
    total_votes: int
    tie_votes: int
    neither_votes: int
    sources: list[SourceVotingStats]
