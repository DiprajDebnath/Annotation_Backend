import uuid
from typing import TYPE_CHECKING
from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.annotation import SourceSentence
    from app.models.user import User


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Annotation project defining language, source culture, and CSI category taxonomy."""

    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    language_code: Mapped[str] = mapped_column(String(32), nullable=False, default="en")
    source_culture: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    created_by: Mapped["User | None"] = relationship("User")
    csi_categories: Mapped[list["CSICategory"]] = relationship(
        "CSICategory",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="CSICategory.display_order, CSICategory.name",
    )
    source_sentences: Mapped[list["SourceSentence"]] = relationship(
        "SourceSentence",
        back_populates="project",
        cascade="all, delete-orphan",
    )


class CSICategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable Culture-Specific Item (CSI) category scoped to a project."""

    __tablename__ = "csi_categories"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_csi_categories_project_name"),
        UniqueConstraint("project_id", "code", name="uq_csi_categories_project_code"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    color_hex: Mapped[str] = mapped_column(String(7), nullable=False, default="#3B82F6")
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    project: Mapped["Project"] = relationship("Project", back_populates="csi_categories")
