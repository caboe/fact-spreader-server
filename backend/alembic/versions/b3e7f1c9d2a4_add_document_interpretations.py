# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add document roles, the interpretation policy and cache-policy scoping.

Revision ID: b3e7f1c9d2a4
Revises: 9b1f4c2d7a80

A document is either evidence or an interpretation. The instance policy decides whether
interpretations can satisfy the gate. Federation change rows snapshot the export role so
a default export never includes an interpretation, and removing the FK lets a hard-deleted
withdrawn document keep its tombstone for peers that have not synced yet.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b3e7f1c9d2a4"
down_revision: str | None = "9b1f4c2d7a80"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("document_role", sa.String(length=20), nullable=False, server_default="evidence"),
    )
    op.add_column(
        "instance",
        sa.Column("interpretation_policy", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "instance",
        sa.Column("interpretation_policy_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "instance",
        sa.Column("interpretation_policy_updated_by", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "document_changes",
        sa.Column("document_role", sa.String(length=20), nullable=False, server_default="evidence"),
    )
    op.add_column(
        "claim_cache",
        sa.Column(
            "interpretation_policy",
            sa.String(length=30),
            nullable=False,
            server_default="context_only",
        ),
    )
    op.drop_constraint(
        "fk_document_changes_document_id_documents",
        "document_changes",
        type_="foreignkey",
    )


def downgrade() -> None:
    # Upgrade removed this FK so purge tombstones for deleted documents survive.
    # Restoring the FK fails on any such orphan row, so remove orphans first: their
    # document row no longer exists and cannot be referenced again.
    op.execute("DELETE FROM document_changes WHERE document_id NOT IN (SELECT id FROM documents)")
    op.create_foreign_key(
        "fk_document_changes_document_id_documents",
        "document_changes",
        "documents",
        ["document_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_column("claim_cache", "interpretation_policy")
    op.drop_column("document_changes", "document_role")
    op.drop_column("instance", "interpretation_policy_updated_by")
    op.drop_column("instance", "interpretation_policy_updated_at")
    op.drop_column("instance", "interpretation_policy")
    op.drop_column("documents", "document_role")
