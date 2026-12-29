"""Database models for the Phase 1 vertical slice.

Nested result payloads are JSONB because a result is an immutable, versioned document
(DECISIONS.md D7). Configuration, provenance, jobs, usage and audit rows are relational so
the queries that matter now are plain SQL.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector  # type: ignore[import-untyped]
from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Instance(Base):
    __tablename__ = "instance"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="Fact Spreader")
    organization: Mapped[str | None] = mapped_column(String(200))
    contact: Mapped[str | None] = mapped_column(String(200))
    setup_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    overview_public: Mapped[bool] = mapped_column(Boolean, default=False)
    # None keeps the deployment's FOUR_EYES_ENABLED default; an explicit value is an
    # instance policy set through the admin API and is audited.
    four_eyes_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # The minimum source grade a passage needs to count toward the gate. NULL means the
    # instance never saved the setting and resolves to DEFAULT_GATE_MIN_QUALITY (D145).
    gate_min_quality: Mapped[str | None] = mapped_column(String(1), nullable=True)
    gate_min_quality_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    gate_min_quality_updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # How a check treats documents with document_role=interpretation. NULL means the
    # instance never saved the choice and resolves to context_only (the safe default).
    interpretation_policy: Mapped[str | None] = mapped_column(String(30), nullable=True)
    interpretation_policy_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    interpretation_policy_updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The instance-wide direct indexing mode (PROTOCOL §8.5, D155). Off by default; an
    # administrator sets it explicitly and every change is audited. Four-eyes suspends it
    # at request time, so the stored value stays as set.
    direct_index_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    direct_index_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    direct_index_updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    corpus_version: Mapped[str] = mapped_column(String(80), default="sha256:empty")
    monthly_budget_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), default=Decimal("15.000000")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    permissions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    roles: Mapped[list[str]] = mapped_column(JSONB, default=list)
    denied_permissions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    requests_per_day: Mapped[int | None] = mapped_column(Integer)
    text_chars: Mapped[int | None] = mapped_column(Integer)
    max_file_bytes: Mapped[int | None] = mapped_column(Integer)
    max_batch_files: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Per-account direct indexing enablement (PROTOCOL §8.5, D155). Not a permission: the
    # flag is in no role template, defaults off for every account, and the guard on
    # `direct_index_allowed_by` records the last grant or revocation.
    direct_index_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    direct_index_allowed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direct_index_allowed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    totp_secret_enc: Mapped[bytes | None] = mapped_column()
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # A new secret is staged here until the user confirms it with a current code. The
    # active `totp_secret_enc` stays valid during enrollment, so an attacker who can call
    # setup cannot lock the owner out before the owner confirms (finding H3).
    totp_pending_enc: Mapped[bytes | None] = mapped_column()
    # The last accepted TOTP time step, so a captured login code cannot be replayed into a
    # second session within its validity window.
    totp_last_counter: Mapped[int | None] = mapped_column(Integer)
    totp_recovery_codes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    llm_budget_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("15.000000"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SessionToken(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(500))
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(lazy="joined")


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    key_prefix: Mapped[str] = mapped_column(String(24))
    permissions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    requests_per_day: Mapped[int | None] = mapped_column(Integer)
    text_chars: Mapped[int | None] = mapped_column(Integer)
    max_file_bytes: Mapped[int | None] = mapped_column(Integer)
    max_batch_files: Mapped[int | None] = mapped_column(Integer)
    # None inherits the user/instance ceilings; a value can only tighten them.
    llm_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeviceToken(Base):
    __tablename__ = "device_tokens"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Set when a bearer credential with `devices:manage` minted the token: the device is
    # then bound to that key and dies with it, and key quotas still apply (finding M4).
    api_key_id: Mapped[str | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_prefix: Mapped[str] = mapped_column(String(24))
    permissions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (UniqueConstraint("result_id", "user_id", name="uq_feedback_result_user"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    result_id: Mapped[str] = mapped_column(ForeignKey("results.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Provider(Base):
    __tablename__ = "providers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(40), default="openai_compatible")
    base_url: Mapped[str] = mapped_column(String(500))
    api_key_enc: Mapped[bytes | None] = mapped_column()
    is_local: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ModelRecord(Base):
    __tablename__ = "models"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider_id: Mapped[str] = mapped_column(
        ForeignKey("providers.id", ondelete="CASCADE"), index=True
    )
    gateway_alias: Mapped[str | None] = mapped_column(String(80), unique=True)
    source_model_id: Mapped[str | None] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL"), index=True
    )
    model_name: Mapped[str] = mapped_column(String(200))
    capabilities: Mapped[list[str]] = mapped_column(JSONB, default=list)
    context_window: Mapped[int | None] = mapped_column(Integer)
    embedding_dim: Mapped[int | None] = mapped_column(Integer)
    multilingual: Mapped[bool] = mapped_column(Boolean, default=False)
    is_local: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    input_cost_per_mtok: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    output_cost_per_mtok: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    provider: Mapped[Provider] = relationship(lazy="joined")
    capability_tests: Mapped[list[ModelCapabilityTest]] = relationship(
        back_populates="model", cascade="all, delete-orphan"
    )


class ModelCapabilityTest(Base):
    """Last probe result per capability; only ``tested`` satisfies a mandatory role."""

    __tablename__ = "model_capability_tests"
    __table_args__ = (UniqueConstraint("model_id", "capability", name="uq_model_capability"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), index=True)
    capability: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str] = mapped_column(String(500), default="")
    dimension: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    tested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    model: Mapped[ModelRecord] = relationship(back_populates="capability_tests")


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Document(Base):
    __tablename__ = "documents"
    # The import duplicate key (PROTOCOL §8, §17.6): one document per origin pair, so a
    # second peer cannot shadow or duplicate another instance's document (finding H7).
    __table_args__ = (
        UniqueConstraint(
            "origin_instance_id", "origin_document_id", name="uq_document_origin_instance_document"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(500))
    publisher: Mapped[str] = mapped_column(String(300))
    authors: Mapped[list[str]] = mapped_column(JSONB, default=list)
    publication_date: Mapped[date | None] = mapped_column(Date)
    url: Mapped[str | None] = mapped_column(String(2000))
    doi: Mapped[str | None] = mapped_column(String(300))
    dataset_id: Mapped[str | None] = mapped_column(String(300))
    source_quality: Mapped[str] = mapped_column(String(1), default="D")
    source_quality_basis: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Document-level role. approval/retrieval treat evidence and interpretation
    # differently only when the instance interpretation_policy says so.
    document_role: Mapped[str] = mapped_column(
        String(20), default="evidence", server_default="evidence", nullable=False
    )
    domain_tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    language: Mapped[str] = mapped_column(String(16), default="en")
    license: Mapped[str | None] = mapped_column(String(200))
    redistribution: Mapped[str] = mapped_column(String(40), default="metadata_only")
    origin_instance_id: Mapped[str] = mapped_column(String(64))
    origin_document_id: Mapped[str] = mapped_column(String(64))
    # The origin's version of an imported document. NULL for a local document; the v2
    # migration backfills it from ``version`` (PROTOCOL §17.10).
    origin_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The peer that delivered an imported document. NULL for a local one and the marker
    # that an imported document is never re-exported (PROTOCOL §17.4).
    via_instance_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # How the document was approved: ``editor`` or ``peer_adoption`` (PROTOCOL §3.10).
    approval_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The peer's approval time, shown before the local approval exists.
    peer_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The peer's generated description, stored as JSONB so it never becomes document text.
    peer_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(30), default="received", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    content_type: Mapped[str] = mapped_column(String(40), default="text/markdown")
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    figures: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    notes: Mapped[str | None] = mapped_column(Text)
    duplicate_of: Mapped[str | None] = mapped_column(String(64))
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True)
    curator_organization: Mapped[str | None] = mapped_column(String(200))
    submitted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    versions: Mapped[list[DocumentVersion]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DocumentBatch(Base):
    __tablename__ = "document_batches"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    state: Mapped[str] = mapped_column(String(30), default="received", index=True)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    estimated_usd: Mapped[str] = mapped_column(String(30), default="0")
    submitted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentBulkAction(Base):
    """A reviewed selection and one editorial change applied to it.

    The preview row is the snapshot the editor confirmed: its items are the only documents
    an execution may touch, even if the queue filters match something else by then. A
    large selection continues through the worker in committed chunks, so the row also
    carries the durable progress the editor can reload (PROTOCOL §8.8).
    """

    __tablename__ = "document_bulk_actions"
    __table_args__ = (Index("ix_document_bulk_actions_actor_created", "actor_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(30))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # The publisher-list version the quality override was based on at preview time.
    list_version: Mapped[str] = mapped_column(String(80), default="")
    selector_kind: Mapped[str] = mapped_column(String(20))
    selector: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="preview", index=True)
    matched: Mapped[int] = mapped_column(Integer, default=0)
    eligible: Mapped[int] = mapped_column(Integer, default=0)
    changed: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    skipped_reasons: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    preview_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentBulkActionItem(Base):
    """One preview-eligible document and whether execution has reached it.

    An item is committed together with the document change and its audit row. A retried
    worker therefore skips finished items and cannot apply the same change twice.
    """

    __tablename__ = "document_bulk_action_items"
    __table_args__ = (
        Index("ix_document_bulk_action_items_pending", "action_id", "status", "position"),
    )

    action_id: Mapped[str] = mapped_column(
        ForeignKey("document_bulk_actions.id", ondelete="CASCADE"), primary_key=True
    )
    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    before_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version", name="uq_document_version"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(80))
    content_md: Mapped[str] = mapped_column(Text)
    file_path: Mapped[str | None] = mapped_column(String(1000))
    raw_bytes: Mapped[bytes | None] = mapped_column()
    raw_media_type: Mapped[str | None] = mapped_column(String(100))
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    document: Mapped[Document] = relationship(back_populates="versions")
    passages: Mapped[list[Passage]] = relationship(
        back_populates="document_version", cascade="all, delete-orphan"
    )


class Passage(Base):
    __tablename__ = "passages"
    __table_args__ = (
        UniqueConstraint("document_version_id", "content_hash", name="uq_passage_version_hash"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE"), index=True
    )
    content_hash: Mapped[str] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(Text)
    locator: Mapped[str | None] = mapped_column(String(300))
    figure_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    document_version: Mapped[DocumentVersion] = relationship(back_populates="passages")


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_state_created", "state", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), default="check")
    state: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    result_id: Mapped[str | None] = mapped_column(String(64), index=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_by: Mapped[str | None] = mapped_column(String(100))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClaimCache(Base):
    """Semantic fast-mode cache over normalized claims.

    The embedding is the corpus embedding model's vector; a hit is only valid for the
    same corpus version. The row points at the full result it may serve.
    """

    __tablename__ = "claim_cache"
    __table_args__ = (Index("ix_claim_cache_corpus", "corpus_version"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    normalized_text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(1024))
    result_id: Mapped[str] = mapped_column(ForeignKey("results.id", ondelete="CASCADE"), index=True)
    corpus_version: Mapped[str] = mapped_column(String(80))
    language: Mapped[str] = mapped_column(String(16))
    # The gate minimum the cached result was computed with; a lookup only reuses entries
    # written under the current value (D145).
    gate_min_quality: Mapped[str] = mapped_column(String(1), nullable=False, server_default="B")
    interpretation_policy: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default="context_only", default="context_only"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChunkEmbedding(Base):
    """Our own embedding of a retrieved passage, for the relevance cut (DECISIONS.md D68).

    LightRAG's ``/query/data`` returns no similarity scores, so the relevance cut re-embeds
    each candidate passage through the gateway. The vector depends only on the passage text
    and the corpus embedding model, so it is cached here by content hash and model; a model
    change (an explicit re-index) simply misses the cache.
    """

    __tablename__ = "chunk_embeddings"

    content_hash: Mapped[str] = mapped_column(String(80), primary_key=True)
    model_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(1024))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Result(Base):
    __tablename__ = "results"
    __table_args__ = (Index("ix_results_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    previous_result_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), default="complete")
    preliminary: Mapped[bool] = mapped_column(Boolean, default=False)
    turn_type: Mapped[str] = mapped_column(String(40), default="new_claim")
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    detected_language: Mapped[str] = mapped_column(String(16), default="en")
    response_language: Mapped[str] = mapped_column(String(16), default="en")
    overall_verdict: Mapped[str | None] = mapped_column(String(40), index=True)
    overall_explanation: Mapped[str | None] = mapped_column(Text)
    statements: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    contradictions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    argument_issues: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    clarification_questions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    moderation: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    renderings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    pipeline: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)


class JobEvent(Base):
    __tablename__ = "job_events"
    __table_args__ = (UniqueConstraint("job_id", "seq", name="uq_job_event_seq"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UsageEvent(Base):
    __tablename__ = "usage_events"
    __table_args__ = (Index("ix_usage_created_consumer", "created_at", "consumer"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_id: Mapped[str | None] = mapped_column(String(80), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    api_key_id: Mapped[str | None] = mapped_column(String(64))
    consumer: Mapped[str] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    cost_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[int] = mapped_column(Integer, default=200)
    data_classes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UsageRollup(Base):
    """Monthly usage aggregates kept after the detail events are purged.

    The rollup has no request id and no content, only counts and costs (hard invariant 16).
    ``user_id`` is the empty string for system calls so the unique key is enforceable.
    """

    __tablename__ = "usage_rollups"
    __table_args__ = (
        UniqueConstraint(
            "month", "user_id", "consumer", "provider", "model", name="uq_usage_rollup"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    month: Mapped[date] = mapped_column(Date, index=True)
    user_id: Mapped[str] = mapped_column(String(64), default="")
    consumer: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200))
    events: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ModerationEvent(Base):
    __tablename__ = "moderation_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    result_id: Mapped[str | None] = mapped_column(String(64), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    categories: Mapped[list[str]] = mapped_column(JSONB, default=list)
    action: Mapped[str] = mapped_column(String(20), default="allow")
    output_replaced: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CorpusGap(Base):
    __tablename__ = "corpus_gaps"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    normalized_topic: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    query: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16), default="en")
    topics: Mapped[list[str]] = mapped_column(JSONB, default=list)
    frequency: Mapped[int] = mapped_column(Integer, default=1)
    sample_result_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    state: Mapped[str] = mapped_column(String(20), default="open")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ContradictionRecord(Base):
    __tablename__ = "contradictions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    statement_text: Mapped[str] = mapped_column(Text)
    result_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    supporting: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    refuting: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    state: Mapped[str] = mapped_column(String(20), default="open")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("principal_id", "key", name="uq_idempotency_principal_key"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    principal_id: Mapped[str] = mapped_column(String(80), index=True)
    key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(80))
    status_code: Mapped[int] = mapped_column(Integer)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[str | None] = mapped_column(String(64), index=True)
    actor_type: Mapped[str] = mapped_column(String(30), default="user")
    action: Mapped[str] = mapped_column(String(80))
    object_type: Mapped[str | None] = mapped_column(String(60))
    object_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InstanceSigningKey(Base):
    """The instance's Ed25519 identity, published in ``GET /v1/instance`` (PROTOCOL §17.2).

    The private key is encrypted with the provider-key key, so a database dump without
    ``APP_SECRET_KEY`` cannot impersonate the instance.
    """

    __tablename__ = "instance_signing_keys"

    kid: Mapped[str] = mapped_column(String(64), primary_key=True)
    public_key: Mapped[str] = mapped_column(String(200))
    private_key_encrypted: Mapped[bytes] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FederationPeer(Base):
    """One registered peer and the two directional flags (PROTOCOL §17.1)."""

    __tablename__ = "federation_peers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    base_url: Mapped[str] = mapped_column(String(500), unique=True)
    instance_id: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    trust_cap: Mapped[str] = mapped_column(String(1), default="B")
    approval_mode: Mapped[str] = mapped_column(String(20), default="review")
    # The editor who chose the current approval policy; used as the approver for an
    # `auto` import (PROTOCOL §17.6, D106).
    approval_mode_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approval_mode_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pull: Mapped[bool] = mapped_column(Boolean, default=False)
    serve: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="active")
    blocked_reason: Mapped[str | None] = mapped_column(String(80))
    # Opaque cursor issued by the peer; only the peer can interpret it.
    last_cursor: Mapped[str | None] = mapped_column(Text)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FederationPeerKey(Base):
    """A peer's published signing key, kept including retired keys for audit."""

    __tablename__ = "federation_peer_keys"
    __table_args__ = (UniqueConstraint("peer_id", "kid", name="uq_federation_peer_key"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    peer_id: Mapped[str] = mapped_column(
        ForeignKey("federation_peers.id", ondelete="CASCADE"), index=True
    )
    kid: Mapped[str] = mapped_column(String(64))
    public_key: Mapped[str] = mapped_column(String(200))
    fingerprint: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FederationSummaryCache(Base):
    """A generated export summary, cached per version, language and model.

    The key is exactly what invalidates it: a new document version, a different language or
    a different summary model produces a miss. The text is a description, never document
    content (PROTOCOL §17.7).
    """

    __tablename__ = "federation_summaries"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "version", "language", "model_id", name="uq_federation_summary"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    language: Mapped[str] = mapped_column(String(16))
    model_id: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentChange(Base):
    """Append-only export change log (PROTOCOL §17.4).

    ``seq`` is a BIGSERIAL; writes take a transaction-scoped advisory lock so the insert
    order equals the commit order and a cursor can never skip a committed change. Rows are
    never pruned and never updated.
    """

    __tablename__ = "document_changes"

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # Deliberately not a FK: the change log must survive the hard delete of a withdrawn
    # document, otherwise a peer that has not synced yet would never learn the tombstone.
    document_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(30))
    # The export role this change belongs to. A reclassification away from evidence
    # writes a tombstone in the evidence scope so default peers withdraw their copy.
    document_role: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="evidence", default="evidence"
    )
    license: Mapped[str | None] = mapped_column(String(200))
    redistribution: Mapped[str] = mapped_column(String(40), default="metadata_only")
    # Lets a receiver skip the bundle fetch when the content cannot have changed.
    content_hash: Mapped[str | None] = mapped_column(String(80))
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
