"""Application configuration (PURPOSE §3.15, IMPLEMENT §3).

Every secret is a ``SecretStr`` so that an accidental ``repr(settings)`` or a structured
log line cannot leak it. Provider keys reach the database only through the bootstrap CLI,
where they are encrypted before the row is written.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# The placeholder that used to be accepted silently. Production must replace it: the same
# value protects provider keys, TOTP seeds and the federation signing key (finding M5).
INSECURE_DEFAULT_APP_SECRET = "dev-only-change-me-please-32-bytes-min"
# Values shipped in .env.example, docs or used as obvious test placeholders. The retest
# found that a 33-character placeholder and "a"*32 passed the production guard.
INSECURE_SECRET_MARKERS = (
    "replace-with",
    "change-me",
    "changeme",
    "dev-only",
    "your-",
    "example",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- runtime ---------------------------------------------------------------
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    public_base_url: str = "http://127.0.0.1:8000"
    app_secret_key: SecretStr = SecretStr(INSECURE_DEFAULT_APP_SECRET)

    # --- storage ---------------------------------------------------------------
    database_url: str = "postgresql+asyncpg://factspreader:factspreader@localhost:5432/app"
    redis_url: str = "redis://localhost:6379/0"

    # --- stock LightRAG ---------------------------------------------------------
    lightrag_base_url: str = "http://localhost:9621"
    lightrag_api_key: SecretStr = SecretStr("")
    lightrag_timeout_seconds: float = 180.0
    lightrag_top_k: int = 40
    lightrag_chunk_top_k: int = 20
    # The diagnostic /retrieval surface must not inherit the check pipeline's graph
    # breadth: every entity and relation it asks for is charged against LightRAG's shared
    # context budget, so top_k=40 returned fewer passages than top_k=10 (DECISIONS.md D65).
    lightrag_raw_top_k: int = 10
    lightrag_raw_chunk_top_k: int = 20
    # The relevance cut over LightRAG candidates (DECISIONS.md D68). A passage is kept when
    # its cosine similarity to the statement or query reaches the floor and lies within the
    # margin of the best passage of the same retrieval. Calibrated with bge-m3 on the
    # fixture and the dpa corpus; it is shared by checks, research and /retrieval.
    retrieval_relevance_floor: float = Field(default=0.40, ge=0.0, le=1.0)
    retrieval_relevance_margin: float = Field(default=0.15, ge=0.0, le=1.0)

    # --- internal LLM gateway ---------------------------------------------------
    internal_llm_key: SecretStr = SecretStr("")
    lightrag_internal_key: SecretStr = SecretStr("")
    internal_gateway_url: str = "http://127.0.0.1:8000/internal/llm/v1"
    llm_input_cost_per_mtok: float = 0.30
    llm_output_cost_per_mtok: float = 0.50
    monthly_budget_usd: float = 15.0
    user_budget_usd: float = 15.0
    provider_timeout_seconds: float = 120.0
    research_summary_timeout_seconds: float = 60.0
    cache_similarity_threshold: float = 0.93
    recheck_daily_budget: int = 200
    four_eyes_enabled: bool = False
    requests_per_day: int = 500
    user_text_chars: int = 20_000
    user_max_file_bytes: int = 20_000_000
    user_max_batch_files: int = 100
    setup_token: SecretStr = SecretStr("")
    context_retention_days: int = 90
    usage_event_retention_days: int = 90
    audit_retention_days: int = 365
    job_event_retention_days: int = 30
    job_retention_days: int = 90

    # --- bootstrap providers (Phase 1 only) ------------------------------------
    deepseek_api_key: SecretStr = SecretStr("")
    provider_chat_base_url: str = "https://api.deepseek.com/v1"
    provider_chat_model: str = "deepseek-flash"
    provider_embedding_base_url: str = "http://host.docker.internal:11434/v1"
    provider_embedding_model: str = "bge-m3"
    embedding_dim: int = 1024
    openrouter_api_key: SecretStr = SecretStr("")
    provider_vision_base_url: str = "https://openrouter.ai/api/v1"
    provider_vision_model: str = ""
    vision_enabled: bool = False

    # --- bootstrap admin (Phase 1; the setup wizard replaces it) ---------------
    bootstrap_admin_email: str = "admin@example.org"
    bootstrap_admin_password: SecretStr = SecretStr("change-me-now")

    # --- behaviour -------------------------------------------------------------
    supported_languages: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["en", "de", "fr", "es"]
    )
    default_response_language: str = "en"
    max_text_chars: int = 20_000
    url_fetch_timeout_seconds: float = 10.0
    url_fetch_max_bytes: int = 20_000_000
    upload_max_bytes: int = 20_000_000
    # Parser bounds before extraction: a page cap keeps a 20k-page PDF from blocking the
    # event loop, and the ZIP cap rejects a DOCX decompression bomb (finding H5).
    pdf_max_pages: int = 200
    docx_max_uncompressed_bytes: int = 100_000_000
    zip_max_compression_ratio: int = 200
    # Extraction quality flags. Both are off until the real-document evaluation supports
    # enabling them; the legacy parser remains the fallback in either case.
    html_main_content_enabled: bool = False
    url_pdf_tables_enabled: bool = False
    # Vision OCR is a fallback for scanned PDF pages, not an unconditional first pass.
    # A dense page costs roughly USD 0.004 at the configured vision model; the page cap
    # keeps one document below the price of a report.
    pdf_ocr_enabled: bool = True
    pdf_ocr_max_pages: int = 10
    pdf_ocr_min_chars: int = 200
    # A textless page is rendered before OCR; without a pixel cap a tiny PDF could ask for
    # a multi-gigabyte bitmap (retest H5c).
    pdf_ocr_max_pixels: int = 20_000_000
    image_max_bytes: int = 15_000_000
    image_max_pixels: int = 20_000_000
    rate_limit_per_minute: int = 60
    cors_extension_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # --- federation (v2, PROTOCOL §17) ------------------------------------------
    # The instance key pair is always created; the export surface additionally needs a
    # peer with `serve` on, so this flag only switches off the sync scheduler for an
    # instance that must not make outbound calls.
    federation_enabled: bool = True
    federation_sync_interval_minutes: int = 15
    federation_page_size: int = 100
    federation_page_size_max: int = 200
    federation_max_document_bytes: int = 10 * 1024 * 1024
    # The receiver may only narrow what a peer shares. `full_text` accepts every mode;
    # `metadata_only` turns every import into provenance without content.
    federation_max_import_redistribution: Literal["metadata_only", "excerpts_only", "full_text"] = (
        "full_text"
    )
    federation_rate_limit_per_minute: int = 300
    federation_request_timeout_seconds: float = 45.0
    # Outbound retry and circuit-breaker policy (PROTOCOL §17.8).
    federation_retry_attempts: int = 3
    federation_retry_base_seconds: float = 0.5
    federation_circuit_failures: int = 5
    federation_circuit_reset_seconds: int = 300
    # Registration and sync require https. The test harness runs two ASGI apps over an
    # injected transport on http; production refuses the override.
    federation_allow_insecure_http: bool = False
    # Exact CIDR allowlist for peers on a private network (PROTOCOL §17.5). Empty by
    # default; this is an allowlist, not a bypass.
    federation_allowed_private_cidrs: Annotated[list[str], NoDecode] = Field(default_factory=list)
    publisher_list_path: str = "../methodology/publishers.json"
    personas_path: str = "../PERSONAS.md"
    checklist_dir: str = "../methodology/checklists"
    pattern_list_path: str = "../methodology/patterns.json"
    fixture_corpus_dir: str = "../tests/fixtures/corpus"
    docs_openapi_path: str = "../docs/openapi.json"

    @field_validator("cors_extension_origins")
    @classmethod
    def _no_cors_wildcard(cls, value: object) -> object:
        if isinstance(value, str):
            value = [part.strip() for part in value.split(",") if part.strip()]
        if isinstance(value, list) and any(item == "*" for item in value):
            raise ValueError("A wildcard CORS origin is not allowed with credentials.")
        return value

    @field_validator("supported_languages", "cors_extension_origins", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("federation_allowed_private_cidrs", mode="before")
    @classmethod
    def _split_cidrs(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def allows_insecure_http(self) -> bool:
        """Never accept plain http in production, whatever the flag says."""
        return self.federation_allow_insecure_http and not self.is_production

    @property
    def secret_material(self) -> bytes:
        """Derive Fernet/session material from the deployment secret."""
        return self.app_secret_key.get_secret_value().encode("utf-8")

    @property
    def session_cookie_secure(self) -> bool:
        """Whether the session cookie carries ``Secure``.

        ``APP_ENV=production`` is the primary signal, but an operator who copies an
        environment template and forgets to change it would keep sending the session cookie
        over plain http. The published base URL is the second signal: an instance that is
        reached over https must never emit a non-Secure session cookie (retest M5).
        """
        return self.is_production or self.public_base_url.lower().startswith("https://")

    @model_validator(mode="after")
    def _production_must_not_use_dev_defaults(self) -> Settings:
        """Refuse the bundled default in production and any configured placeholder everywhere.

        The bundled default is a source-code constant: it is the value a bare ``Settings()``
        gets (unit tests, a local dev process without a `.env`), and it is refused as soon as
        a real deployment mode is selected. A value that merely *contains* a placeholder
        marker, by contrast, was configured on purpose — `cp .env.example .env` used to leave
        `APP_ENV=development` and skip the check entirely, so those are refused in every mode
        except ``test`` (retest M5). Length and entropy are enforced in production.
        """
        if self.app_env == "test":
            return self
        secret = self.app_secret_key.get_secret_value()
        lowered = secret.casefold()
        if secret == INSECURE_DEFAULT_APP_SECRET:
            if self.app_env == "production":
                raise ValueError(
                    "APP_SECRET_KEY must be set: the bundled default is public and would let "
                    "anyone with a database dump decrypt provider keys, TOTP seeds and the "
                    "federation signing key. Generate one with "
                    'python -c "import secrets; print(secrets.token_urlsafe(48))".'
                )
        elif any(marker in lowered for marker in INSECURE_SECRET_MARKERS):
            raise ValueError(
                "APP_SECRET_KEY is a template placeholder. Generate a random value: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))".'
            )
        if self.app_env == "production" and (len(secret) < 32 or len(set(secret)) < 8):
            raise ValueError(
                "APP_SECRET_KEY must be a random value of at least 32 characters with "
                "enough entropy when APP_ENV=production; repeated characters are refused."
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
