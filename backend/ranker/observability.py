"""Structured JSON logging with request IDs and PII redaction (SEC-07, OPS-04).

Rule: never log user text (resume text, chat messages) under the ``message`` or
``content`` keys, or anywhere else. Those keys are masked by :func:`redact` as a safety
net, and the structlog event name lives under ``event`` for the same reason.

Every record, whether it comes from structlog, the stdlib (uvicorn, SQLAlchemy, Alembic)
or loguru (fastembed), is rendered by one ``ProcessorFormatter`` so that the redaction
processor sees all of it.
"""

import logging
import re
import sys
import time
from typing import TYPE_CHECKING, Any, Literal, TextIO, cast
from urllib.parse import urlsplit

import structlog
from asgi_correlation_id import correlation_id
from structlog.types import EventDict, Processor, WrappedLogger

from ranker.metrics import count_request

if TYPE_CHECKING:
    from sentry_sdk.transport import Transport

    from ranker.settings import Settings

REDACT_KEYS: frozenset[str] = frozenset(
    {
        "resume_text",
        "message",
        "content",
        "email",
        "password",
        "authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "app_key",
        "app_id",
        "api_key",
        "anthropic_api_key",
        "x-admin-token",
        "admin_token",
        "openrouter_api_key",
        "q",
        "query_text",
    }
)
MASK = "[REDACTED]"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
QUERY_SECRET_RE = re.compile(r"(?i)\b(app_key|app_id|api_key|key|token)=([^&\s\"']+)")


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        items = cast("dict[Any, Any]", value)
        return {k: MASK if str(k).lower() in REDACT_KEYS else _scrub(v) for k, v in items.items()}
    if isinstance(value, list | tuple):
        return [_scrub(v) for v in cast("list[Any]", value)]
    if isinstance(value, str):
        return QUERY_SECRET_RE.sub(r"\1=[REDACTED]", EMAIL_RE.sub("[EMAIL]", value))
    return value


def redact(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """structlog processor: mask sensitive keys at any depth and emails in free text."""
    return _scrub(event_dict)  # type: ignore[no-any-return]


def add_request_id(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    rid = correlation_id.get()
    if rid:
        event_dict["request_id"] = rid
    return event_dict


_LOGURU_LEVELS = {
    "TRACE": logging.DEBUG,
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "SUCCESS": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def _forward_loguru() -> None:
    try:
        from loguru import logger as loguru_logger  # pyright: ignore[reportMissingImports]
    except ImportError:
        return

    def _sink(message: Any) -> None:
        record = message.record
        level = _LOGURU_LEVELS.get(record["level"].name, logging.INFO)
        logging.getLogger("fastembed").log(level, "%s", record["message"])

    loguru_logger.remove()
    loguru_logger.add(_sink, level="INFO", format="{message}")


def configure_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    """Configure structlog + stdlib + loguru to emit single-line redacted JSON. Idempotent."""
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        add_request_id,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[*shared, structlog.stdlib.ExtraAdder()],
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.ExceptionRenderer(
                structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
            ),
            redact,
            structlog.processors.JSONRenderer(),
        ],
    )
    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    # httpx logs every request URL at INFO, and source API keys travel in the query string
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    _forward_loguru()


def _clean_exception(value: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"type": str(value.get("type", ""))[:100]}
    # The message is never sent: exceptions embed raw input (resume text, emails, tokens).
    if value.get("module"):
        out["module"] = str(value["module"])[:200]
    trace = cast("dict[str, Any]", value.get("stacktrace") or {})
    frames = cast("list[dict[str, Any]]", trace.get("frames") or [])
    if frames:
        out["stacktrace"] = {
            "frames": [
                {k: f[k] for k in ("filename", "function", "lineno") if k in f} for f in frames
            ]
        }
    return out


def scrub_event(event: dict[str, Any], hint: Any) -> dict[str, Any] | None:
    """Sentry before_send: rebuild the event from an allow-list (T-05-09-01).

    Cookies, headers, bodies, query strings, user, breadcrumbs, locals, prompts and
    resume text never survive because nothing is copied except the fields named here.
    """
    out: dict[str, Any] = {}
    for key in ("event_id", "timestamp", "platform", "level", "environment", "release"):
        if key in event:
            out[key] = event[key]
    if event.get("transaction"):
        out["transaction"] = str(event["transaction"])[:200]
    tags = cast("dict[str, Any]", event.get("tags") or {})
    component = tags.get("component")
    if component:
        out["tags"] = {"component": str(component)}
    exc_block = cast("dict[str, Any]", event.get("exception") or {})
    values = cast("list[dict[str, Any]]", exc_block.get("values") or [])
    if values:
        out["exception"] = {"values": [_clean_exception(v) for v in values]}
    request = cast("dict[str, Any]", event.get("request") or {})
    if request.get("url"):
        out["request"] = {
            "url": urlsplit(str(request["url"])).path,
            "method": str(request.get("method", ""))[:10],
        }
    return out


def _drop_breadcrumb(crumb: Any, hint: Any) -> None:
    return None


def init_sentry(
    settings: Settings,
    component: Literal["api", "worker"],
    *,
    transport: Transport | None = None,
) -> bool:
    """Start Sentry only when SENTRY_DSN is set; otherwise stay completely inert."""
    dsn = settings.sentry_dsn.get_secret_value() if settings.sentry_dsn else ""
    if not dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration

    sentry_sdk.init(
        dsn=dsn,
        environment=settings.sentry_environment,
        release=settings.sentry_release,
        auto_enabling_integrations=False,  # explicit, minimal integration set
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=0.0,  # transactions would bypass before_send
        before_send=scrub_event,  # pyright: ignore[reportArgumentType]
        before_breadcrumb=_drop_breadcrumb,
        integrations=[
            StarletteIntegration(transaction_style="url"),
            LoggingIntegration(level=None, event_level=None),
        ],
        transport=transport,
    )
    sentry_sdk.set_tag("component", component)
    return True


class RequestLogMiddleware:
    """Pure ASGI middleware: one ``request`` log line (path only) and count per HTTP request."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = 500

        async def send_wrapper(message: Any) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            seconds = time.perf_counter() - start
            count_request(
                method=scope["method"],
                path=scope["path"],
                template=getattr(scope.get("route"), "path", None),
                status=status,
                seconds=seconds,
            )
            structlog.get_logger("ranker.request").info(
                "request",
                method=scope["method"],
                path=scope["path"],
                status=status,
                duration_ms=round(seconds * 1000, 1),
            )
