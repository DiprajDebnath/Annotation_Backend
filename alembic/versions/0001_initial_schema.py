"""Initial schema for CSI cross-cultural annotation backend

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-03

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column(
            "role",
            sa.Enum("admin", "reviewer", "annotator", name="user_role", native_enum=False),
            nullable=False,
        ),
        sa.Column("cultural_background", sa.String(length=100), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)
    op.create_index(op.f("ix_users_username"), "users", ["username"], unique=True)

    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("language_code", sa.String(length=32), nullable=False),
        sa.Column("source_culture", sa.String(length=100), nullable=True),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_projects_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
        sa.UniqueConstraint("name", name=op.f("uq_projects_name")),
    )

    op.create_table(
        "csi_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("color_hex", sa.String(length=7), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_csi_categories_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_csi_categories")),
        sa.UniqueConstraint("project_id", "code", name="uq_csi_categories_project_code"),
        sa.UniqueConstraint("project_id", "name", name="uq_csi_categories_project_name"),
    )
    op.create_index(op.f("ix_csi_categories_project_id"), "csi_categories", ["project_id"], unique=False)

    op.create_table(
        "source_sentences",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source_culture", sa.String(length=100), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "in_progress",
                "completed",
                "archived",
                name="sentence_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_source_sentences_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_sentences")),
    )
    op.create_index(op.f("ix_source_sentences_external_id"), "source_sentences", ["external_id"], unique=False)
    op.create_index(op.f("ix_source_sentences_project_id"), "source_sentences", ["project_id"], unique=False)
    op.create_index(op.f("ix_source_sentences_status"), "source_sentences", ["status"], unique=False)

    op.create_table(
        "adaptation_submissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_sentence_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("annotator_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_culture", sa.String(length=100), nullable=False),
        sa.Column("adapted_text", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "submitted",
                "approved",
                "needs_revision",
                name="submission_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("reviewed_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["annotator_id"],
            ["users.id"],
            name=op.f("fk_adaptation_submissions_annotator_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_id"],
            ["users.id"],
            name=op.f("fk_adaptation_submissions_reviewed_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_sentence_id"],
            ["source_sentences.id"],
            name=op.f("fk_adaptation_submissions_source_sentence_id_source_sentences"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_adaptation_submissions")),
        sa.UniqueConstraint(
            "source_sentence_id",
            "annotator_id",
            "target_culture",
            name="uq_submission_sentence_annotator_culture",
        ),
    )
    op.create_index(
        op.f("ix_adaptation_submissions_annotator_id"),
        "adaptation_submissions",
        ["annotator_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adaptation_submissions_source_sentence_id"),
        "adaptation_submissions",
        ["source_sentence_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adaptation_submissions_status"),
        "adaptation_submissions",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adaptation_submissions_target_culture"),
        "adaptation_submissions",
        ["target_culture"],
        unique=False,
    )

    op.create_table(
        "csi_annotations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("submission_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_start_char", sa.Integer(), nullable=False),
        sa.Column("source_end_char", sa.Integer(), nullable=False),
        sa.Column("source_span_text", sa.Text(), nullable=False),
        sa.Column("equivalent_csi", sa.Text(), nullable=False),
        sa.Column("target_start_char", sa.Integer(), nullable=True),
        sa.Column("target_end_char", sa.Integer(), nullable=True),
        sa.Column(
            "adaptation_strategy",
            sa.Enum(
                "cultural_equivalent",
                "substitution",
                "generalization",
                "explicitation",
                "retention",
                "omission",
                name="adaptation_strategy",
                native_enum=False,
            ),
            nullable=True,
        ),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_start_char >= 0",
            name=op.f("ck_csi_annotations_source_start_non_negative"),
        ),
        sa.CheckConstraint(
            "source_end_char > source_start_char",
            name=op.f("ck_csi_annotations_source_end_gt_start"),
        ),
        sa.CheckConstraint(
            "(target_start_char IS NULL AND target_end_char IS NULL) OR "
            "(target_start_char >= 0 AND target_end_char > target_start_char)",
            name=op.f("ck_csi_annotations_target_span_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["csi_categories.id"],
            name=op.f("fk_csi_annotations_category_id_csi_categories"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["adaptation_submissions.id"],
            name=op.f("fk_csi_annotations_submission_id_adaptation_submissions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_csi_annotations")),
    )
    op.create_index(op.f("ix_csi_annotations_category_id"), "csi_annotations", ["category_id"], unique=False)
    op.create_index(op.f("ix_csi_annotations_submission_id"), "csi_annotations", ["submission_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_csi_annotations_submission_id"), table_name="csi_annotations")
    op.drop_index(op.f("ix_csi_annotations_category_id"), table_name="csi_annotations")
    op.drop_table("csi_annotations")

    op.drop_index(op.f("ix_adaptation_submissions_target_culture"), table_name="adaptation_submissions")
    op.drop_index(op.f("ix_adaptation_submissions_status"), table_name="adaptation_submissions")
    op.drop_index(op.f("ix_adaptation_submissions_source_sentence_id"), table_name="adaptation_submissions")
    op.drop_index(op.f("ix_adaptation_submissions_annotator_id"), table_name="adaptation_submissions")
    op.drop_table("adaptation_submissions")

    op.drop_index(op.f("ix_source_sentences_status"), table_name="source_sentences")
    op.drop_index(op.f("ix_source_sentences_project_id"), table_name="source_sentences")
    op.drop_index(op.f("ix_source_sentences_external_id"), table_name="source_sentences")
    op.drop_table("source_sentences")

    op.drop_index(op.f("ix_csi_categories_project_id"), table_name="csi_categories")
    op.drop_table("csi_categories")

    op.drop_table("projects")

    op.drop_index(op.f("ix_users_username"), table_name="users")
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")
