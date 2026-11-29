# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add the instance-level four-eyes override.

Revision ID: a7c1e9d2f4b6
Revises: c4d2f8a1b6e3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a7c1e9d2f4b6"
down_revision: str | None = "c4d2f8a1b6e3"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("instance", sa.Column("four_eyes_enabled", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("instance", "four_eyes_enabled")
