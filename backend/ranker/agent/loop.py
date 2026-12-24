"""One bounded, grounded agent turn (SPEC 11.1).

A turn is claimed in one short transaction: the user message, the extraction task, an empty
assistant row and a tool row holding a lease. The lease makes a second turn in the same
conversation wait, and the pre-made rows keep message order fixed. No transaction or
connection is held while the model streams.

The assistant row starts as ``interrupted`` and is filled in exactly once, whether the turn
completes, the model or budget fails, or the caller stops reading.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Coroutine
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

import anyio
import structlog
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.agent.audit import NEUTRAL_FALLBACK, audit_reply, decide
from ranker.agent.context import build_context
from ranker.agent.events import AgentEvent, Done, Error, Jobs, Token, ToolStatus
from ranker.agent.grounding import MARKER_RE, MarkerFilter
from ranker.agent.intent import wants_profile
from ranker.agent.schemas import TOOL_SPECS, load_system_prompt
from ranker.agent.tools import LABELS, WRITE_TOOLS, ToolExecutor, ToolOutcome
from ranker.embeddings.embedder import Embedder
from ranker.llm.client import LLMGateway, RoundEnd, TextDelta, ToolCall
from ranker.llm.errors import LLMError, LLMOutputInvalid
from ranker.llm.providers import MessageParam
from ranker.search.models import JobResult
from ranker.services import conversations
from ranker.services.memory_extraction import enqueue_extraction
from ranker.settings import Settings

log = structlog.get_logger("ranker.agent.loop")

MAX_ROUNDS = 6  # model requests per turn, the repair included
_MAX_CALLS_PER_ROUND = 4
_MAX_OUTPUT_TOKENS = 1500
_MAX_CARDS = 8
# Refreshed every round; only a dead process ever lets it run out.
_LEASE_SECONDS = 600
_TITLE_CHARS = 60
UNAVAILABLE = "Chat is unavailable right now. You can still search jobs."
_INTERNAL = "Something went wrong. Please try again."
FULL = "This conversation is full. Start a new chat."
_BUSY = "A reply is still being written. Wait for it to finish, then send again."
_INTERRUPTED = "That reply was interrupted. Send your message again."
_UNFINISHED = "I couldn't finish that. Please try rephrasing your request."
_REPAIR = (
    "Automatic check: some job references in your reply were not from tool results and were "
    "removed. Write one short corrected line that cites only jobs returned by a tool."
)
_ASKED = (
    "You have already asked a clarifying question in this conversation. Do not ask another; "
    "search with what you know."
)
_MAX_PROFILE_QUESTIONS = 4
_PROFILING = (
    "The user wants to build a profile here. You may ask {left} more short questions about it, "
    "one per reply."
)

Status = Literal["complete", "interrupted", "failed"]


@dataclass
class _Turn:
    owner: UUID
    conversation_id: UUID
    user_message_id: int
    reply_id: int
    tool_row_id: int
    said: str = ""  # everything streamed so far, already verified
    uses: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    results: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    job_ids: list[int] = field(default_factory=list[int])  # every job a tool returned
    shown: list[int] = field(default_factory=list[int])  # jobs from the latest lookup
    compared: list[int] = field(default_factory=list[int])  # shown side by side with the reply
    fallback: bool = False
    degraded: bool = False
    stored: bool = False

    def say(self, piece: str) -> Token:
        self.said += piece
        return Token(piece)

    def cited(self) -> list[int]:
        """Jobs that get a card. A compared job counts even if the reply does not name it."""
        return list(dict.fromkeys([*self.compared, *map(int, MARKER_RE.findall(self.said))]))


@dataclass(frozen=True)
class _Replay:
    conversation_id: UUID
    message_id: int
    content: str
    cited: list[int]
    status: str


async def _uncancelled[T](work: Coroutine[Any, Any, T]) -> tuple[T, bool]:
    """Finish ``work`` even if the caller is being cancelled; the bool says it was."""
    task = asyncio.ensure_future(work)
    cancelled = False
    with anyio.CancelScope(shield=True):
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
    return task.result(), cancelled


async def _live_lease(conn: AsyncConnection, conversation_id: UUID) -> bool:
    return bool(
        await conn.scalar(
            text("""
        SELECT true FROM messages
        WHERE conversation_id=:cid AND role='tool' AND tool_calls->0->>'type'='lease'
          AND CAST(tool_calls->0->>'until' AS timestamptz) > clock_timestamp()
        LIMIT 1
    """),
            {"cid": conversation_id},
        )
    )


async def _set_lease(conn: AsyncConnection, tool_row_id: int) -> None:
    await conn.execute(
        text("""
        UPDATE messages SET tool_calls=jsonb_build_array(jsonb_build_object(
            'type','lease','until',clock_timestamp() + make_interval(secs => :secs)))
        WHERE id=:id
    """),
        {"id": tool_row_id, "secs": _LEASE_SECONDS},
    )


async def _existing(
    conn: AsyncConnection, owner: UUID, conversation_id: UUID | None, turn_key: UUID
) -> _Replay | Literal["busy"] | None:
    """The turn already admitted under this key, if any.

    One statement, so a turn that finishes meanwhile cannot be read as interrupted and idle.
    """
    done = (
        await conn.execute(
            text("""
        SELECT a.conversation_id,a.id,a.content,a.cited_job_ids,a.status,
            EXISTS(SELECT 1 FROM messages t
                WHERE t.conversation_id=a.conversation_id AND t.role='tool'
                  AND t.tool_calls->0->>'type'='lease'
                  AND CAST(t.tool_calls->0->>'until' AS timestamptz) > clock_timestamp()) AS leased
        FROM messages u
        JOIN messages a ON a.conversation_id=u.conversation_id AND a.turn_key=u.turn_key
            AND a.role='assistant'
        WHERE u.user_id=:owner AND u.turn_key=:key AND u.role='user'
          AND (CAST(:cid AS uuid) IS NULL OR u.conversation_id=CAST(:cid AS uuid))
        LIMIT 1
    """),
            {"owner": owner, "key": turn_key, "cid": conversation_id},
        )
    ).first()
    if done is None:
        return None
    if done.status == "interrupted" and done.leased:
        return "busy"
    return _Replay(
        done.conversation_id, done.id, done.content, list(done.cited_job_ids), done.status
    )


async def _replayed(engine: AsyncEngine, turn: _Replay) -> list[AgentEvent]:
    async with engine.connect() as conn:
        items, closed = await conversations.job_cards(conn, turn.cited)
        compared = await conversations.compared_jobs(conn, turn.conversation_id)
    events: list[AgentEvent] = []
    if turn.content:
        events.append(Token(turn.content))
    if items:
        events.append(Jobs(items, sorted(closed), compared.get(turn.message_id, [])))
    if turn.status == "complete":
        events.append(Done(turn.conversation_id, turn.message_id, False))
    else:
        events.append(Error("internal", _INTERRUPTED))
    return events


async def replay_turn(
    engine: AsyncEngine, owner: UUID, conversation_id: UUID | None, turn_key: UUID
) -> list[AgentEvent] | None:
    """Events for a ``turn_key`` already admitted, else None. Reads only: nothing can run,
    so a caller may skip its admission limits when this answers."""
    async with engine.connect() as conn:
        found = await _existing(conn, owner, conversation_id, turn_key)
    if found is None:
        return None
    if isinstance(found, str):
        return [Error("rate_limited", _BUSY)]
    return await _replayed(engine, found)


async def _claim(
    engine: AsyncEngine,
    owner: UUID,
    conversation_id: UUID | None,
    message: str,
    turn_key: UUID,
    max_user_messages: int,
) -> _Turn | _Replay | str:
    """Admit the turn once. A string is the reason it was refused."""
    async with engine.begin() as conn:
        # One claim at a time per owner, so two requests cannot both see "not started".
        await conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
            {"key": f"chat-turn:{owner}"},
        )
        if found := await _existing(conn, owner, conversation_id, turn_key):
            return found
        if conversation_id is None:
            title = " ".join(message.split())[:_TITLE_CHARS]
            conversation_id = await conversations.create_conversation(conn, owner, title)
        elif await conversations.get_owned(conn, owner, conversation_id) is None:
            return "missing"
        elif await _live_lease(conn, conversation_id):
            return "busy"
        elif (
            await conversations.count_user_messages(conn, owner, conversation_id)
            >= max_user_messages
        ):
            return "full"
        ids: list[int] = []
        rows: tuple[tuple[Literal["user", "assistant", "tool"], str, Status], ...] = (
            ("user", message, "complete"),
            ("assistant", "", "interrupted"),
            ("tool", "", "complete"),
        )
        for role, content, status in rows:
            ids.append(
                await conversations.append_message(
                    conn,
                    owner,
                    conversation_id,
                    role=role,
                    content=content,
                    turn_key=turn_key,
                    status=status,
                )
            )
        await _set_lease(conn, ids[2])
        await enqueue_extraction(conn, owner, ids[0])
    user_message_id, reply_id, tool_row_id = ids
    return _Turn(owner, conversation_id, user_message_id, reply_id, tool_row_id)


async def _store(engine: AsyncEngine, turn: _Turn, status: Status) -> None:
    """Fill in the turn's two rows and release the lease."""
    results = list(turn.results)
    if turn.job_ids:
        results.append({"type": "job_ids", "ids": list(dict.fromkeys(turn.job_ids))})
    if turn.compared:
        results.append({"type": "comparison", "ids": turn.compared})
    update = text("""
        UPDATE messages SET content=:content,cited_job_ids=CAST(:cited AS bigint[]),
            tool_calls=:calls,status=:status
        WHERE id=:id AND user_id=:owner
    """).bindparams(bindparam("calls", type_=JSONB(none_as_null=True)))
    async with engine.begin() as conn:
        await conn.execute(
            update,
            {
                "id": turn.reply_id,
                "owner": turn.owner,
                "content": turn.said,
                "cited": turn.cited(),
                "calls": turn.uses or None,
                "status": status,
            },
        )
        await conn.execute(
            update,
            {
                "id": turn.tool_row_id,
                "owner": turn.owner,
                "content": "",
                "cited": [],
                "calls": results or None,
                "status": "complete",
            },
        )
        await conn.execute(
            text("""
            UPDATE conversations SET updated_at=clock_timestamp()
            WHERE id=:cid AND user_id=:owner
        """),
            {"cid": turn.conversation_id, "owner": turn.owner},
        )
    turn.stored = True


async def _known_jobs(conn: AsyncConnection, turn: _Turn) -> set[int]:
    """Every job ID a tool has returned in this conversation."""
    rows = await conn.scalars(
        text("""
        SELECT CAST(id.value AS bigint) FROM messages m
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE WHEN jsonb_typeof(m.tool_calls)='array' THEN m.tool_calls ELSE '[]' END
        ) AS block
        CROSS JOIN LATERAL jsonb_array_elements_text(block.value->'ids') AS id
        WHERE m.conversation_id=:cid AND m.user_id=:owner AND m.role='tool'
          AND block.value->>'type'='job_ids'
        UNION
        SELECT unnest(cited_job_ids) FROM messages
        WHERE conversation_id=:cid AND user_id=:owner
    """),
        {"cid": turn.conversation_id, "owner": turn.owner},
    )
    return set(rows)


async def _last_cards(conn: AsyncConnection, turn: _Turn) -> list[JobResult]:
    """The cards of the latest earlier reply that had any, in display order."""
    ids = await conn.scalar(
        text("""
        SELECT cited_job_ids FROM messages
        WHERE conversation_id=:cid AND user_id=:owner AND role='assistant' AND id<:reply
          AND cardinality(cited_job_ids)>0
        ORDER BY id DESC LIMIT 1
    """),
        {"cid": turn.conversation_id, "owner": turn.owner, "reply": turn.reply_id},
    )
    cards, _ = await conversations.job_cards(conn, list(ids or []))
    return cards


async def _questions(conn: AsyncConnection, turn: _Turn) -> int:
    """How many earlier replies asked a question without looking anything up."""
    return int(
        await conn.scalar(
            text("""
        SELECT count(*) FROM messages
        WHERE conversation_id=:cid AND user_id=:owner AND role='assistant' AND id<:reply
          AND strpos(content,'?')>0 AND cardinality(cited_job_ids)=0
          AND NOT jsonb_path_exists(COALESCE(tool_calls,'[]'),
              '$[*] ? (@.name <> "update_profile" && @.name <> "update_preferences")')
    """),
            {"cid": turn.conversation_id, "owner": turn.owner, "reply": turn.reply_id},
        )
        or 0
    )


async def _question_note(conn: AsyncConnection, turn: _Turn) -> str:
    """What the model is told about asking another question."""
    asked = await _questions(conn, turn)
    said = await conn.scalars(
        text("""
        SELECT content FROM messages
        WHERE conversation_id=:cid AND user_id=:owner AND role='user' AND id<:reply
    """),
        {"cid": turn.conversation_id, "owner": turn.owner, "reply": turn.reply_id},
    )
    if any(wants_profile(message) for message in said):
        left = _MAX_PROFILE_QUESTIONS - asked
        return _PROFILING.format(left=left) if left > 0 else _ASKED
    return _ASKED if asked else ""


async def _run_tools(
    turn: _Turn, executor: ToolExecutor, calls: list[ToolCall]
) -> AsyncGenerator[ToolStatus | dict[str, Any]]:
    """Run one round's calls, then yield its tool_result blocks in the model's order.

    Writes go first and one at a time, so a search in the same round sees the new
    preferences. Reads are independent and run together.
    """
    outcomes: dict[str, ToolOutcome] = {}

    def status(call: ToolCall, state: Literal["running", "done", "error"]) -> ToolStatus:
        return ToolStatus(call.name, state, LABELS.get(call.name, "Working…"))

    def record(call: ToolCall, outcome: ToolOutcome) -> ToolStatus:
        outcomes[call.id] = outcome
        turn.uses.append(
            {"type": "tool_use", "id": call.id, "name": call.name, "input": dict(call.input)}
        )
        turn.results.append(outcome.history_block)
        turn.job_ids.extend(outcome.job_ids)
        if not outcome.failed and call.name not in WRITE_TOOLS and outcome.job_ids:
            turn.shown = list(outcome.job_ids)
            if call.name == "compare_jobs":
                turn.compared = list(outcome.job_ids)
        turn.degraded |= outcome.degraded
        return status(call, "error" if outcome.failed else "done")

    run, skipped = calls[:_MAX_CALLS_PER_ROUND], calls[_MAX_CALLS_PER_ROUND:]
    for call in (c for c in run if c.name in WRITE_TOOLS):
        yield status(call, "running")
        yield record(call, await executor.execute(call))
    reads = [c for c in run if c.name not in WRITE_TOOLS]
    for call in reads:
        yield status(call, "running")
    finished = await asyncio.gather(*(executor.execute(c) for c in reads))
    for event in [record(c, o) for c, o in zip(reads, finished, strict=True)]:
        yield event
    for call in calls:
        outcome = outcomes.get(call.id)
        if outcome is None and call in skipped:
            yield {
                "type": "tool_result",
                "tool_use_id": call.id,
                "content": "not run: too many tool calls at once",
                "is_error": True,
            }
        elif outcome is not None:
            yield outcome.tool_result_block


async def _rounds(
    engine: AsyncEngine,
    gateway: LLMGateway,
    settings: Settings,
    embedder: Embedder | None,
    turn: _Turn,
    message: str,
) -> AsyncGenerator[AgentEvent]:
    # A transaction, because an overflowing window queues the summary task on it.
    async with engine.begin() as conn:
        context = await build_context(conn, turn.owner, turn.conversation_id)
    async with engine.connect() as conn:
        allowed = await _known_jobs(conn, turn)
        note = await _question_note(conn, turn)
        last_cards = await _last_cards(conn, turn)
    static = load_system_prompt()
    private = "\n".join(p for p in (context.private_system, note) if p)
    messages: list[MessageParam] = list(context.messages)
    executor = ToolExecutor(
        engine,
        settings,
        turn.owner,
        turn.conversation_id,
        allowed,
        message,
        message_id=turn.user_message_id,
        embedder=embedder,
        last_cards=last_cards,
    )
    repairs = 0
    for number in range(1, MAX_ROUNDS + 1):
        async with engine.begin() as conn:
            await _set_lease(conn, turn.tool_row_id)
        marker_filter = MarkerFilter(executor.allowed)
        calls: list[ToolCall] = []
        end: RoundEnd | None = None
        raw = streamed = ""
        lead = "\n\n" if turn.said else ""
        size = len(json.dumps([static, private, TOOL_SPECS, messages]).encode())
        stream = gateway.run_tools(
            purpose="agent_turn",
            system_static=static,
            system_private=private,
            tools=TOOL_SPECS,
            messages=list(messages),
            max_tokens=_MAX_OUTPUT_TOKENS,
            est_input_tokens=size // 3,
            user_id=turn.owner,
        )
        async with aclosing(stream) as items:
            async for item in items:
                if isinstance(item, TextDelta):
                    raw += item.text
                    piece = marker_filter.feed(item.text)
                    if piece:
                        streamed += piece
                        yield turn.say(lead + piece)
                        lead = ""
                elif isinstance(item, ToolCall):
                    calls.append(item)
                else:
                    end = item
        result = marker_filter.close()
        if tail := result.text[len(streamed) :]:
            yield turn.say(lead + tail)
        if end is None:  # run_tools raises rather than end without it
            raise LLMOutputInvalid("the round did not end")
        if calls:
            if number == MAX_ROUNDS:
                break  # there is no round left to read the results
            blocks: list[dict[str, Any]] = []
            async for event in _run_tools(turn, executor, calls):
                if isinstance(event, ToolStatus):
                    yield event
                else:
                    blocks.append(event)
            messages.append({"role": "assistant", "content": end.assistant_content})
            messages.append({"role": "user", "content": blocks})
            continue
        audit = audit_reply(raw, result, frozenset(executor.allowed), repairs)
        verdict = decide(audit)
        log.info(
            "agent_grounding",
            attempted=len(audit.attempted_ids),
            blocked=len(audit.blocked_ids),
            violations=audit.delivered_violations,
            verdict=verdict,
            rounds=number,
        )
        if verdict == "ok":
            turn.fallback = not turn.said.strip()
            return
        if verdict == "repair" and number < MAX_ROUNDS and end.assistant_content:
            repairs += 1
            messages.append({"role": "assistant", "content": end.assistant_content})
            messages.append({"role": "user", "content": _REPAIR})
            continue
        break
    turn.fallback = True


def _closing_text(turn: _Turn, failed: bool) -> str:
    """Text added after the model's: the fallback line and the cards it stands for."""
    missing = [] if turn.cited() else turn.shown[:_MAX_CARDS]
    parts: list[str] = []
    if turn.fallback and not failed:
        parts.append(NEUTRAL_FALLBACK if turn.shown or turn.cited() else _UNFINISHED)
    if missing:
        parts.append(" ".join(f"[[job:{i}]]" for i in missing))
    added = "\n\n".join(parts)
    return f"\n\n{added}" if added and turn.said else added


async def _converse(
    engine: AsyncEngine,
    gateway: LLMGateway,
    settings: Settings,
    embedder: Embedder | None,
    turn: _Turn,
    message: str,
) -> AsyncGenerator[AgentEvent]:
    status: Status = "complete"
    error: Error | None = None
    try:
        async with aclosing(_rounds(engine, gateway, settings, embedder, turn, message)) as events:
            async for event in events:
                yield event
    except LLMError as exc:
        log.warning("agent_turn_interrupted", error_type=type(exc).__name__)
        status, error = "interrupted", Error("llm_unavailable", UNAVAILABLE)
    except Exception as exc:
        log.error("agent_turn_failed", error_type=type(exc).__name__)
        status, error = "failed", Error("internal", _INTERNAL)
    try:
        if closing := _closing_text(turn, error is not None):
            yield turn.say(closing)
        _, cancelled = await _uncancelled(_store(engine, turn, status))
        if cancelled:
            raise asyncio.CancelledError
        async with engine.connect() as conn:
            items, closed = await conversations.job_cards(conn, turn.cited())
    except Exception as exc:
        log.error("agent_turn_not_stored", error_type=type(exc).__name__)
        yield Error("internal", _INTERNAL)
        return
    if items:
        yield Jobs(items, sorted(closed), turn.compared)
    yield error or Done(turn.conversation_id, turn.reply_id, turn.degraded)


async def run_turn(
    *,
    engine: AsyncEngine,
    gateway: LLMGateway,
    settings: Settings,
    owner: UUID,
    conversation_id: UUID | None,
    message: str,
    turn_key: UUID,
    embedder: Embedder | None,
) -> AsyncGenerator[AgentEvent]:
    """Run one turn for the session's ``owner``. The last event is ``Done`` or ``Error``.

    Callers that stop early must ``aclose()`` the iterator (or be cancelled). A repeated
    ``turn_key`` replays the stored reply and runs nothing; retrying a failed turn needs a
    new key.
    """
    message = message.replace("\x00", "")
    try:
        claim, cancelled = await _uncancelled(
            _claim(
                engine,
                owner,
                conversation_id,
                message,
                turn_key,
                settings.chat_max_user_messages,
            )
        )
    except Exception as exc:
        log.error("agent_turn_not_started", error_type=type(exc).__name__)
        yield Error("internal", _INTERNAL)
        return
    if isinstance(claim, str):
        if claim == "busy":
            yield Error("rate_limited", _BUSY)
        elif claim == "full":
            yield Error("conversation_full", FULL)
        else:
            yield Error("internal", "Conversation not found.")
        return
    if isinstance(claim, _Replay):
        for event in await _replayed(engine, claim):
            yield event
        return
    try:
        if cancelled:
            raise asyncio.CancelledError
        async with aclosing(
            _converse(engine, gateway, settings, embedder, claim, message)
        ) as events:
            async for event in events:
                yield event
    finally:
        if not claim.stored:
            try:
                await _uncancelled(_store(engine, claim, "interrupted"))
            except Exception as exc:
                log.error("agent_turn_not_stored", error_type=type(exc).__name__)
