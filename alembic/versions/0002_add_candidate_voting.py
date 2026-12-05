"""Add candidate annotation voting tables and source sentence winner fields

Revision ID: 0002_add_candidate_voting
Revises: 0001_initial_schema
Create Date: 2026-12-05

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_add_candidate_voting"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "annotation_candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_sentence_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_name", sa.String(length=120), nullable=False),
        sa.Column(
            "csi_items",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("vote_count", sa.Integer(), server_default="0", nullable=False),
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
            ["source_sentence_id"],
            ["source_sentences.id"],
            name=op.f("fk_annotation_candidates_source_sentence_id_source_sentences"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_annotation_candidates")),
        sa.UniqueConstraint(
            "source_sentence_id",
            "source_name",
            name="uq_candidate_sentence_source",
        ),
    )
    op.create_index(
        op.f("ix_annotation_candidates_source_name"),
        "annotation_candidates",
        ["source_name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_annotation_candidates_source_sentence_id"),
        "annotation_candidates",
        ["source_sentence_id"],
        unique=False,
    )

    op.create_table(
        "candidate_votes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_sentence_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("voter_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "choice",
            sa.Enum("candidate", "tie", "neither", name="vote_choice", native_enum=False),
            nullable=False,
        ),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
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
            "(choice = 'candidate' AND candidate_id IS NOT NULL) OR "
            "(choice IN ('tie', 'neither') AND candidate_id IS NULL)",
            name=op.f("ck_candidate_votes_vote_choice_candidate_consistency"),
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["annotation_candidates.id"],
            name=op.f("fk_candidate_votes_candidate_id_annotation_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_sentence_id"],
            ["source_sentences.id"],
            name=op.f("fk_candidate_votes_source_sentence_id_source_sentences"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["voter_id"],
            ["users.id"],
            name=op.f("fk_candidate_votes_voter_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_votes")),
        sa.UniqueConstraint(
            "source_sentence_id",
            "voter_id",
            name="uq_vote_sentence_voter",
        ),
    )
    op.create_index(
        op.f("ix_candidate_votes_candidate_id"),
        "candidate_votes",
        ["candidate_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_candidate_votes_source_sentence_id"),
        "candidate_votes",
        ["source_sentence_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_candidate_votes_voter_id"),
        "candidate_votes",
        ["voter_id"],
        unique=False,
    )

    op.add_column(
        "source_sentences",
        sa.Column(
            "voting_status",
            sa.Enum(
                "not_applicable",
                "pending",
                "tied",
                "resolved",
                name="voting_status",
                native_enum=False,
            ),
            server_default="not_applicable",
            nullable=False,
        ),
    )
    op.add_column(
        "source_sentences",
        sa.Column("winning_candidate_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        op.f("ix_source_sentences_voting_status"),
        "source_sentences",
        ["voting_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_source_sentences_winning_candidate_id"),
        "source_sentences",
        ["winning_candidate_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_source_sentences_winning_candidate_id",
        "source_sentences",
        "annotation_candidates",
        ["winning_candidate_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_source_sentences_winning_candidate_id",
        "source_sentences",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_source_sentences_winning_candidate_id"),
        table_name="source_sentences",
    )
    op.drop_index(
        op.f("ix_source_sentences_voting_status"),
        table_name="source_sentences",
    )
    op.drop_column("source_sentences", "winning_candidate_id")
    op.drop_column("source_sentences", "voting_status")

    op.drop_index(op.f("ix_candidate_votes_voter_id"), table_name="candidate_votes")
    op.drop_index(op.f("ix_candidate_votes_source_sentence_id"), table_name="candidate_votes")
    op.drop_index(op.f("ix_candidate_votes_candidate_id"), table_name="candidate_votes")
    op.drop_table("candidate_votes")

    op.drop_index(
        op.f("ix_annotation_candidates_source_sentence_id"),
        table_name="annotation_candidates",
    )
    op.drop_index(
        op.f("ix_annotation_candidates_source_name"),
        table_name="annotation_candidates",
    )
    op.drop_table("annotation_candidates")
