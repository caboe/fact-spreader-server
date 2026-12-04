# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add the federation tables, the origin fields and the export change log.

The revision is additive: no document content is rewritten (PROTOCOL §17.10). Existing
documents get ``origin_version = version`` and stay locally owned; the change log is seeded
with one row per exportable document so a new peer's first walk is a true snapshot.

Revision ID: d4f7b2c9a1e6
Revises: b8e2f4a6c1d3

One advisory-lock key serialises change-log inserts; see
``app/services/federation/changes.py``. The value here only documents the constant.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d4f7b2c9a1e6"
down_revision: str | None = "b8e2f4a6c1d3"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("origin_version", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("via_instance_id", sa.String(64), nullable=True))
    op.add_column("documents", sa.Column("approval_method", sa.String(20), nullable=True))
    op.add_column(
        "documents", sa.Column("peer_approved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("documents", sa.Column("peer_summary", postgresql.JSONB(), nullable=True))
    op.execute("UPDATE documents SET origin_version = version")

    op.create_table(
        "instance_signing_keys",
        sa.Column("kid", sa.String(64), primary_key=True),
        sa.Column("public_key", sa.String(200), nullable=False),
        sa.Column("private_key_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "federation_peers",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("base_url", sa.String(500), nullable=False, unique=True),
        sa.Column("instance_id", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False, server_default=""),
        sa.Column("trust_cap", sa.String(1), nullable=False, server_default="B"),
        sa.Column("approval_mode", sa.String(20), nullable=False, server_default="review"),
        sa.Column("pull", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("serve", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("blocked_reason", sa.String(80), nullable=True),
        sa.Column("last_cursor", sa.Text(), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", postgresql.JSONB(), nullable=True),
        sa.Column("created_by", sa.String(64), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "federation_peer_keys",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "peer_id",
            sa.String(64),
            sa.ForeignKey("federation_peers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kid", sa.String(64), nullable=False),
        sa.Column("public_key", sa.String(200), nullable=False),
        sa.Column("fingerprint", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("peer_id", "kid", name="uq_federation_peer_key"),
    )
    op.create_index("ix_federation_peer_keys_peer_id", "federation_peer_keys", ["peer_id"])

    op.create_table(
        "document_changes",
        sa.Column("seq", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "document_id",
            sa.String(64),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(30), nullable=False),
        sa.Column("license", sa.String(200), nullable=True),
        sa.Column("redistribution", sa.String(40), nullable=False, server_default="metadata_only"),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("seq"),
    )
    op.create_index("ix_document_changes_document_id", "document_changes", ["document_id"])
    op.create_index("ix_document_changes_changed_at", "document_changes", ["changed_at"])

    # Seed the snapshot. A document that is already withdrawn is not seeded; there is
    # nothing to withdraw on the other side (PROTOCOL §17.4). Imported documents are
    # excluded because an instance never passes on what it received.
    op.execute(
        """
        INSERT INTO document_changes
            (document_id, version, state, license, redistribution, deleted, changed_at)
        SELECT d.id, d.version, d.state, d.license, d.redistribution, false,
               COALESCE(d.approved_at, d.updated_at)
        FROM documents d
        WHERE d.state IN ('approved', 'indexing', 'indexed')
          AND d.deleted = false
          AND d.origin_document_id = d.id
        """
    )


def downgrade() -> None:
    op.drop_index("ix_document_changes_changed_at", table_name="document_changes")
    op.drop_index("ix_document_changes_document_id", table_name="document_changes")
    op.drop_table("document_changes")
    op.drop_index("ix_federation_peer_keys_peer_id", table_name="federation_peer_keys")
    op.drop_table("federation_peer_keys")
    op.drop_table("federation_peers")
    op.drop_table("instance_signing_keys")
    op.drop_column("documents", "peer_summary")
    op.drop_column("documents", "peer_approved_at")
    op.drop_column("documents", "approval_method")
    op.drop_column("documents", "via_instance_id")
    op.drop_column("documents", "origin_version")
