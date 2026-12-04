# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cache generated federation summaries and record the export content hash.

Revision ID: f2c8a1d4e907
Revises: d4f7b2c9a1e6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "f2c8a1d4e907"
down_revision: str | None = "d4f7b2c9a1e6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("document_changes", sa.Column("content_hash", sa.String(80), nullable=True))
    op.execute(
        """
        UPDATE document_changes
        SET content_hash = documents.content_hash
        FROM documents
        WHERE documents.id = document_changes.document_id
        """
    )
    op.create_table(
        "federation_summaries",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "document_id",
            sa.String(64),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("model_id", sa.String(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "document_id", "version", "language", "model_id", name="uq_federation_summary"
        ),
    )
    op.create_index("ix_federation_summaries_document_id", "federation_summaries", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_federation_summaries_document_id", table_name="federation_summaries")
    op.drop_table("federation_summaries")
    op.drop_column("document_changes", "content_hash")
