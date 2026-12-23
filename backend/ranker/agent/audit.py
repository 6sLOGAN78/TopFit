"""Delivery audit for grounded replies (AGENT-03).

Blocked attempts (the model tried to cite an unverified job and the filter
stopped it) are counted separately from delivered violations (an unverified ID
that actually reached the client, which signals a wiring bug).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ranker.agent.grounding import MARKER_RE, FilterResult

NEUTRAL_FALLBACK = "I couldn't confirm those jobs. Here are the ones from your search."


@dataclass(frozen=True)
class GroundingAudit:
    attempted_ids: list[int] = field(default_factory=lambda: list[int]())
    blocked_ids: list[int] = field(default_factory=lambda: list[int]())
    emitted_ids: list[int] = field(default_factory=lambda: list[int]())
    delivered_violations: int = 0
    repairs_used: int = 0

    @property
    def all_blocked(self) -> bool:
        return bool(self.blocked_ids) and not self.emitted_ids


def audit_reply(
    raw_text: str,
    result: FilterResult,
    tool_job_ids: frozenset[int],
    repairs_used: int,
) -> GroundingAudit:
    attempted: list[int] = []
    for m in MARKER_RE.finditer(raw_text):
        jid = int(m.group(1))
        if jid not in attempted:
            attempted.append(jid)
    # Check the delivered text itself, not only the filter's own record of it.
    delivered = {int(m.group(1)) for m in MARKER_RE.finditer(result.text)}
    violations = len((delivered | set(result.emitted_ids)) - tool_job_ids)
    return GroundingAudit(
        attempted_ids=attempted,
        blocked_ids=list(result.blocked_ids),
        emitted_ids=list(result.emitted_ids),
        delivered_violations=violations,
        repairs_used=repairs_used,
    )


def decide(audit: GroundingAudit) -> Literal["ok", "repair", "strip"]:
    """One repair call at most, then strip (SPEC 11.1 step 5)."""
    if not audit.blocked_ids:
        return "ok"
    return "repair" if audit.repairs_used < 1 else "strip"


def needs_repair(audit: GroundingAudit) -> bool:
    return decide(audit) == "repair"


def fallback_text(audit: GroundingAudit) -> str | None:
    """Neutral text when every reference was blocked."""
    return NEUTRAL_FALLBACK if audit.all_blocked else None
