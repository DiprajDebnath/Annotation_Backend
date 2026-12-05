import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CSICategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_.-]+$")
    description: str | None = None
    color_hex: str = Field(default="#3B82F6", pattern=r"^#[0-9A-Fa-f]{6}$")
    display_order: int = 0


class CSICategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9_.-]+$")
    description: str | None = None
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    display_order: int | None = None


class CSICategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    code: str
    description: str | None
    color_hex: str
    display_order: int
    created_at: datetime
    updated_at: datetime


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = None
    language_code: str = Field(default="en", min_length=2, max_length=32)
    source_culture: str | None = Field(default=None, max_length=100)
    created_by_id: uuid.UUID | None = None
    csi_categories: list[CSICategoryCreate] = Field(default_factory=list)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    language_code: str | None = Field(default=None, min_length=2, max_length=32)
    source_culture: str | None = Field(default=None, max_length=100)


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    language_code: str
    source_culture: str | None
    created_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ProjectDetailRead(ProjectRead):
    csi_categories: list[CSICategoryRead] = Field(default_factory=list)
