"""security hardening: pending TOTP, TOTP replay guard, key-bound devices, import key

Revision ID: e8c2f1a7d904
Revises: c3a9d1e7b452
Create Date: 2026-12-07 16:30:00.000000

The columns back the audit fixes H3 (stage a new TOTP secret without disabling the active
one, and reject a replayed login code), M4 (bind a device token to the API key that minted
it) and H7 (one imported document per origin pair).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8c2f1a7d904"
down_revision: str | None = "c3a9d1e7b452"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_pending_enc", sa.LargeBinary(), nullable=True))
    op.add_column("users", sa.Column("totp_last_counter", sa.Integer(), nullable=True))
    op.add_column(
        "device_tokens",
        sa.Column(
            "api_key_id",
            sa.String(length=64),
            sa.ForeignKey("api_keys.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_unique_constraint(
        "uq_document_origin_instance_document",
        "documents",
        ["origin_instance_id", "origin_document_id"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_document_origin_instance_document", "documents", type_="unique")
    op.drop_column("device_tokens", "api_key_id")
    op.drop_column("users", "totp_last_counter")
    op.drop_column("users", "totp_pending_enc")
