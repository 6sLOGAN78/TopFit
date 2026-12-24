"""Owner-scoped conversation and message storage.

Every query filters by ``user_id`` so a foreign conversation looks exactly like a missing one.
"""

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncConnection

from ranker.search.models import JobResult
from ranker.search.service import job_cards

_MARKER = re.compile(r"\[\[job:(\d{1,18})\]\]")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationSummary(_Model):
    id: UUID
    title: str | None
    updated_at: datetime


class ChatMessageView(_Model):
    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    cited_job_ids: list[int]
    status: Literal["complete", "interrupted", "failed"]
    compared_job_ids: list[int] = []  # shown side by side, in this order


class ConversationDetail(_Model):
    id: UUID
    title: str | None
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessageView]
    jobs: list[JobResult]
    closed_job_ids: list[int]


async def create_conversation(conn: AsyncConnection, owner: UUID, title: str | None = None) -> UUID:
    row = await conn.execute(
        text("INSERT INTO conversations(user_id,title) VALUES (:owner,:title) RETURNING id"),
        {"owner": owner, "title": title},
    )
    return row.scalar_one()


async def append_message(
    conn: AsyncConnection,
    owner: UUID,
    conversation_id: UUID,
    *,
    role: Literal["user", "assistant", "tool"],
    content: str,
    turn_key: UUID | None,
    tool_calls: Any = None,
    cited_job_ids: Sequence[int] = (),
    token_count: int | None = None,
    status: Literal["complete", "interrupted", "failed"] = "complete",
) -> int:
    """Insert a message once per (conversation, turn_key, role); replays return the first id."""
    params: dict[str, Any] = {
        "owner": owner,
        "cid": conversation_id,
        "role": role,
        "content": content,
        "tool_calls": tool_calls,
        "cited": list(cited_job_ids),
        "tokens": token_count,
        "turn_key": turn_key,
        "status": status,
    }
    stmt = text("""
        INSERT INTO messages(conversation_id,user_id,role,content,tool_calls,cited_job_ids,
                             token_count,turn_key,status)
        SELECT c.id,c.user_id,:role,:content,:tool_calls,CAST(:cited AS bigint[]),:tokens,
               :turn_key,:status
        FROM conversations c WHERE c.id=:cid AND c.user_id=:owner
        ON CONFLICT (conversation_id,turn_key,role) WHERE turn_key IS NOT NULL DO NOTHING
        RETURNING id
    """).bindparams(bindparam("tool_calls", type_=JSONB))
    message_id = await conn.scalar(stmt, params)
    if message_id is None:
        message_id = await conn.scalar(
            text("""
            SELECT id FROM messages
            WHERE conversation_id=:cid AND user_id=:owner AND turn_key=:turn_key AND role=:role
        """),
            params,
        )
        if message_id is None:
            raise LookupError("conversation not found")
        return message_id
    await conn.execute(
        text(
            "UPDATE conversations SET updated_at=clock_timestamp() WHERE id=:cid AND user_id=:owner"
        ),
        params,
    )
    return message_id


async def count_user_messages(conn: AsyncConnection, owner: UUID, conversation_id: UUID) -> int:
    n = await conn.scalar(
        text("""
        SELECT count(*) FROM messages
        WHERE conversation_id=:cid AND user_id=:owner AND role='user'
    """),
        {"cid": conversation_id, "owner": owner},
    )
    return int(n or 0)


async def get_owned(conn: AsyncConnection, owner: UUID, conversation_id: UUID) -> Any | None:
    row = await conn.execute(
        text("""
        SELECT id,title,summary,summary_through_message_id,xmin::text AS version,
               created_at,updated_at
        FROM conversations
        WHERE id=:cid AND user_id=:owner
    """),
        {"cid": conversation_id, "owner": owner},
    )
    return row.mappings().first()


async def messages_since(
    conn: AsyncConnection, owner: UUID, conversation_id: UUID, after_id: int
) -> list[dict[str, Any]]:
    """Every stored message (tool rows included) newer than ``after_id``, oldest first."""
    rows = await conn.execute(
        text("""
        SELECT id,role,content,tool_calls,token_count,cited_job_ids FROM messages
        WHERE conversation_id=:cid AND user_id=:owner AND id>:after ORDER BY id
    """),
        {"cid": conversation_id, "owner": owner, "after": after_id},
    )
    return [dict(row) for row in rows.mappings()]


async def set_summary(
    conn: AsyncConnection,
    owner: UUID,
    conversation_id: UUID,
    summary: str,
    through_message_id: int,
    *,
    version: str,
) -> bool:
    """Store a summary if the row is untouched since ``version`` and the watermark advances.

    ``version`` is the row's ``xmin`` from ``get_owned``. Any update gives the row a new one,
    including ``delete_memory`` clearing a summary that was already null. It is one UPDATE, so
    Postgres rechecks the condition after waiting for a concurrent writer.
    """
    row = await conn.execute(
        text("""
        UPDATE conversations SET summary=:summary,summary_through_message_id=:through
        WHERE id=:cid AND user_id=:owner AND xmin::text=:version
          AND (summary_through_message_id IS NULL OR summary_through_message_id<:through)
        RETURNING id
    """),
        {
            "summary": summary,
            "through": through_message_id,
            "cid": conversation_id,
            "owner": owner,
            "version": version,
        },
    )
    return row.first() is not None


async def list_conversations(
    conn: AsyncConnection, owner: UUID, limit: int = 50
) -> list[ConversationSummary]:
    rows = await conn.execute(
        text("""
        SELECT id,title,updated_at FROM conversations WHERE user_id=:owner
        ORDER BY updated_at DESC, id DESC LIMIT :limit
    """),
        {"owner": owner, "limit": limit},
    )
    return [ConversationSummary.model_validate(dict(r)) for r in rows.mappings()]


async def compared_jobs(conn: AsyncConnection, conversation_id: UUID) -> dict[int, list[int]]:
    """For each reply that compared jobs, by its message ID, the jobs in table order."""
    rows = await conn.execute(
        text("""
        SELECT a.id,block.value->'ids' AS ids FROM messages t
        JOIN messages a ON a.conversation_id=t.conversation_id AND a.turn_key=t.turn_key
            AND a.role='assistant'
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE WHEN jsonb_typeof(t.tool_calls)='array' THEN t.tool_calls ELSE '[]' END
        ) AS block
        WHERE t.conversation_id=:cid AND t.role='tool' AND block.value->>'type'='comparison'
    """),
        {"cid": conversation_id},
    )
    return {row.id: list(row.ids) for row in rows}


async def get_detail(
    conn: AsyncConnection, owner: UUID, conversation_id: UUID
) -> ConversationDetail | None:
    head = await get_owned(conn, owner, conversation_id)
    if head is None:
        return None
    rows = (
        (
            await conn.execute(
                text("""
        SELECT id,role,content,created_at,cited_job_ids,status FROM messages
        WHERE conversation_id=:cid AND user_id=:owner AND role IN ('user','assistant')
        ORDER BY id
    """),
                {"cid": conversation_id, "owner": owner},
            )
        )
        .mappings()
        .all()
    )
    compared = await compared_jobs(conn, conversation_id)
    messages = [
        ChatMessageView.model_validate(
            {
                **r,
                "cited_job_ids": list(r["cited_job_ids"]),
                "compared_job_ids": compared.get(r["id"], []),
            }
        )
        for r in rows
    ]
    # Cards are rebuilt from job records for cited IDs and any [[job:ID]] marker in assistant text.
    ids: list[int] = []
    for m in messages:
        if m.role == "assistant":
            ids.extend(m.cited_job_ids)
            ids.extend(int(x) for x in _MARKER.findall(m.content))
    jobs, closed = await job_cards(conn, ids)
    return ConversationDetail(
        id=head["id"],
        title=head["title"],
        created_at=head["created_at"],
        updated_at=head["updated_at"],
        messages=messages,
        jobs=jobs,
        closed_job_ids=sorted(closed),
    )


async def delete_conversation(conn: AsyncConnection, owner: UUID, conversation_id: UUID) -> bool:
    row = await conn.execute(
        text("DELETE FROM conversations WHERE id=:cid AND user_id=:owner RETURNING id"),
        {"cid": conversation_id, "owner": owner},
    )
    return row.first() is not None
