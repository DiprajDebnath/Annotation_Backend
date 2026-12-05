"""Add password_hash column to users table for JWT authentication

Revision ID: 0003_add_user_password_hash
Revises: 0002_add_candidate_voting
Create Date: 2026-12-05

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_add_user_password_hash"
down_revision: str | Sequence[str] | None = "0002_add_candidate_voting"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "password_hash",
            sa.String(length=255),
            server_default="",
            nullable=False,
        ),
    )
    op.alter_column("users", "password_hash", server_default=None)


def downgrade() -> None:
    op.drop_column("users", "password_hash")
