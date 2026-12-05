import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.annotation import SentenceStatus, VotingStatus


class WinningCandidateSummary(BaseModel):
    """Summary of the winning candidate annotation attached to a sentence."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_name: str
    csi_items: list[dict[str, Any]]
    vote_count: int


class SourceSentenceCreate(BaseModel):
    external_id: str | None = Field(default=None, max_length=128)
    text: str = Field(min_length=1)
    source_culture: str | None = Field(default=None, max_length=100)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class SourceSentenceBulkCreate(BaseModel):
    sentences: list[SourceSentenceCreate] = Field(min_length=1, max_length=5000)


class SourceSentenceUpdate(BaseModel):
    external_id: str | None = Field(default=None, max_length=128)
    text: str | None = Field(default=None, min_length=1)
    source_culture: str | None = Field(default=None, max_length=100)
    metadata_json: dict[str, Any] | None = None
    status: SentenceStatus | None = None


class SourceSentenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    external_id: str | None
    text: str
    source_culture: str | None
    metadata_json: dict[str, Any]
    status: SentenceStatus
    voting_status: VotingStatus = VotingStatus.NOT_APPLICABLE
    winning_candidate_id: uuid.UUID | None = None
    winning_candidate: WinningCandidateSummary | None = None
    created_at: datetime
    updated_at: datetime
