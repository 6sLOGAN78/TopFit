"""Typed, reversible memory effects over the approved preferences.

``user_profiles.preferences`` stays the user's explicit baseline. Memory effects are layered
on at read time, so deleting a memory restores the baseline without having to undo anything.
Every writer locks the owner's profile row and refreshes ``profile_hash`` in the same
transaction, because feed cursors and the rerank cache are keyed on it.

A memory that a newer one contradicts keeps its row, with ``superseded_by`` pointing at the
newer one, and stops applying.

Every query filters by ``user_id`` so a foreign memory looks exactly like a missing one.
"""

import hashlib
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast, get_args
from uuid import UUID

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ranker.llm.schemas import StructuredPref
from ranker.services.profile_models import (
    Preferences,
    ProfileView,
    canonical_skills,
    profile_hash,
)
from ranker.settings import get_settings

log = structlog.get_logger("ranker.services.memory")

PrefField = Literal[
    "target_roles",
    "cities",
    "remote_types",
    "employment_types",
    "min_salary_inr_annual",
    "seniority",
    "include_industries",
    "exclude_industries",
    "avoid_company_stages",
    "must_have_skills",
    "disliked_companies",
]
MemoryKind = Literal["preference", "dislike", "fact", "goal"]
_FIELDS: tuple[str, ...] = get_args(PrefField)
_SALARY = "min_salary_inr_annual"
_MAX_CITIES = 10  # Preferences.cities max_length
_MAX_VALUE_CHARS = 60
_VALUE_PUNCTUATION = frozenset(" +#./&'()-")
_LABELS = {
    "target_roles": "Looking for {} roles",
    "cities": "Prefers to work in {}",
    "remote_types": "Prefers {} work",
    "employment_types": "Prefers {} positions",
    "min_salary_inr_annual": "Wants at least {} INR a year",
    "seniority": "Targets {} level",
    "include_industries": "Interested in the {} industry",
    "exclude_industries": "Avoids the {} industry",
    "avoid_company_stages": "Avoids {}-stage companies",
    "must_have_skills": "Wants to use {}",
    "disliked_companies": "Dislikes the company {}",
}


@dataclass(frozen=True)
class PreferenceEffect:
    field: PrefField
    value: str | int


@dataclass(frozen=True)
class Replacement:
    """An older memory that a new one contradicts, and which of its effects no longer hold.

    What is not listed still holds, unless ``whole`` says that nothing does.
    """

    memory_id: int
    whole: bool = False
    fields: frozenset[str] = frozenset()
    values: frozenset[tuple[str, str]] = frozenset()  # effect keys

    def drops(self, key: tuple[str, str]) -> bool:
        return self.whole or key[0] in self.fields or key in self.values


class MemoryEffectView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: PrefField
    value: str | int


class MemoryView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    kind: MemoryKind
    content: str
    created_at: datetime
    effects: list[MemoryEffectView]


def structured_to_effects(sp: StructuredPref) -> list[PreferenceEffect]:
    """One effect per list item plus one for the salary."""
    out: list[PreferenceEffect] = []
    for name, value in sp.model_dump().items():
        if value is None:
            continue
        items = cast("list[str | int]", value if isinstance(value, list) else [value])
        out.extend(PreferenceEffect(cast(PrefField, name), item) for item in items)
    return out


def valid_value(value: str) -> bool:
    """Short, one line, and only characters a role, place, skill or company name needs."""
    return 0 < len(value) <= _MAX_VALUE_CHARS and all(
        c in _VALUE_PUNCTUATION or unicodedata.category(c)[0] in "LM" or c.isdecimal()
        for c in value.replace("\u2019", "'")
    )


def _checked(effect: PreferenceEffect) -> list[str | int]:
    """Re-validate untrusted model output through ``Preferences``; invalid values are dropped."""
    if isinstance(effect.value, str) and not valid_value(effect.value):
        log.warning("memory_effect_dropped")
        return []
    raw = effect.value if effect.field == _SALARY else [effect.value]
    try:
        value = getattr(Preferences.model_validate({effect.field: raw}), effect.field)
    except ValidationError:
        log.warning("memory_effect_dropped")
        return []
    if effect.field == _SALARY:
        return [value] if value else []  # 0 would switch off the floor the user set
    if effect.field == "must_have_skills":
        unmapped: list[str] = []
        return [*canonical_skills(value, unmapped), *unmapped]
    return value


def describe_effects(effects: Sequence[PreferenceEffect]) -> str:
    """One readable sentence per effect, for a memory's content."""
    return "; ".join(_LABELS[e.field].format(e.value) for e in effects)


def effect_key(effect: PreferenceEffect) -> tuple[str, str]:
    # Salary holds one value, so any effect that sets it covers any other salary.
    value = "" if effect.field == _SALARY else str(effect.value).casefold()
    return effect.field, value


def checked_keys(effects: Collection[PreferenceEffect]) -> frozenset[tuple[str, str]]:
    """Keys of the values these effects would be stored with."""
    return frozenset(effect_key(PreferenceEffect(e.field, v)) for e in effects for v in _checked(e))


def _guard_key(source_key: str) -> str:
    return hashlib.sha256(source_key.encode()).hexdigest()


def message_source(message_id: int) -> str:
    """Source key that marks a chat message as used up for extraction."""
    return f"extract:{message_id}"


async def claim_source(conn: AsyncConnection, owner: UUID, source_key: str) -> bool:
    """Take ``source_key`` for good. False if it was already taken, even by a deleted memory."""
    return bool(
        await conn.scalar(
            text("""
        INSERT INTO memory_source_guards(user_id,source_key) VALUES (:owner,:key)
        ON CONFLICT DO NOTHING RETURNING true
    """),
            {"owner": owner, "key": _guard_key(source_key)},
        )
    )


async def source_claimed(conn: AsyncConnection, owner: UUID, source_key: str) -> bool:
    return bool(
        await conn.scalar(
            text("""
        SELECT true FROM memory_source_guards WHERE user_id=:owner AND source_key=:key
    """),
            {"owner": owner, "key": _guard_key(source_key)},
        )
    )


async def lock_profile(conn: AsyncConnection, owner: UUID) -> None:
    """Create the profile row if needed and lock it, in the order deletion locks it."""
    await conn.execute(
        text("INSERT INTO user_profiles(user_id) VALUES (:owner) ON CONFLICT DO NOTHING"),
        {"owner": owner},
    )
    await _lock_profile(conn, owner)


async def _lock_profile(conn: AsyncConnection, owner: UUID) -> bool:
    return bool(
        await conn.scalar(
            text("SELECT user_id FROM user_profiles WHERE user_id=:owner FOR UPDATE"),
            {"owner": owner},
        )
    )


async def refresh_hash(
    conn: AsyncConnection, owner: UUID, baseline: Preferences | None = None
) -> None:
    row = (
        (
            await conn.execute(
                text("""
            SELECT NULLIF(profile,'{}'::jsonb) AS profile,preferences,skills_unmapped,
                   embedding_model
            FROM user_profiles WHERE user_id=:owner
        """),
                {"owner": owner},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return
    if baseline is None:
        baseline = Preferences.model_validate(row["preferences"])
    view = ProfileView(
        profile=row["profile"],
        preferences=await effective_preferences(conn, owner, baseline),
        skills_unmapped=row["skills_unmapped"],
    )
    await conn.execute(
        text("""
        UPDATE user_profiles SET profile_hash=:hash,updated_at=now() WHERE user_id=:owner
    """),
        {
            "owner": owner,
            "hash": profile_hash(view, row["embedding_model"] or get_settings().embed_model),
        },
    )


_OPPOSITES = {
    "include_industries": "exclude_industries",
    "exclude_industries": "include_industries",
}


def _contradicted(effects: Collection[PreferenceEffect]) -> set[tuple[str, str]]:
    """Keys of older effects that cannot hold beside these. No model is needed to tell."""
    keys = {effect_key(e) for e in effects}
    return {k for k in keys if k[0] == _SALARY} | {
        (_OPPOSITES[field], value) for field, value in keys if field in _OPPOSITES
    }


async def add_memory(
    conn: AsyncConnection,
    owner: UUID,
    *,
    kind: MemoryKind,
    content: str,
    source_message_id: int | None,
    source_key: str,
    effects: Sequence[PreferenceEffect],
    replaces: Sequence[Replacement] = (),
) -> int | None:
    """Store a memory once per ``source_key``, even after it was deleted.

    Older memories it contradicts are superseded: those in ``replaces``, if they are still
    active and the owner's, and those with an effect that cannot hold beside the new ones.
    Their other effects still hold, so they move to the new memory, which names them.
    """
    if not await claim_source(conn, owner, source_key):
        return None
    await lock_profile(conn, owner)
    checked = [PreferenceEffect(e.field, value) for e in effects for value in _checked(e)]
    contradicted = _contradicted(checked)
    wanted = {r.memory_id: r for r in replaces}
    superseded: set[int] = set()
    live: list[tuple[int, PreferenceEffect, datetime]] = []
    for row in await conn.execute(
        text("""
        SELECT m.id,e.field,e.value_text,e.value_int,e.created_at FROM user_memories m
        LEFT JOIN memory_effects e
          ON e.memory_id=m.id AND e.user_id=m.user_id AND e.overridden_at IS NULL
        WHERE m.user_id=:owner AND m.superseded_by IS NULL ORDER BY e.created_at,e.id
    """),
        {"owner": owner},
    ):
        if row.id in wanted:
            superseded.add(row.id)
        if row.field is not None:
            value = row.value_int if row.field == _SALARY else row.value_text
            effect = PreferenceEffect(row.field, value)
            live.append((row.id, effect, row.created_at))
            if effect_key(effect) in contradicted:
                superseded.add(row.id)
    held = {effect_key(e) for e in checked}
    kept: list[tuple[PreferenceEffect, datetime]] = []
    for old_id, effect, since in live:
        key = effect_key(effect)
        if old_id not in superseded or key in held or key in contradicted:
            continue
        if old_id in wanted and wanted[old_id].drops(key):
            continue
        held.add(key)
        kept.append((effect, since))
    if kept:
        content = f"{content}; {describe_effects([e for e, _ in kept])}"
    memory_id = cast(
        int,
        await conn.scalar(
            text("""
            INSERT INTO user_memories(user_id,kind,content,source_message_id)
            VALUES (:owner,:kind,:content,
                    (SELECT id FROM messages WHERE id=:message AND user_id=:owner))
            RETURNING id
        """),
            {"owner": owner, "kind": kind, "content": content, "message": source_message_id},
        ),
    )
    # A kept effect keeps its age, because the newest salary wins.
    rows: list[dict[str, Any]] = [
        {
            "memory": memory_id,
            "owner": owner,
            "field": effect.field,
            "text": None if isinstance(effect.value, int) else effect.value,
            "int": effect.value if isinstance(effect.value, int) else None,
            "key": str(effect.value).casefold(),
            "since": since,
        }
        for effect, since in [*kept, *((e, None) for e in checked)]
    ]
    if rows:
        await conn.execute(
            text("""
            INSERT INTO memory_effects(
                memory_id,user_id,field,value_text,value_int,value_key,created_at)
            VALUES (:memory,:owner,:field,:text,:int,:key,
                    COALESCE(CAST(:since AS timestamptz),now()))
            ON CONFLICT (memory_id,field,value_key) DO NOTHING
        """),
            rows,
        )
    if superseded:
        await conn.execute(
            text("""
            UPDATE user_memories SET superseded_by=:new
            WHERE id=ANY(CAST(:old AS bigint[])) AND user_id=:owner AND superseded_by IS NULL
        """),
            {"new": memory_id, "old": sorted(superseded), "owner": owner},
        )
    await refresh_hash(conn, owner)
    return memory_id


async def repeated_in_message(
    conn: AsyncConnection, owner: UUID, message_id: int, effects: Sequence[PreferenceEffect]
) -> list[int]:
    """Active memories from the same message that say nothing beyond ``effects``."""
    held = checked_keys(effects)
    rows = await conn.execute(
        text("""
        SELECT m.id,e.field,e.value_key FROM user_memories m
        JOIN memory_effects e ON e.memory_id=m.id AND e.user_id=m.user_id
        WHERE m.user_id=:owner AND m.source_message_id=:message AND m.superseded_by IS NULL
    """),
        {"owner": owner, "message": message_id},
    )
    found: dict[int, set[tuple[str, str]]] = {}
    for row in rows:
        key = (row.field, "" if row.field == _SALARY else row.value_key)
        found.setdefault(row.id, set()).add(key)
    return [memory_id for memory_id, keys in found.items() if keys <= held]


async def unstored_effects(
    conn: AsyncConnection, owner: UUID, message_id: int, effects: Sequence[PreferenceEffect]
) -> list[PreferenceEffect]:
    """The valid effects that no memory taken from this message holds yet.

    Call under ``lock_profile``: the chat tool and the extraction task both store facts from
    one message, and whichever runs second must not store them again.
    """
    rows = await conn.execute(
        text("""
        SELECT e.field,e.value_key FROM memory_effects e
        JOIN user_memories m ON m.id=e.memory_id AND m.user_id=e.user_id
        WHERE m.user_id=:owner AND m.source_message_id=:message
    """),
        {"owner": owner, "message": message_id},
    )
    seen = {(r.field, "" if r.field == _SALARY else r.value_key) for r in rows}
    out: list[PreferenceEffect] = []
    for effect in effects:
        for value in _checked(effect):
            checked = PreferenceEffect(effect.field, value)
            if effect_key(checked) not in seen:
                seen.add(effect_key(checked))
                out.append(checked)
    return out


async def list_memories(
    conn: AsyncConnection,
    owner: UUID,
    limit: int | None = None,
    *,
    not_from_message: int | None = None,
) -> list[MemoryView]:
    """Active memories, newest first, with the effects that still apply."""
    rows = await conn.execute(
        text("""
        SELECT m.id,m.kind,m.content,m.created_at,
               COALESCE(jsonb_agg(jsonb_build_object(
                   'field',e.field,'value',COALESCE(to_jsonb(e.value_text),to_jsonb(e.value_int))
               ) ORDER BY e.id) FILTER (WHERE e.id IS NOT NULL),'[]'::jsonb) AS effects
        FROM user_memories m
        LEFT JOIN memory_effects e
          ON e.memory_id=m.id AND e.user_id=m.user_id AND e.overridden_at IS NULL
        WHERE m.user_id=:owner AND m.superseded_by IS NULL
          AND (CAST(:message AS bigint) IS NULL
               OR m.source_message_id IS DISTINCT FROM CAST(:message AS bigint))
        GROUP BY m.id ORDER BY m.created_at DESC,m.id DESC
        LIMIT CAST(:limit AS bigint)
    """),
        {"owner": owner, "limit": limit, "message": not_from_message},
    )
    return [MemoryView.model_validate(dict(row)) for row in rows.mappings()]


async def delete_memory(conn: AsyncConnection, owner: UUID, memory_id: int) -> bool:
    """Delete an active memory and everything it superseded. False if it is not the owner's."""
    await _lock_profile(conn, owner)
    deleted = (
        await conn.execute(
            text("""
            WITH RECURSIVE chain AS (
                SELECT id FROM user_memories
                WHERE id=:id AND user_id=:owner AND superseded_by IS NULL
                UNION
                SELECT m.id FROM user_memories m JOIN chain c ON m.superseded_by=c.id
                WHERE m.user_id=:owner
            )
            DELETE FROM user_memories WHERE id IN (SELECT id FROM chain)
            RETURNING source_message_id
        """),
            {"id": memory_id, "owner": owner},
        )
    ).all()
    if not deleted:
        return False
    # A delayed or in-flight extraction of the same message must not bring the fact back.
    for source in {row.source_message_id for row in deleted} - {None}:
        await claim_source(conn, owner, message_source(source))
    # The rolling summaries may repeat the deleted fact, so they are rebuilt from scratch.
    await conn.execute(
        text("""
        UPDATE conversations SET summary=NULL,summary_through_message_id=NULL
        WHERE user_id=:owner
    """),
        {"owner": owner},
    )
    await refresh_hash(conn, owner)
    return True


async def _active_effects(conn: AsyncConnection, owner: UUID) -> dict[str, list[Any]]:
    """Values per field from active, non-overridden effects, oldest first."""
    rows = await conn.execute(
        text("""
        SELECT e.field,e.value_text,e.value_int FROM memory_effects e
        JOIN user_memories m ON m.id=e.memory_id AND m.user_id=e.user_id
        WHERE e.user_id=:owner AND e.overridden_at IS NULL AND m.superseded_by IS NULL
        ORDER BY e.created_at,e.id
    """),
        {"owner": owner},
    )
    out: dict[str, list[Any]] = {}
    for row in rows:
        value = row.value_int if row.field == _SALARY else row.value_text
        out.setdefault(row.field, []).append(value)
    return out


async def effective_preferences(
    conn: AsyncConnection, owner: UUID, baseline: Preferences
) -> Preferences:
    """The baseline plus active effects. The newest salary effect wins over the baseline."""
    effects = await _active_effects(conn, owner)
    if not effects:
        return baseline
    data = baseline.model_dump()
    for name, values in effects.items():
        if name == _SALARY:
            data[name] = values[-1]
            continue
        merged: list[str] = data[name]
        seen = {v.casefold() for v in merged}
        for value in values:
            if value.casefold() not in seen:
                seen.add(value.casefold())
                merged.append(value)
    data["cities"] = data["cities"][:_MAX_CITIES]
    return Preferences.model_validate(data)


async def _override(
    conn: AsyncConnection, owner: UUID, field: str, keys: list[str] | None = None
) -> None:
    """Mark the field's effects (all of them, or those with ``keys``) as overridden."""
    await conn.execute(
        text("""
        UPDATE memory_effects SET overridden_at=now()
        WHERE user_id=:owner AND field=:field AND overridden_at IS NULL
          AND (CAST(:keys AS text[]) IS NULL OR value_key=ANY(CAST(:keys AS text[])))
    """),
        {"owner": owner, "field": field, "keys": keys},
    )


async def reconcile_explicit_edit(
    conn: AsyncConnection, owner: UUID, prev_baseline: Preferences, submitted: Preferences
) -> Preferences:
    """Split an explicit edit of the effective view back into the baseline to store.

    ``submitted`` is what the user now wants to see. Values that only a memory supplied stay
    owned by the memory. Values the user removed override the memory for good.
    """
    await _lock_profile(conn, owner)
    shown = (await effective_preferences(conn, owner, prev_baseline)).model_dump()
    effects = await _active_effects(conn, owner)
    previous = prev_baseline.model_dump()
    data = submitted.model_dump()
    for name in _FIELDS:
        values = effects.get(name)
        if not values:
            continue
        if name == _SALARY:
            if data[name] == shown[name]:
                data[name] = previous[name]
            else:
                # All of them, or an older memory would take over from the newest one.
                await _override(conn, owner, name)
            continue
        from_memory = {v.casefold() for v in values}
        wanted = {v.casefold() for v in data[name]}
        removed = ({v.casefold() for v in shown[name]} - wanted) & from_memory
        if removed:
            await _override(conn, owner, name, sorted(removed))
        owned = from_memory - {v.casefold() for v in previous[name]}
        data[name] = [v for v in data[name] if v.casefold() not in owned]
    baseline = Preferences.model_validate(data)
    await refresh_hash(conn, owner, baseline)
    return baseline
