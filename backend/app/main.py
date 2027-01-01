"""FastAPI application factory and ASGI entrypoint (PROTOCOL §1, IMPLEMENT Phase 1)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as redis
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.internal.llm import _InternalAuthError
from app.api.internal.llm import router as internal_llm_router
from app.api.v1.checks import router as checks_router
from app.api.v1.claims import router as claims_router
from app.api.v1.config import router as config_router
from app.api.v1.devices import router as devices_router
from app.api.v1.documents import router as documents_router
from app.api.v1.editor import router as editor_router
from app.api.v1.federation import router as federation_export_router
from app.api.v1.health import router as health_router
from app.api.v1.instance import router as instance_router
from app.api.v1.openai import OpenAIAuthError
from app.api.v1.openai import router as openai_router
from app.api.v1.research import router as research_router
from app.api.v1.retrieval import compat_router as lightrag_query_router
from app.api.v1.retrieval import router as retrieval_router
from app.api.v1.usage import router as usage_router
from app.api.v1.users import router as users_router
from app.api.web.api_keys import router as api_keys_router
from app.api.web.auth import router as auth_router
from app.api.web.federation import router as federation_router
from app.api.web.setup import router as setup_router
from app.core.body_limit import BodyLimitMiddleware
from app.core.config import Settings, get_settings
from app.core.cors import TokenCorsMiddleware
from app.core.errors import AppError, app_error_handler, problem
from app.core.logging import RequestContextMiddleware, configure_logging
from app.core.ratelimit import RateLimiter
from app.db.models import Instance
from app.db.session import Database
from app.llm.client import LLMClient
from app.retrieval.lightrag import LightRAGClient
from app.services.federation.identity import ensure_instance_key
from app.services.federation.nonces import RedisNonceStore
from app.services.federation.ratelimit import RedisRateLimiter
from app.services.language import LanguageService
from app.services.methodology import Methodology
from app.services.methodology_overrides import effective_methodology_for
from app.services.persona_overrides import effective_personas
from app.services.personas import PersonaRegistry
from app.services.publisher_overrides import effective_publishers
from app.services.publishers import PublisherRegistry
from app.version import __version__

logger = logging.getLogger("app.main")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(settings)
        cache = redis.from_url(  # type: ignore[no-untyped-call]
            settings.redis_url, encoding="utf-8", decode_responses=True
        )
        app.state.settings = settings
        app.state.db = database
        app.state.redis = cache
        # Federation replay protection fails closed if Redis is unavailable; tests replace
        # this store and the transport.
        app.state.federation_nonces = RedisNonceStore(cache)
        app.state.federation_rate_limiter = RedisRateLimiter(cache)
        app.state.federation_transport = None
        # Tests inject a fake summary model; production builds the gateway client.
        app.state.federation_summary_llm = None
        async with database.session_factory() as key_session:
            if (
                await key_session.execute(select(Instance).limit(1))
            ).scalar_one_or_none() is not None:
                await ensure_instance_key(key_session, settings)
                await key_session.commit()
        app.state.publisher_base = PublisherRegistry.from_path(settings.publisher_list_path)
        async with database.session_factory() as session:
            app.state.publishers = await effective_publishers(session, settings.publisher_list_path)
        app.state.persona_base = PersonaRegistry.from_path(settings.personas_path)
        app.state.methodology_base = Methodology.load(
            settings.checklist_dir, settings.pattern_list_path
        )
        async with database.session_factory() as session:
            app.state.personas = await effective_personas(session, settings.personas_path)
            app.state.methodology = await effective_methodology_for(
                session, settings.checklist_dir, settings.pattern_list_path
            )
        app.state.language = LanguageService(
            settings.supported_languages, settings.default_response_language
        )
        app.state.lightrag = LightRAGClient(settings)
        # Embeds queries and passages for the relevance cut of research and /retrieval;
        # checks use their own pipeline client (DECISIONS.md D68).
        app.state.embedder = LLMClient(settings, consumer="retrieval")
        logger.info("application_started", extra={"event": "startup"})
        try:
            yield
        finally:
            await database.dispose()
            await cache.aclose()
            logger.info("application_stopped", extra={"event": "shutdown"})

    app = FastAPI(
        title="Fact Spreader",
        version=__version__,
        description=(
            "Fact-check and research service over an editorially approved corpus. "
            "Phase 1 exposes the check pipeline, jobs and the internal LLM gateway."
        ),
        lifespan=lifespan,
        docs_url="/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    app.add_middleware(RequestContextMiddleware)
    # Unauthenticated auth endpoints share this in-process limiter (finding M2). It lives
    # on the application instance so tests and restarts start with an empty window.
    app.state.auth_limiter = RateLimiter()
    if settings.cors_extension_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_extension_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-API-Key",
                "X-CSRF-Token",
                "Idempotency-Key",
            ],
            expose_headers=["ETag", "X-Request-Id", "RateLimit-Limit", "RateLimit-Remaining"],
        )
    # Outermost application middleware: an oversized request is rejected before FastAPI
    # parses it, so an anonymous body cannot exhaust memory (finding H5).
    app.add_middleware(BodyLimitMiddleware)
    # Outermost: handles /query preflights before body limit and session CORS run.

    app.add_middleware(TokenCorsMiddleware)

    app.add_exception_handler(AppError, app_error_handler)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        return problem(
            422,
            "validation_error",
            "The request body is invalid.",
            instance=str(request.url.path),
            extra={"errors": jsonable_encoder(exc.errors())},
        )

    @app.exception_handler(OpenAIAuthError)
    async def openai_auth_handler(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, OpenAIAuthError)
        return JSONResponse(
            status_code=exc.status,
            content={
                "error": {
                    "message": exc.message,
                    "type": "authentication_error",
                    "code": exc.code,
                    "param": None,
                }
            },
        )

    @app.exception_handler(_InternalAuthError)
    async def internal_auth_handler(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, _InternalAuthError)
        return JSONResponse(
            status_code=exc.status,
            content={
                "error": {
                    "message": "The internal gateway credential is missing or invalid.",
                    "type": "authentication_error",
                    "code": exc.code,
                    "param": None,
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_exception", extra={"route": request.url.path})
        return problem(
            500,
            "internal_error",
            "The request failed unexpectedly.",
            instance=str(request.url.path),
        )

    app.include_router(health_router)
    app.include_router(instance_router)
    app.include_router(checks_router)
    app.include_router(config_router)
    app.include_router(claims_router)
    app.include_router(devices_router)
    app.include_router(documents_router)
    app.include_router(editor_router)
    app.include_router(federation_export_router)
    app.include_router(users_router)
    app.include_router(openai_router)
    app.include_router(research_router)
    app.include_router(retrieval_router)
    app.include_router(lightrag_query_router)
    app.include_router(usage_router)
    app.include_router(api_keys_router)
    app.include_router(federation_router)
    app.include_router(auth_router)
    app.include_router(setup_router)

    def custom_openapi() -> dict[str, Any]:
        """Document the problem+json error envelope and the non-JSON responses.

        The handlers return RFC 7807-style problems with a stable code. FastAPI's default
        OpenAPI (JSON validation errors on 422 only) would make a contract checker report
        real error responses as undocumented, so every operation gets the envelope.
        """
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        components["Problem"] = {
            "type": "object",
            "required": ["type", "title", "status", "detail", "code"],
            "properties": {
                "type": {"type": "string"},
                "title": {"type": "string"},
                "status": {"type": "integer"},
                "detail": {"type": "string"},
                "code": {"type": "string"},
                "instance": {"type": "string", "nullable": True},
                "errors": {"type": "array", "items": {"type": "object"}},
            },
        }
        problem_response = {
            "description": "Problem details",
            "content": {
                "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
            },
        }
        for item in schema.get("paths", {}).values():
            for operation in item.values():
                if not isinstance(operation, dict) or "responses" not in operation:
                    continue
                for code, _response in list(operation["responses"].items()):
                    if code.startswith(("4", "5")):
                        operation["responses"][code] = dict(problem_response)
                for code in ("400", "401", "403", "404", "409", "413", "422", "429", "500", "503"):
                    operation["responses"].setdefault(code, dict(problem_response))
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    app.include_router(internal_llm_router, include_in_schema=False)
    return app


app = create_app()
