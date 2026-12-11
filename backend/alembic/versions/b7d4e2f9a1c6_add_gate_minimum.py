"""add the configurable gate minimum

Revision ID: b7d4e2f9a1c6
Revises: e8c2f1a7d904
Create Date: 2026-12-11 22:40:00.000000

The instance value is nullable: NULL means "never saved" and resolves to the default B
(D145). Existing semantic-cache entries were computed under B, so the server default
backfills them with B; a lookup only reuses entries written under the current value.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d4e2f9a1c6"
down_revision: str | None = "e8c2f1a7d904"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "instance",
        sa.Column("gate_min_quality", sa.String(length=1), nullable=True),
    )
    op.add_column(
        "instance",
        sa.Column("gate_min_quality_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "instance",
        sa.Column("gate_min_quality_updated_by", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "claim_cache",
        sa.Column(
            "gate_min_quality",
            sa.String(length=1),
            nullable=False,
            server_default="B",
        ),
    )


def downgrade() -> None:
    op.drop_column("claim_cache", "gate_min_quality")
    op.drop_column("instance", "gate_min_quality_updated_by")
    op.drop_column("instance", "gate_min_quality_updated_at")
    op.drop_column("instance", "gate_min_quality")
