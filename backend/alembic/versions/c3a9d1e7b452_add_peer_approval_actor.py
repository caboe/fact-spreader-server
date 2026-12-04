# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record the editor who chose a peer's approval policy.

`approval_mode = auto` needs a named acting editor for the imported approval (D106); the
backfill uses the peer's creator so an existing auto peer is not left without one.

Revision ID: c3a9d1e7b452
Revises: f2c8a1d4e907
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c3a9d1e7b452"
down_revision: str | None = "f2c8a1d4e907"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "federation_peers",
        sa.Column("approval_mode_by", sa.String(64), sa.ForeignKey("users.id"), nullable=True),
    )
    op.add_column(
        "federation_peers",
        sa.Column("approval_mode_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE federation_peers
        SET approval_mode_by = created_by,
            approval_mode_at = updated_at
        WHERE approval_mode = 'auto'
        """
    )


def downgrade() -> None:
    op.drop_column("federation_peers", "approval_mode_at")
    op.drop_column("federation_peers", "approval_mode_by")
