# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add the direct indexing mode and the per-account enablement.

Revision ID: c4e8a1d6f203
Revises: b7d4e2f9a1c6

The instance mode is stored off; the user flag is stored off for every existing account,
so an upgrade never enables direct indexing by itself (PROTOCOL §8.5, D155). The
provenance columns are nullable because no account has been granted the flag yet.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a1d6f203"
down_revision: str | None = "b7d4e2f9a1c6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "instance",
        sa.Column(
            "direct_index_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "instance",
        sa.Column("direct_index_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "instance",
        sa.Column("direct_index_updated_by", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "direct_index_allowed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "users",
        sa.Column("direct_index_allowed_by", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("direct_index_allowed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "direct_index_allowed_at")
    op.drop_column("users", "direct_index_allowed_by")
    op.drop_column("users", "direct_index_allowed")
    op.drop_column("instance", "direct_index_updated_by")
    op.drop_column("instance", "direct_index_updated_at")
    op.drop_column("instance", "direct_index_enabled")
