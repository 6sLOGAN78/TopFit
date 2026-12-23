"""One open job's record, for the agent's ``get_job_details`` tool."""

from sqlalchemy.ext.asyncio import AsyncConnection

from ranker.search.models import JobResult
from ranker.search.service import job_cards


async def get_active_job(conn: AsyncConnection, job_id: int) -> JobResult | None:
    """The job's record, or None when it is unknown or no longer open."""
    cards, closed = await job_cards(conn, [job_id])
    return cards[0] if cards and job_id not in closed else None
