"""Public profile contracts. PUT replaces only explicitly supplied fields."""

import hashlib
import json
from typing import Literal

from pydantic import Field

from ranker.ingest.skills import default_matcher
from ranker.llm.schemas import (
    CandidateProfile,
    Education,
    Experience,
    ProfileFields,
    ProfileSeniority,
)


class Preferences(ProfileFields):
    target_roles: list[str] = Field(default_factory=list[str])
    cities: list[str] = Field(default_factory=list[str], max_length=10)
    remote_types: list[Literal["onsite", "hybrid", "remote"]] = Field(
        default_factory=list[Literal["onsite", "hybrid", "remote"]]
    )
    employment_types: list[Literal["full_time", "internship", "contract", "part_time"]] = Field(
        default_factory=list[Literal["full_time", "internship", "contract", "part_time"]]
    )
    min_salary_inr_annual: int | None = Field(default=None, ge=0, le=2147483647)
    seniority: list[ProfileSeniority] = Field(default_factory=list[ProfileSeniority])
    include_industries: list[str] = Field(default_factory=list[str])
    exclude_industries: list[str] = Field(default_factory=list[str])
    avoid_company_stages: list[Literal["early", "growth", "late", "public"]] = Field(
        default_factory=list[Literal["early", "growth", "late", "public"]]
    )
    must_have_skills: list[str] = Field(default_factory=list[str])
    disliked_companies: list[str] = Field(default_factory=list[str])


class ProfilePatch(ProfileFields):
    full_name: str | None = None
    headline: str | None = None
    years_experience: float = Field(default=0, ge=0, le=50)
    seniority: ProfileSeniority | None = None
    skills: list[str] = Field(default_factory=list[str])
    primary_roles: list[str] = Field(default_factory=list[str])
    experience: list[Experience] = Field(default_factory=list[Experience])
    education: list[Education] = Field(default_factory=list[Education])
    projects: list[str] = Field(default_factory=list[str])
    location: str | None = None


class ProfileUpdate(ProfileFields):
    profile: ProfilePatch | None = None
    preferences: Preferences | None = None


class ResumeDraft(ProfileFields):
    profile: CandidateProfile
    skills_unmapped: list[str]


class ProfileView(ProfileFields):
    profile: CandidateProfile | None = None
    preferences: Preferences = Preferences()
    profile_hash: str | None = None
    has_resume: bool = False
    skills_unmapped: list[str] = Field(default_factory=list[str])


def canonical_skills(skills: list[str], unmapped: list[str]) -> list[str]:
    matcher = default_matcher()
    normalized: list[str] = []
    for raw in skills:
        matches = matcher.extract_query(raw)
        if not matches and raw not in unmapped:
            unmapped.append(raw)
        normalized.extend(matches)
    return list(dict.fromkeys(normalized))


def profile_hash(view: ProfileView, model: str) -> str:
    canonical = json.dumps(
        [model, view.model_dump(exclude={"has_resume", "profile_hash"})],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()
