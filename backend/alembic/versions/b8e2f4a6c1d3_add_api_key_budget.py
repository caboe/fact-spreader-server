# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add an optional per-key LLM budget.

Revision ID: b8e2f4a6c1d3
Revises: a7c1e9d2f4b6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b8e2f4a6c1d3"
down_revision: str | None = "a7c1e9d2f4b6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("llm_budget_usd", sa.Numeric(12, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("api_keys", "llm_budget_usd")
