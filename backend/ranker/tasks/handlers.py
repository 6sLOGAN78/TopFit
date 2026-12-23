"""Task handler registry: ingestion, enrichment, expiry, chat memory and feedback."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial
from typing import Literal
from uuid import UUID

import anyio.to_thread
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.embeddings.embedder import Embedder
from ranker.llm.client import LLMGateway
from ranker.llm.errors import BudgetExceeded, LLMOutputInvalid, LLMUnavailable
from ranker.settings import Settings
from ranker.tasks.queue import Task, TaskDeferred

Handler = Callable[[Task], Awaitable[None]]

# Kinds a user is waiting for. They get their own lane; every other kind shares the second.
FAST_KINDS = frozenset({"feedback_recompute", "memory_extract", "conversation_summary"})

log = structlog.get_logger("ranker.tasks.handlers")


def make_ingest_handler(settings: Settings, engine: AsyncEngine) -> Handler:
    from ranker.embeddings.embedder import build_embedder
    from ranker.ingest.pipeline import (
        RunQuotaReached,
        SourceLocked,
        SourceNotConfigured,
        run_ingest,
    )
    from ranker.ingest.sources import UnknownSource

    embedder: Embedder | None = None
    lock = asyncio.Lock()

    async def shared_embedder() -> Embedder:
        nonlocal embedder
        async with lock:
            if embedder is None:
                embedder = await anyio.to_thread.run_sync(partial(build_embedder, settings))
            return embedder

    async def handler(task: Task) -> None:
        source = task.payload.get("source")
        mode = task.payload.get("mode", "incremental")
        if not isinstance(source, str) or mode not in ("incremental", "backfill"):
            raise ValueError("invalid ingest payload")
        run_mode: Literal["incremental", "backfill"] = (
            "backfill" if mode == "backfill" else "incremental"
        )
        try:
            await run_ingest(
                engine, settings, source, mode=run_mode, embedder=await shared_embedder()
            )
        except (SourceLocked, RunQuotaReached, SourceNotConfigured) as exc:
            log.info("ingest_skipped", source=source, reason=type(exc).__name__)
        except UnknownSource:
            log.warning("ingest_skipped", source=source, reason="UnknownSource")

    return handler


def make_expire_ttl_handler(engine: AsyncEngine) -> Handler:
    from ranker.config_loader import load_config
    from ranker.ingest.expiry import ExpiryConfig, expire_ttl
    from ranker.ingest.sources import SourcesConfig

    async def handler(task: Task) -> None:
        source = task.payload.get("source")
        if not isinstance(source, str):
            raise ValueError("invalid expire_ttl payload")
        section = load_config("sources.yaml", SourcesConfig).root.get(source)
        if section is None or section.expiry_policy != "ttl":
            log.info("expire_ttl_not_applicable", source=source)
            return
        expired = await expire_ttl(
            engine,
            source=source,
            cfg=ExpiryConfig.model_validate(section.model_dump()),
            now=datetime.now(UTC),
        )
        log.info("expire_ttl_done", source=source, expired=expired)

    return handler


def make_dedupe_sweep_handler(engine: AsyncEngine) -> Handler:
    from ranker.ingest.dedupe import sweep_dedupe

    async def handler(task: Task) -> None:
        del task
        stats = await sweep_dedupe(engine)
        log.info("dedupe_sweep_done", changed=stats.changed, duplicates=stats.duplicates)

    return handler


def make_boards_recheck_handler(settings: Settings, engine: AsyncEngine) -> Handler:
    from ranker.ingest.boards import run_board_maintenance

    async def handler(task: Task) -> None:
        result = await run_board_maintenance(engine, settings)
        log.info(
            "boards_recheck_done",
            added=len(result.added),
            rejected=len(result.rejected),
            dropped=len(result.dropped),
        )

    return handler


# Deferral does not consume attempts, so private-text tasks are bounded by age instead.
_MAX_TASK_AGE_S = 7 * 86400
_MIN_DEFER_S = 60.0
_MAX_DEFER_S = 6 * 3600.0


async def _run_private(
    engine: AsyncEngine, task: Task, work: Callable[[], Awaitable[None]]
) -> None:
    """Run an LLM job over chat text; postpone it while the budget or the model is unavailable."""
    try:
        await work()
    except (BudgetExceeded, LLMUnavailable) as exc:
        async with engine.connect() as conn:
            age = float(
                await conn.scalar(
                    text("SELECT EXTRACT(EPOCH FROM now()-created_at) FROM tasks WHERE id=:id"),
                    {"id": task.id},
                )
                or 0
            )
        if age >= _MAX_TASK_AGE_S:
            log.warning("memory_task_abandoned", kind=task.kind, error_type=type(exc).__name__)
            return
        # Waiting as long as the task is old doubles the delay each time.
        raise TaskDeferred(min(max(age, _MIN_DEFER_S), _MAX_DEFER_S)) from None
    except LLMOutputInvalid:
        # Drop the chain: validation errors quote the model output, which may repeat chat text.
        raise LLMOutputInvalid("invalid model output") from None


def make_memory_extract_handler(
    settings: Settings, engine: AsyncEngine, gateway: LLMGateway
) -> Handler:
    async def handler(task: Task) -> None:
        owner, message_id = task.payload.get("owner"), task.payload.get("message_id")
        if not isinstance(owner, str) or not isinstance(message_id, int):
            raise ValueError("invalid memory_extract payload")

        async def work() -> None:
            # Imported on first use: these chat modules would slow every worker start.
            from ranker.services.memory_extraction import extract_and_apply

            await extract_and_apply(engine, gateway, settings, UUID(owner), message_id)

        await _run_private(engine, task, work)

    return handler


def make_conversation_summary_handler(engine: AsyncEngine, gateway: LLMGateway) -> Handler:
    async def handler(task: Task) -> None:
        owner, cid = task.payload.get("owner"), task.payload.get("conversation_id")
        if not isinstance(owner, str) or not isinstance(cid, str):
            raise ValueError("invalid conversation_summary payload")

        async def work() -> None:
            from ranker.agent.context import summarize_conversation

            if await summarize_conversation(engine, gateway, UUID(owner), UUID(cid)):
                raise TaskDeferred(_MIN_DEFER_S)  # more backlog, or the row changed

        await _run_private(engine, task, work)

    return handler


def make_feedback_handler(settings: Settings, engine: AsyncEngine) -> Handler:
    from ranker.services.feedback_vector import recompute_feedback

    async def handler(task: Task) -> None:
        owner, version = task.payload.get("user_id"), task.payload.get("version")
        if not isinstance(owner, str) or not isinstance(version, int):
            raise ValueError("invalid feedback_recompute payload")
        await recompute_feedback(engine, UUID(owner), settings.embed_model, version)

    return handler


def build_handlers(settings: Settings, engine: AsyncEngine) -> dict[str, Handler]:
    from ranker.ingest.enrich import make_backlog_handler, make_enrich_handler
    from ranker.llm.client import build_gateway

    gateway = build_gateway(engine, settings)
    return {
        "enrich_job": make_enrich_handler(engine, gateway),
        "enrich_backlog": make_backlog_handler(engine),
        "ingest": make_ingest_handler(settings, engine),
        "expire_ttl": make_expire_ttl_handler(engine),
        "dedupe_sweep": make_dedupe_sweep_handler(engine),
        "boards_recheck": make_boards_recheck_handler(settings, engine),
        "memory_extract": make_memory_extract_handler(settings, engine, gateway),
        "conversation_summary": make_conversation_summary_handler(engine, gateway),
        "feedback_recompute": make_feedback_handler(settings, engine),
    }
