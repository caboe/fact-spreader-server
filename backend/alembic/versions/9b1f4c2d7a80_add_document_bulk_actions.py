# SPDX-License-Identifier: AGPL-3.0-or-later
"""Store reviewed bulk selections and their per-document progress.

Revision ID: 9b1f4c2d7a80
Revises: c4e8a1d6f203

A bulk action starts as a preview snapshot and may continue as a worker job. Both the
snapshot and the per-item outcome have to survive a reload or a worker retry; keeping
them only in a request or job payload would let a retry touch a different set.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9b1f4c2d7a80"
down_revision: str | None = "c4e8a1d6f203"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "document_bulk_actions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("list_version", sa.String(length=80), nullable=False),
        sa.Column("selector_kind", sa.String(length=20), nullable=False),
        sa.Column("selector", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("matched", sa.Integer(), nullable=False),
        sa.Column("eligible", sa.Integer(), nullable=False),
        sa.Column("changed", sa.Integer(), nullable=False),
        sa.Column("skipped", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("skipped_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("preview_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_document_bulk_actions_actor_created",
        "document_bulk_actions",
        ["actor_id", "created_at"],
    )
    op.create_index(
        "ix_document_bulk_actions_actor_id", "document_bulk_actions", ["actor_id"]
    )
    op.create_index("ix_document_bulk_actions_status", "document_bulk_actions", ["status"])
    op.create_table(
        "document_bulk_action_items",
        sa.Column("action_id", sa.String(length=64), nullable=False),
        sa.Column("document_id", sa.String(length=64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("code", sa.String(length=60), nullable=True),
        sa.Column("before_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["action_id"], ["document_bulk_actions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("action_id", "document_id"),
    )
    op.create_index(
        "ix_document_bulk_action_items_pending",
        "document_bulk_action_items",
        ["action_id", "status", "position"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_bulk_action_items_pending", table_name="document_bulk_action_items"
    )
    op.drop_table("document_bulk_action_items")
    op.drop_index("ix_document_bulk_actions_status", table_name="document_bulk_actions")
    op.drop_index("ix_document_bulk_actions_actor_id", table_name="document_bulk_actions")
    op.drop_index(
        "ix_document_bulk_actions_actor_created", table_name="document_bulk_actions"
    )
    op.drop_table("document_bulk_actions")
