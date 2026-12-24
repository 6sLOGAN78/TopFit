"""What a chat turn emits, consumed by the SSE endpoint (SPEC 11.4)."""

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from ranker.search.models import JobResult


@dataclass(frozen=True)
class Token:
    """A piece of the reply. Its ``[[job:ID]]`` markers are already verified."""

    text: str


@dataclass(frozen=True)
class ToolStatus:
    tool: str
    state: Literal["running", "done", "error"]
    label: str


@dataclass(frozen=True)
class Jobs:
    """Cards for the cited jobs, built from job records."""

    items: list[JobResult]
    closed_job_ids: list[int] = field(default_factory=list[int])  # shown earlier, no longer open
    compared: list[int] = field(default_factory=list[int])  # the jobs to show side by side


@dataclass(frozen=True)
class Done:
    conversation_id: UUID
    message_id: int
    degraded: bool


@dataclass(frozen=True)
class Error:
    """``rate_limited`` also means another reply is still being written."""

    code: Literal["llm_unavailable", "rate_limited", "internal", "conversation_full"]
    message: str


AgentEvent = Token | ToolStatus | Jobs | Done | Error
