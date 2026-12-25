"""FastAPI application factory."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from functools import partial

import anyio
import anyio.to_thread
import structlog
from asgi_correlation_id import CorrelationIdMiddleware
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse
from prometheus_client import CONTENT_TYPE_LATEST
from scalar_fastapi import get_scalar_api_reference  # pyright: ignore[reportUnknownVariableType]

from ranker import metrics
from ranker.api import api_router
from ranker.api.auth import BrowserBoundary
from ranker.api.chat import STREAM_MODELS
from ranker.api.errors import install_error_handlers, use_error_envelope_in_openapi
from ranker.api.health import embedding_selfcheck
from ranker.db.engine import API_STATEMENT_SECONDS, create_engine_from_settings
from ranker.embeddings import Embedder, build_embedder
from ranker.llm.client import LLMGateway, build_gateway
from ranker.observability import RequestLogMiddleware, configure_logging, init_sentry
from ranker.search import retrieval
from ranker.settings import get_settings

log = structlog.get_logger("ranker.main")

# Versioned CDN URL, never unversioned (T-03-05).
SCALAR_JS_URL = "https://cdn.jsdelivr.net/npm/@scalar/api-reference@1.82.1"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    init_sentry(settings, "api")
    app.state.settings = settings
    app.state.engine = create_engine_from_settings(
        settings, statement_seconds=API_STATEMENT_SECONDS
    )
    app.state.db_gauges = metrics.DbGauges(app.state.engine, settings.llm_monthly_budget_usd)
    # Each argon2 hash takes 64 MiB, so a burst of log-ins must queue on a small server.
    app.state.password_limiter = anyio.CapacityLimiter(2)
    embedder: Embedder | None
    try:
        embedder = await anyio.to_thread.run_sync(partial(build_embedder, settings))
    except Exception as exc:  # keep healthz alive; readyz reports model=false
        log.error("embedder_load_failed", error_type=type(exc).__name__)
        embedder = None
    app.state.embedder = embedder
    gateway: LLMGateway | None
    try:
        gateway = build_gateway(app.state.engine, settings)
    except Exception as exc:  # search degrades without the LLM; never fail startup
        log.error("gateway_init_failed", error_type=type(exc).__name__)
        gateway = None
    app.state.gateway = gateway
    # One inference at startup; readyz reports this cached result (CR-01).
    app.state.embedding_check = await embedding_selfcheck(embedder)
    refresh = None
    if settings.search_projection:
        await retrieval.warm(app.state.engine)
        refresh = asyncio.create_task(retrieval.refresh(app.state.engine))
    try:
        yield
    finally:
        if refresh is not None:
            refresh.cancel()
            with suppress(asyncio.CancelledError):
                await refresh
        await app.state.engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="TopFit API",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.include_router(api_router, prefix="/api")
    install_error_handlers(app)
    use_error_envelope_in_openapi(app, STREAM_MODELS)

    @app.get("/api/docs", include_in_schema=False)
    async def scalar_docs() -> HTMLResponse:
        return get_scalar_api_reference(
            openapi_url=str(app.openapi_url), title="TopFit API", scalar_js_url=SCALAR_JS_URL
        )

    # Outside /api on purpose: Caddy sends only /api to this service, so this is not public.
    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics(request: Request) -> Response:
        body = metrics.render() + await request.app.state.db_gauges.render()
        return Response(body, media_type=CONTENT_TYPE_LATEST)

    app.add_middleware(BrowserBoundary)
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(CorrelationIdMiddleware)  # last = outermost, request id set first
    return app


app = create_app()
